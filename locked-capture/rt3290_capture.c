// SPDX-License-Identifier: GPL-2.0-only
/* Temporary, receive-only ADC snapshot helper for one known RT3290.
 * Native driver stop+suspend quiesces the radio before hardware-only wake.
 * Driver is NEVER resumed. Supervisor MUST rebind the PCI function afterward.
 * Offsets obtained from the RUNNING module's BTF, not guessed structs.
 * No flash, firmware, EEPROM, efuse, RF tuning or TX programming.
 */
#include <linux/capability.h>
#include <linux/debugfs.h>
#include <linux/delay.h>
#include <linux/fs.h>
#include <linux/interrupt.h>
#include <linux/io.h>
#include <linux/iopoll.h>
#include <linux/ktime.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/netdevice.h>
#include <linux/pci.h>
#include <linux/rtnetlink.h>
#include <linux/slab.h>
#include <linux/vmalloc.h>
#include <net/mac80211.h>
#include "offsets.h"

#define DMA_CFG 0x0208
#define IRQ_MASK 0x0204
#define PBF_CTRL 0x0400
#define CAP_CTRL 0x0440
#define MAC_CTRL 0x1004
#define BYTES 32768

struct snapshot {
	__le32 header[32];
	__le32 before[BYTES / 4];
	__le32 after[BYTES / 4];
};
static struct dentry *directory;
static DEFINE_MUTEX(snapshot_lock);
static int adc_bits;
module_param(adc_bits, int, 0400);
MODULE_PARM_DESC(adc_bits, "0: native receive precision; 8: experimental forced eight-bit acquisition");

struct rt2x00_dev;
extern int rt2x00lib_suspend(struct rt2x00_dev *);

static void write_reg(void __iomem *base, u32 off, u32 value)
{
	writel(value, base + off);
	readl(base + off); /* Flush posted writes. */
}

static int read_tuning(void __iomem *base, u32 *packed)
{
	static const u8 registers[] = {8, 9, 11};
	u32 value;
	int i, ret;
	*packed = 0;
	for (i = 0; i < ARRAY_SIZE(registers); i++) {
		ret = readl_poll_timeout(base + 0x0500, value, !(value & BIT(17)), 50, 10000);
		if (ret)
			return ret;
		/* Read request only: WRITE bit16 is deliberately zero. */
		write_reg(base, 0x0500, BIT(17) | (registers[i] << 8));
		ret = readl_poll_timeout(base + 0x0500, value, !(value & BIT(17)), 50, 10000);
		if (ret)
			return ret;
		*packed |= (value & 0xff) << (i * 8);
	}
	return 0;
}

static int read_rf_byte(void __iomem *base, u8 reg, u32 *value)
{
	int ret = readl_poll_timeout(base + 0x0500, *value, !(*value & BIT(17)), 50, 10000);
	if (ret)
		return ret;
	write_reg(base, 0x0500, BIT(17) | (reg << 8));
	ret = readl_poll_timeout(base + 0x0500, *value, !(*value & BIT(17)), 50, 10000);
	*value &= 0xff;
	return ret;
}

static int read_bbp_byte(void __iomem *base, u8 reg, u32 *value)
{
	int ret = readl_poll_timeout(base + 0x101c, *value, !(*value & BIT(17)), 50, 10000);
	if (ret)
		return ret;
	write_reg(base, 0x101c, BIT(19) | BIT(17) | BIT(16) | (reg << 8));
	ret = readl_poll_timeout(base + 0x101c, *value, !(*value & BIT(17)), 50, 10000);
	*value &= 0xff;
	return ret;
}

static int write_bbp3_precision(void __iomem *base, u32 value)
{
	u32 status;
	int ret = readl_poll_timeout(base + 0x101c, status, !(status & BIT(17)), 50, 10000);
	if (ret)
		return ret;
	/* Only BBP3 bits 6/7 change; preserve antenna, bandwidth and RX ADC bits. */
	write_reg(base, 0x101c, BIT(19) | BIT(17) | (3 << 8) | (value & 0xff));
	return readl_poll_timeout(base + 0x101c, status, !(status & BIT(17)), 50, 10000);
}

static int take_snapshot(struct snapshot *s)
{
	struct pci_dev *pdev;
	struct ieee80211_hw *hw;
	struct mutex *conf, *csr;
	void *priv;
	struct net_device *monitor = NULL;
	unsigned long *flags;
	u16 pci_command, pci_status_before, pci_status_after;
	void __iomem *base;
	u32 dma, irq, pbf, mac, cap, value, wake_status = 0xff, rf_before, rf_after, bbp3;
	ktime_t start;
	int ret = 0, i;
	bool complete, quiesced = false, network_locked = false, wireless_locked = false;

	pdev = pci_get_domain_bus_and_slot(0, 2, PCI_DEVFN(0, 0));
	if (!pdev)
		return -ENODEV;
	device_lock(&pdev->dev);
	if (pdev->vendor != 0x1814 || pdev->device != 0x3290 ||
	    !pdev->dev.driver || strcmp(pdev->dev.driver->name, "rt2800pci")) {
		ret = -ENODEV;
		goto put_device;
	}
	hw = pci_get_drvdata(pdev);
	if (!hw || !hw->priv) {
		ret = -ENODEV;
		goto put_device;
	}
	priv = hw->priv;
	/* Cross-check BTF layout before dereferencing either mutex. */
	if (*(struct ieee80211_hw **)(priv + RT_OFF_HW) != hw ||
	    *(u16 *)(priv + RT_OFF_CHIP) != 0x3290) {
		ret = -EINVAL;
		goto put_device;
	}
	base = *(void __iomem **)(priv + RT_OFF_CSR);
	if (!base || (readl(base + 0x1000) >> 16) != 0x3290) {
		ret = -ENODEV;
		goto put_device;
	}
	conf = priv + RT_OFF_CONF_MUTEX;
	csr = priv + RT_OFF_CSR_MUTEX;
	flags = priv + RT_OFF_FLAGS;
	rtnl_lock();
	network_locked = true;
	monitor = dev_get_by_name(&init_net, "rt3290lab");
	if (!monitor || !monitor->ieee80211_ptr ||
	    monitor->ieee80211_ptr->wiphy != hw->wiphy || !(monitor->flags & IFF_UP)) {
		ret = -EINVAL;
		goto put_device;
	}
	if (mutex_lock_interruptible(conf)) {
		ret = -EINTR;
		goto put_device;
	}
	/* No associated/active managed or AP interfaces. Wrapper owns monitor. */
	if (*(unsigned int *)(priv + RT_OFF_INTF_AP_COUNT) ||
	    *(unsigned int *)(priv + RT_OFF_INTF_STA_COUNT) ||
	    *(unsigned int *)(priv + RT_OFF_INTF_ASSOCIATED) ||
	    !test_bit(0, flags) || !test_bit(3, flags) ||
	    !test_bit(4, flags) || test_bit(5, flags)) {
		mutex_unlock(conf);
		ret = -EBUSY;
		goto put_device;
	}
	mutex_lock(csr);
	ret = read_tuning(base, &rf_before);
	mutex_unlock(csr);
	if (ret || pci_read_config_word(pdev, PCI_STATUS, &pci_status_before)) {
		mutex_unlock(conf);
		ret = -EIO;
		goto put_device;
	}
	dma = readl(base + DMA_CFG);
	irq = readl(base + IRQ_MASK);
	pbf = readl(base + PBF_CTRL);
	mac = readl(base + MAC_CTRL);
	cap = readl(base + CAP_CTRL);
	if (!(mac & BIT(3)) || (pbf & (BIT(14) | BIT(16))) || (cap & BIT(30))) {
		mutex_unlock(conf);
		ret = -EBUSY;
		goto put_device;
	}
	mutex_unlock(conf);
	/* Close the sole active monitor through the NETWORK CORE. This performs
	 * normal mac80211/driver stop serialization, not an out-of-band callback. */
	dev_close(monitor);
	wiphy_lock(hw->wiphy);
	wireless_locked = true;
	if (test_bit(3, flags) || test_bit(4, flags)) {
		ret = -EBUSY;
		goto put_device; /* Another active interface: no hardware takeover. */
	}
	quiesced = true;
	write_reg(base, MAC_CTRL, mac & ~0x0c);
	write_reg(base, DMA_CFG, dma & ~0x05);
	/* Firmware wake may turn DMA enables back on. Block PCI bus mastering
	 * before native suspend frees the old host rings, and never reenable it. */
	pci_clear_master(pdev);
	if (pci_read_config_word(pdev, PCI_COMMAND, &pci_command) ||
	    (pci_command & PCI_COMMAND_MASTER)) {
		ret = -EIO;
		goto leave_stopped;
	}
	ret = readl_poll_timeout(base + DMA_CFG, value, !(value & 0x0a), 100, 100000);
	if (ret)
		goto leave_stopped;
	/* Native suspend assumes native stop has happened; only now may it
	 * free IRQ and DMA resources. PRESENT remains cleared thereafter. */
	ret = rt2x00lib_suspend(priv);
	if (ret)
		goto leave_stopped;
	if (test_bit(0, flags) || test_bit(2, flags) || test_bit(3, flags) || test_bit(4, flags)) {
		ret = -EBUSY;
		goto leave_stopped;
	}
	/* Driver register helpers deliberately refuse PRESENT=0. Use the exact
	 * documented native wake mailbox transaction directly, with PCI DMA
	 * physically blocked. Token 3 is checked for an explicit wake response. */
	ret = readl_poll_timeout(base + 0x7010, value, !(value & 0xff000000), 100, 100000);
	if (ret)
		goto leave_stopped;
	write_reg(base, 0x701c, 0xffffffff);
	write_reg(base, 0x7014, 0xffffffff);
	write_reg(base, 0x7010, 0x01030200);
	write_reg(base, 0x0404, 0x31);
	ret = readl_poll_timeout(base + 0x7010, value, !(value & 0xff000000), 100, 100000);
	if (ret)
		goto leave_stopped;
	ret = readl_poll_timeout(base + 0x7014, value,
		(value & 0xff) == 3 || ((value >> 8) & 0xff) == 3 ||
		((value >> 16) & 0xff) == 3 || ((value >> 24) & 0xff) == 3,
		100, 100000);
	if (ret)
		goto leave_stopped;
	for (i = 0; i < 4; i++)
		if (((value >> (i * 8)) & 0xff) == 3)
			break;
	ret = readl_poll_timeout(base + 0x701c, wake_status,
		((wake_status >> (i * 8)) & 0xff) != 0xff, 100, 100000);
	wake_status = (wake_status >> (i * 8)) & 0xff;
	if (ret || (wake_status != 1 && wake_status != 2)) {
		ret = -EIO;
		goto leave_stopped;
	}
	write_reg(base, IRQ_MASK, 0);
	write_reg(base, DMA_CFG, readl(base + DMA_CFG) & ~0x05);
	ret = readl_poll_timeout(base + DMA_CFG, value, !(value & 0x0a), 100, 100000);
	if (ret)
		goto leave_stopped;
	if (pci_read_config_word(pdev, PCI_COMMAND, &pci_command) ||
	    (pci_command & PCI_COMMAND_MASTER)) {
		ret = -EIO;
		goto leave_stopped;
	}
	ret = read_tuning(base, &rf_after);
	if (ret)
		goto leave_stopped;
	s->header[21] = cpu_to_le32(readl(base + 0x0540));
	s->header[22] = cpu_to_le32(readl(base + 0x0544));
	s->header[23] = cpu_to_le32(readl(base + 0x0508));
	s->header[31] = cpu_to_le32(readl(base + 0x0504));
	ret = read_rf_byte(base, 36, &value);
	if (ret)
		goto leave_stopped;
	s->header[24] = cpu_to_le32(value);
	ret = read_bbp_byte(base, 3, &bbp3);
	if (ret)
		goto leave_stopped;
	s->header[25] = cpu_to_le32(bbp3);
	if (adc_bits == 8) {
		/* Driver documents 0xc0 as switched five-bit acquisition/eight-bit
		 * data. Test initial eight-bit mode with switching disabled. This is
		 * receiver configuration only, not a test-tone or loopback command. */
		ret = write_bbp3_precision(base, bbp3 & ~0xc0);
		if (ret)
			goto leave_stopped;
	}
	ret = read_bbp_byte(base, 3, &value);
	if (ret)
		goto leave_stopped;
	s->header[26] = cpu_to_le32(value);
	ret = read_bbp_byte(base, 4, &value);
	if (ret)
		goto leave_stopped;
	s->header[27] = cpu_to_le32(value);
	ret = read_bbp_byte(base, 31, &value);
	if (ret)
		goto leave_stopped;
	s->header[28] = cpu_to_le32(value);
	s->header[29] = cpu_to_le32(adc_bits);
	write_reg(base, PBF_CTRL, pbf | BIT(14));
	for (i = 0; i < BYTES / 4; i++)
		s->before[i] = cpu_to_le32(readl(base + 0x8000 + i * 4));
	write_reg(base, MAC_CTRL, (mac & ~0x0c) | BIT(3));
	write_reg(base, CAP_CTRL, (cap & 0x1fff0000) | BIT(30));
	udelay(20);
	start = ktime_get();
	write_reg(base, CAP_CTRL, (cap & 0x1fff0000) | BIT(30) | BIT(29));
	ret = readl_poll_timeout(base + CAP_CTRL, value, !(value & BIT(30)), 50, 100000);
	complete = !ret;
	s->header[20] = cpu_to_le32(ktime_us_delta(ktime_get(), start));
	write_reg(base, MAC_CTRL, mac & ~0x0c);
	for (i = 0; i < BYTES / 4; i++)
		s->after[i] = cpu_to_le32(readl(base + 0x8000 + i * 4));
	s->header[0] = cpu_to_le32(0x52333239);
	s->header[1] = cpu_to_le32(3);
	s->header[2] = cpu_to_le32(BYTES);
	s->header[3] = cpu_to_le32(wake_status);
	s->header[4] = cpu_to_le32(cap);
	s->header[5] = cpu_to_le32(value);
	s->header[6] = cpu_to_le32(mac);
	s->header[7] = cpu_to_le32(dma);
	s->header[8] = cpu_to_le32(pbf);
	s->header[9] = cpu_to_le32(irq);
	s->header[10] = cpu_to_le32(complete);
	s->header[11] = cpu_to_le32(ktime_us_delta(ktime_get(), start));
	s->header[13] = cpu_to_le32(1); /* Always requires driver rebind. */
	s->header[14] = cpu_to_le32(READ_ONCE(*flags));
	s->header[15] = cpu_to_le32(pci_command);
	s->header[16] = cpu_to_le32(rf_before);
	s->header[17] = cpu_to_le32(rf_after);
	s->header[18] = cpu_to_le32(pci_status_before);
	ret = 0; /* Timeout is explicitly marked completed=0. */
leave_stopped:
	write_reg(base, MAC_CTRL, mac & ~0x0c);
	write_reg(base, CAP_CTRL, cap & 0x9fff0000);
	if (readl_poll_timeout(base + CAP_CTRL, value, !(value & BIT(30)), 50, 100000)) {
		pr_err("rt3290_capture_lab: capture stop failed; adapter requires rebind\n");
		ret = -EIO;
	} else {
		s->header[12] = cpu_to_le32(1);
		write_reg(base, PBF_CTRL, pbf);
	}
	write_reg(base, DMA_CFG, readl(base + DMA_CFG) & ~0x05);
	write_reg(base, IRQ_MASK, 0);
	s->header[30] = cpu_to_le32(readl(base + 0x0540));
	if (!pci_read_config_word(pdev, PCI_STATUS, &pci_status_after))
		s->header[19] = cpu_to_le32(pci_status_after);
put_device:
	if (quiesced)
		pr_info("rt3290_capture_lab: one-shot ended, PCI rebind required\n");
	if (wireless_locked)
		wiphy_unlock(hw->wiphy);
	if (monitor)
		dev_put(monitor);
	if (network_locked)
		rtnl_unlock();
	device_unlock(&pdev->dev);
	pci_dev_put(pdev);
	return ret;
}

static int capture_open(struct inode *inode, struct file *file)
{
	struct snapshot *s;
	int ret;
	if (!capable(CAP_SYS_RAWIO))
		return -EPERM;
	s = kvzalloc(sizeof(*s), GFP_KERNEL);
	if (!s)
		return -ENOMEM;
	if (mutex_lock_interruptible(&snapshot_lock)) {
		kvfree(s);
		return -EINTR;
	}
	ret = take_snapshot(s);
	mutex_unlock(&snapshot_lock);
	if (ret) {
		kvfree(s);
		return ret;
	}
	file->private_data = s;
	return 0;
}

static ssize_t capture_read(struct file *file, char __user *out, size_t len, loff_t *pos)
{
	return simple_read_from_buffer(out, len, pos, file->private_data, sizeof(struct snapshot));
}

static int capture_release(struct inode *inode, struct file *file)
{
	kvfree(file->private_data);
	return 0;
}

static const struct file_operations capture_fops = {
	.owner = THIS_MODULE, .open = capture_open, .read = capture_read,
	.release = capture_release, .llseek = default_llseek,
};

static int __init capture_init(void)
{
	if (adc_bits != 0 && adc_bits != 8)
		return -EINVAL;
	directory = debugfs_create_dir("rt3290_capture_lab", NULL);
	if (IS_ERR(directory))
		return PTR_ERR(directory);
	if (IS_ERR(debugfs_create_file("snapshot", 0400, directory, NULL, &capture_fops))) {
		debugfs_remove_recursive(directory);
		return -ENOMEM;
	}
	pr_info("rt3290_capture_lab: temporary receive-only capture helper loaded\n");
	return 0;
}

static void __exit capture_exit(void)
{
	debugfs_remove_recursive(directory);
	pr_info("rt3290_capture_lab: helper unloaded\n");
}

module_init(capture_init);
module_exit(capture_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Temporary serialized RT3290 receiver snapshot experiment");
