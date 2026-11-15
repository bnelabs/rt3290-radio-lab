// SPDX-License-Identifier: GPL-2.0-only
/* Deferred receive-only capture for one RT3290 / reviewed BTF layout.
 * Init prepares while BT is IDLE and leaves .0 BOUND but natively suspended.
 * Root sysfs write consumes ONE capture. Neither failure nor unload resumes
 * the driver or restores PHY/RF/PBF. Coordinator stops BT before unload/rebind.
 */
#include <linux/capability.h>
#include <linux/debugfs.h>
#include <linux/delay.h>
#include <linux/fs.h>
#include <linux/io.h>
#include <linux/iopoll.h>
#include <linux/kobject.h>
#include <linux/ktime.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/netdevice.h>
#include <linux/pci.h>
#include <linux/rtnetlink.h>
#include <linux/slab.h>
#include <linux/sysfs.h>
#include <linux/vmalloc.h>
#include <net/mac80211.h>
#include "offsets.h"
#include "deferred_trigger.h"

struct rt2x00_dev;
extern int rt2x00lib_suspend(struct rt2x00_dev *);
struct snapshot { __le32 header[48], before[LAB_BYTES / 4], after[LAB_BYTES / 4]; };
static struct snapshot *snapshot;
static struct pci_dev *target;
static struct ieee80211_hw *prepared_hw;
static struct module *driver_owner;
static void __iomem *base;
static struct lab_trigger session;
static DEFINE_MUTEX(session_lock);
static struct dentry *directory;
static struct kobject *control;
static const struct lab_io capture_io;

static void save_guard(const struct lab_guard *g, unsigned int first, u32 valid_bit)
{
	snapshot->header[first] = cpu_to_le32(g->dma);
	snapshot->header[first + 1] = cpu_to_le32(g->irq);
	snapshot->header[first + 2] = cpu_to_le32(g->mac);
	snapshot->header[first + 3] = cpu_to_le32(g->cap);
	if (g->observed)
		snapshot->header[47] = cpu_to_le32(le32_to_cpu(snapshot->header[47]) | valid_bit);
}

static void write_reg(void __iomem *b, u32 off, u32 value)
{
	writel(value, b + off);
	readl(b + off);
}

static int read_rf(void __iomem *b, u8 reg, u32 *value)
{
	int ret = readl_poll_timeout(b + 0x0500, *value, !(*value & BIT(17)), 50, 10000);
	if (ret)
		return ret;
	/* Read request only; never set RF WRITE bit16. */
	write_reg(b, 0x0500, BIT(17) | (reg << 8));
	ret = readl_poll_timeout(b + 0x0500, *value, !(*value & BIT(17)), 50, 10000);
	*value &= 0xff;
	return ret;
}

static int read_tuning(void __iomem *b, u32 *packed)
{
	u32 value;
	int ret, i;
	static const u8 regs[] = {8, 9, 11};
	*packed = 0;
	for (i = 0; i < ARRAY_SIZE(regs); i++) {
		ret = read_rf(b, regs[i], &value);
		if (ret)
			return ret;
		*packed |= value << (i * 8);
	}
	return 0;
}

static int read_bbp(u8 reg, u32 *value)
{
	int ret = readl_poll_timeout(base + 0x101c, *value, !(*value & BIT(17)), 50, 10000);
	if (ret)
		return ret;
	write_reg(base, 0x101c, BIT(19) | BIT(17) | BIT(16) | (reg << 8));
	ret = readl_poll_timeout(base + 0x101c, *value, !(*value & BIT(17)), 50, 10000);
	*value &= 0xff;
	return ret;
}

static int prepare_idle(void)
{
	struct ieee80211_hw *hw;
	struct mutex *conf, *csr;
	struct net_device *monitor = NULL;
	unsigned long *flags;
	void *priv;
	u32 dma, irq, pbf, mac, cap, value, rf_before, rf_after, wake = 0xff;
	u16 command, pci_status;
	int ret = -ENODEV, i;
	bool net_locked = false, wiphy_locked = false;
	struct lab_guard post_wake = {0}, prepared = {0};
	target = pci_get_domain_bus_and_slot(0, 2, PCI_DEVFN(0, 0));
	if (!target)
		return ret;
	device_lock(&target->dev);
	if (target->vendor != 0x1814 || target->device != 0x3290 ||
	    !target->dev.driver || strcmp(target->dev.driver->name, "rt2800pci"))
		goto out;
	driver_owner = target->dev.driver->owner;
	if (!try_module_get(driver_owner)) {
		driver_owner = NULL;
		goto out;
	}
	hw = pci_get_drvdata(target);
	if (!hw || !hw->priv)
		goto out;
	prepared_hw = hw;
	priv = hw->priv;
	if (*(struct ieee80211_hw **)(priv + RT_OFF_HW) != hw ||
	    *(u16 *)(priv + RT_OFF_CHIP) != 0x3290)
		goto out;
	base = *(void __iomem **)(priv + RT_OFF_CSR);
	if (!base || (readl(base + 0x1000) >> 16) != 0x3290)
		goto out;
	conf = priv + RT_OFF_CONF_MUTEX;
	csr = priv + RT_OFF_CSR_MUTEX;
	flags = priv + RT_OFF_FLAGS;
	rtnl_lock();
	net_locked = true;
	monitor = dev_get_by_name(&init_net, "rt3290lab");
	if (!monitor || !monitor->ieee80211_ptr ||
	    monitor->ieee80211_ptr->wiphy != hw->wiphy || !(monitor->flags & IFF_UP)) {
		ret = -EINVAL;
		goto out;
	}
	mutex_lock(conf);
	if (*(unsigned int *)(priv + RT_OFF_INTF_AP_COUNT) ||
	    *(unsigned int *)(priv + RT_OFF_INTF_STA_COUNT) ||
	    *(unsigned int *)(priv + RT_OFF_INTF_ASSOCIATED) ||
	    !test_bit(0, flags) || !test_bit(3, flags) || !test_bit(4, flags) || test_bit(5, flags)) {
		ret = -EBUSY;
		goto unlock_conf;
	}
	mutex_lock(csr);
	ret = read_tuning(base, &rf_before);
	mutex_unlock(csr);
	if (ret || (rf_before & 0xffff) != 0x07f3 || ((rf_before >> 16) & 3) != 2) {
		ret = -EINVAL; /* Exact stock channel-six tuple; no RF retune. */
		goto unlock_conf;
	}
	dma = readl(base + LAB_DMA);
	irq = readl(base + LAB_IRQ);
	pbf = readl(base + 0x0400);
	mac = readl(base + LAB_MAC);
	cap = readl(base + LAB_CAP);
	if (!(mac & LAB_RX) ||
	    (pbf & (BIT(14) | BIT(16))) || (cap & LAB_CAPTURE)) {
		ret = -EBUSY;
		goto unlock_conf;
	}
	if (pci_read_config_word(target, PCI_STATUS, &pci_status)) {
		ret = -EIO;
		goto unlock_conf;
	}
	mutex_unlock(conf);
	/* The same network-core/native stop+suspend contract as v4, now BEFORE BT. */
	dev_close(monitor);
	wiphy_lock(hw->wiphy);
	wiphy_locked = true;
	if (test_bit(3, flags) || test_bit(4, flags)) {
		ret = -EBUSY;
		goto out;
	}
	write_reg(base, LAB_MAC, mac & ~0x0c);
	write_reg(base, LAB_DMA, dma & ~5U);
	pci_clear_master(target);
	if (pci_read_config_word(target, PCI_COMMAND, &command) || (command & PCI_COMMAND_MASTER)) {
		ret = -EIO;
		goto out;
	}
	ret = readl_poll_timeout(base + LAB_DMA, value, !(value & 0x0a), 100, 100000);
	if (ret)
		goto out;
	ret = rt2x00lib_suspend(priv);
	if (ret)
		goto out;
	if (test_bit(0, flags) || test_bit(2, flags) || test_bit(3, flags) || test_bit(4, flags)) {
		ret = -EBUSY;
		goto out;
	}
	ret = readl_poll_timeout(base + 0x7010, value, !(value & 0xff000000), 100, 100000);
	if (ret)
		goto out;
	write_reg(base, 0x701c, 0xffffffff);
	write_reg(base, 0x7014, 0xffffffff);
	write_reg(base, 0x7010, 0x01030200);
	write_reg(base, 0x0404, 0x31);
	ret = readl_poll_timeout(base + 0x7010, value, !(value & 0xff000000), 100, 100000);
	if (ret)
		goto out;
	ret = readl_poll_timeout(base + 0x7014, value,
		(value & 0xff) == 3 || ((value >> 8) & 0xff) == 3 ||
		((value >> 16) & 0xff) == 3 || ((value >> 24) & 0xff) == 3, 100, 100000);
	if (ret)
		goto out;
	for (i = 0; i < 4; i++)
		if (((value >> (8 * i)) & 0xff) == 3)
			break;
	ret = readl_poll_timeout(base + 0x701c, wake,
		((wake >> (8 * i)) & 0xff) != 0xff, 100, 100000);
	wake = (wake >> (8 * i)) & 0xff;
	if (ret || (wake != 1 && wake != 2)) {
		ret = -EIO;
		goto out;
	}
	/* Firmware wake may restore MAC as well as DMA. Observe BEFORE correction.
	 * BT is still absent; repeat only the RX/TX-disable part of native quiesce.
	 * No post-BT trigger or cleanup path calls this helper.
	 */
	lab_sample_guard(&post_wake, &capture_io);
	save_guard(&post_wake, 35, BIT(0));
	lab_quiesce_mac_idle(&capture_io);
	write_reg(base, LAB_IRQ, 0);
	write_reg(base, LAB_DMA, readl(base + LAB_DMA) & ~5U);
	ret = readl_poll_timeout(base + LAB_DMA, value, !(value & 0x0a), 100, 100000);
	if (ret)
		goto out;
	if (pci_read_config_word(target, PCI_COMMAND, &command) || (command & PCI_COMMAND_MASTER)) {
		ret = -EIO;
		goto out;
	}
	ret = read_tuning(base, &rf_after);
	if (ret || rf_before != rf_after) {
		ret = -EIO;
		goto out;
	}
	snapshot->header[0] = cpu_to_le32(0x52333239);
	snapshot->header[1] = cpu_to_le32(5);
	snapshot->header[2] = cpu_to_le32(LAB_BYTES);
	snapshot->header[3] = cpu_to_le32(wake);
	snapshot->header[4] = cpu_to_le32(cap);
	snapshot->header[6] = cpu_to_le32(mac);
	snapshot->header[7] = cpu_to_le32(dma);
	snapshot->header[8] = cpu_to_le32(pbf);
	snapshot->header[9] = cpu_to_le32(irq);
	snapshot->header[13] = cpu_to_le32(1); /* Explicit coordinator rebind, never implicit resume. */
	snapshot->header[14] = cpu_to_le32(READ_ONCE(*flags));
	snapshot->header[15] = cpu_to_le32(command);
	snapshot->header[16] = cpu_to_le32(rf_before);
	snapshot->header[17] = cpu_to_le32(rf_after);
	snapshot->header[18] = cpu_to_le32(pci_status);
	snapshot->header[21] = cpu_to_le32(readl(base + 0x0540));
	snapshot->header[22] = cpu_to_le32(readl(base + 0x0544));
	snapshot->header[23] = cpu_to_le32(readl(base + 0x0508));
	snapshot->header[31] = cpu_to_le32(readl(base + 0x0504));
	ret = read_rf(base, 36, &value);
	if (ret)
		goto out;
	snapshot->header[24] = cpu_to_le32(value);
	for (i = 0; i < 3; i++) {
		ret = read_bbp(i == 0 ? 3 : i == 1 ? 4 : 31, &value);
		if (ret)
			goto out;
		snapshot->header[i == 0 ? 25 : i == 1 ? 27 : 28] = cpu_to_le32(value);
	}
	snapshot->header[26] = snapshot->header[25]; /* Native ADC precision only. */
	write_reg(base, 0x0400, pbf | BIT(14));
	for (i = 0; i < LAB_BYTES / 4; i++)
		snapshot->before[i] = cpu_to_le32(readl(base + 0x8000 + i * 4));
	lab_sample_guard(&prepared, &capture_io);
	save_guard(&prepared, 39, BIT(1));
	if (prepared.reason) {
		ret = -EBUSY; /* Dirty preparation MUST fail before Bluetooth starts. */
		goto out;
	}
	session.mac = prepared.mac;
	session.cap = cap;
	ret = 0;
	goto out;
unlock_conf:
	mutex_unlock(conf);
out:
	/* No register, RF, PBF, PHY or driver restoration on ANY init failure. */
	if (wiphy_locked)
		wiphy_unlock(hw->wiphy);
	if (monitor)
		dev_put(monitor);
	if (net_locked)
		rtnl_unlock();
	device_unlock(&target->dev);
	return ret;
}

static unsigned int trigger_read(void *unused, unsigned int reg) { return readl(base + reg); }
static void trigger_write(void *unused, unsigned int reg, unsigned int value) { write_reg(base, reg, value); }
static int trigger_poll(void *unused, unsigned int *value)
{ return readl_poll_timeout(base + LAB_CAP, *value, !(*value & LAB_CAPTURE), 50, 100000); }
static void trigger_delay(void *unused) { udelay(20); }
static void trigger_copy(void *unused)
{
	int i;
	for (i = 0; i < LAB_BYTES / 4; i++)
		snapshot->after[i] = cpu_to_le32(readl(base + 0x8000 + i * 4));
}
static const struct lab_io capture_io = { .read = trigger_read, .write = trigger_write,
	.poll_stopped = trigger_poll, .delay20 = trigger_delay, .copy_after = trigger_copy };

static ssize_t trigger_store(struct kobject *kobj, struct kobj_attribute *attr,
			     const char *buf, size_t count)
{
	ktime_t start;
	u64 entry_ns = ktime_get_ns();
	u16 command, status;
	int ret;
	if (!capable(CAP_SYS_RAWIO))
		return -EPERM;
	if (!sysfs_streq(buf, "1"))
		return -EINVAL;
	if (!try_module_get(THIS_MODULE))
		return -ENODEV;
	mutex_lock(&session_lock);
	if (session.state != LAB_READY || session.attempts) {
		ret = -EALREADY;
		goto unlock;
	}
	snapshot->header[29] = cpu_to_le32((u32)entry_ns);
	snapshot->header[30] = cpu_to_le32((u32)(entry_ns >> 32));
	device_lock(&target->dev);
	if (!target->dev.driver || strcmp(target->dev.driver->name, "rt2800pci") ||
	    pci_get_drvdata(target) != prepared_hw ||
	    pci_read_config_word(target, PCI_COMMAND, &command) || (command & PCI_COMMAND_MASTER)) {
		session.attempts++;
		session.error = ret = -ENODEV;
		session.state = LAB_FAILED;
		goto unlock_device;
	}
	start = ktime_get();
	ret = lab_trigger_once(&session, &capture_io);
	save_guard(&session.guard, 43, BIT(2));
	snapshot->header[5] = cpu_to_le32(readl(base + LAB_CAP));
	snapshot->header[10] = cpu_to_le32(session.completed);
	snapshot->header[11] = cpu_to_le32(ktime_us_delta(ktime_get(), start));
	snapshot->header[12] = cpu_to_le32(session.stop_verified);
	if (!pci_read_config_word(target, PCI_STATUS, &status))
		snapshot->header[19] = cpu_to_le32(status);
unlock_device:
	snapshot->header[32] = cpu_to_le32(session.attempts);
	snapshot->header[33] = cpu_to_le32(session.state);
	snapshot->header[34] = cpu_to_le32(-session.error);
	device_unlock(&target->dev);
unlock:
	mutex_unlock(&session_lock);
	module_put(THIS_MODULE);
	return ret ? ret : count;
}

static ssize_t status_show(struct kobject *kobj, struct kobj_attribute *attr, char *buf)
{
	ssize_t ret;
	mutex_lock(&session_lock);
	ret = sysfs_emit(buf, "state=%u error=%d attempts=%u completed=%u stop_verified=%u\n",
		session.state, session.error, session.attempts, session.completed, session.stop_verified);
	mutex_unlock(&session_lock);
	return ret;
}
static struct kobj_attribute trigger_attribute = __ATTR(trigger, 0200, NULL, trigger_store);
static struct kobj_attribute status_attribute = __ATTR(status, 0400, status_show, NULL);

static ssize_t guard_show(struct kobject *kobj, struct kobj_attribute *attr, char *buf)
{
	struct lab_guard g = {0};
	struct ieee80211_hw *hw;
	unsigned long flags;
	u16 command;
	ssize_t ret = -ENODATA;
	if (!capable(CAP_SYS_RAWIO))
		return -EPERM;
	if (!try_module_get(THIS_MODULE))
		return -ENODEV;
	mutex_lock(&session_lock);
	if (!target || !base || le32_to_cpu(snapshot->header[0]) != 0x52333239)
		goto unlock;
	device_lock(&target->dev);
	hw = pci_get_drvdata(target);
	if (!target->dev.driver || strcmp(target->dev.driver->name, "rt2800pci") ||
	    hw != prepared_hw || pci_read_config_word(target, PCI_COMMAND, &command)) {
		ret = -ENODEV;
		goto unlock_device;
	}
	lab_sample_guard(&g, &capture_io);
	flags = READ_ONCE(*(unsigned long *)(hw->priv + RT_OFF_FLAGS));
	/* Fixed READ-ONLY controls. Do not read W1C interrupt status or RF/BBP CSR. */
	ret = sysfs_emit(buf, "version=1 state=%u dma=0x%08x irq=0x%08x mac=0x%08x cap=0x%08x reason=0x%x pci_command=0x%x flags=0x%lx pbf=0x%08x wlan=0x%08x sample_ns=%lld\n",
		session.state, g.dma, g.irq, g.mac, g.cap, g.reason, command, flags,
		readl(base + 0x0400), readl(base + 0x0080), ktime_to_ns(ktime_get()));
unlock_device:
	device_unlock(&target->dev);
unlock:
	mutex_unlock(&session_lock);
	module_put(THIS_MODULE);
	return ret;
}
static struct kobj_attribute guard_attribute = __ATTR(guard, 0400, guard_show, NULL);
static struct attribute *attributes[] = { &trigger_attribute.attr, &status_attribute.attr, &guard_attribute.attr, NULL };
static const struct attribute_group attribute_group = { .attrs = attributes };

static ssize_t snapshot_read(struct file *file, char __user *out, size_t count, loff_t *pos)
{
	ssize_t ret;
	if (!capable(CAP_SYS_RAWIO))
		return -EPERM;
	mutex_lock(&session_lock);
	ret = simple_read_from_buffer(out, count, pos, snapshot, sizeof(*snapshot));
	mutex_unlock(&session_lock);
	return ret; /* Reading NEVER triggers or changes state. */
}
static const struct file_operations snapshot_fops = {
	.owner = THIS_MODULE, .open = simple_open, .read = snapshot_read, .llseek = default_llseek,
};

static int __init capture_init(void)
{
	int ret;
	snapshot = kvzalloc(sizeof(*snapshot), GFP_KERNEL);
	if (!snapshot)
		return -ENOMEM;
	snapshot->header[20] = cpu_to_le32(1); /* Guard-diagnostics layout v1. */
	directory = debugfs_create_dir("rt3290_capture_v5", NULL);
	if (IS_ERR(directory)) {
		ret = PTR_ERR(directory);
		goto free_snapshot;
	}
	if (IS_ERR(debugfs_create_file("snapshot", 0400, directory, NULL, &snapshot_fops))) {
		ret = -ENOMEM;
		goto remove_debugfs;
	}
	control = kobject_create_and_add("rt3290_capture_v5", kernel_kobj);
	if (!control) {
		ret = -ENOMEM;
		goto remove_debugfs;
	}
	ret = sysfs_create_group(control, &attribute_group);
	if (ret) {
		kobject_put(control);
		goto remove_debugfs;
	}
	session.state = LAB_PREPARING;
	ret = prepare_idle();
	session.error = ret;
	session.state = ret ? LAB_FAILED : LAB_READY;
	snapshot->header[33] = cpu_to_le32(session.state);
	snapshot->header[34] = cpu_to_le32(-session.error);
	/* Keep diagnostics/module ownership on prepare failure; no auto restore. */
	pr_info("rt3290_capture_v5: prepare=%d state=%u; BT must stop before unload/rebind\n", ret, session.state);
	return 0;
remove_debugfs:
	debugfs_remove_recursive(directory);
free_snapshot:
	kvfree(snapshot);
	return ret;
}

static void __exit capture_exit(void)
{
	/* sysfs removal drains active callbacks; snapshot .owner pins open readers.
	 * This path performs ZERO MMIO or driver callbacks. BT shutdown precedes it.
	 */
	sysfs_remove_group(control, &attribute_group);
	kobject_put(control);
	debugfs_remove_recursive(directory);
	if (driver_owner)
		module_put(driver_owner);
	if (target)
		pci_dev_put(target);
	kvfree(snapshot);
}
module_init(capture_init);
module_exit(capture_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("RT3290 v5 prepare-idle / root-trigger-once deferred receive capture");
