/* SPDX-License-Identifier: GPL-2.0-only
 * Process-local data handoff for one pinned ELF/ABI; no helper code writes.
 * Build only through build.py. BRIDGE_FIXTURE is a separate non-hardware image.
 */
#define _GNU_SOURCE
#undef _FORTIFY_SOURCE
#define _FORTIFY_SOURCE 0 /* Interposer definition must not inherit fortified inline memset. */
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <sys/utsname.h>
#include <unistd.h>
#include "policy.h"

#ifdef BRIDGE_FIXTURE
const unsigned rtbt_bridge_fixture_mode = 1;
#else
const unsigned rtbt_bridge_fixture_mode = 0;
#endif
const char rtbt_bridge_marker[] = "rtbt-bridge-v1";
struct bridge_read32 { uint64_t address; uint32_t value, padding; };
_Static_assert(sizeof(struct bridge_read32) == 16, "reviewed x86-64 ioctl layout");
static int ready, log_fd = -1, pending_sync, verified;
static unsigned imports;
static uintptr_t adapter;
static unsigned long start_ticks;
static unsigned fixture_reads, fixture_syncs;
#ifdef BRIDGE_FIXTURE
static uint32_t fixture_word;
#endif

static void emit(const char *phase, const char *error) {
    char line[1100];
    int n = snprintf(line, sizeof(line),
        "{\"phase\":\"%s\",\"error\":%s%s%s,\"pid\":%ld,\"process_start_ticks\":%lu,\"imports\":%u,"
        "\"adapter_pointer\":\"0x%lx\",\"asic_word\":\"0x%08x\",\"le_flag\":%u,"
        "\"fixture_build\":%s,\"fixture_reads\":%u,\"fixture_syncs\":%u,"
        "\"state_import_verified\":%s,\"post_initialization_scan_state\":{"
        "\"activity_flags\":%u,\"pending_state\":%u,\"scan_link\":\"0x%lx\"}}\n",
        phase, error ? "\"" : "", error ? error : "null", error ? "\"" : "",
        (long)getpid(), start_ticks, imports, (unsigned long)adapter,
        adapter ? *(uint32_t *)(adapter + ASIC_OFFSET) : 0,
        adapter ? *(uint8_t *)(adapter + FLAG_OFFSET) : 0,
        rtbt_bridge_fixture_mode ? "true" : "false", fixture_reads, fixture_syncs,
        verified ? "true" : "false",
        adapter ? *(uint32_t *)(adapter + 0x2eb90) : 0,
        adapter ? *(uint32_t *)(adapter + 0x2eb94) : 0,
        adapter ? *(uintptr_t *)(adapter + 0x2ebe0) : 0);
    if (n <= 0 || (size_t)n >= sizeof(line) || log_fd < 0 ||
        syscall(SYS_write, log_fd, line, (size_t)n) != n) {
        static const char msg[] = "rtbt bridge: evidence write failed\n";
        syscall(SYS_write, STDERR_FILENO, msg, sizeof(msg) - 1);
        syscall(SYS_exit_group, 125);
        __builtin_unreachable();
    }
}

__attribute__((noreturn)) static void fail(const char *why) {
    if (log_fd >= 0) emit("rejected", why);
    syscall(SYS_write, STDERR_FILENO, why, strlen(why));
    syscall(SYS_write, STDERR_FILENO, "\n", 1);
    syscall(SYS_exit_group, 125);
    __builtin_unreachable();
}

static unsigned long number(const char *key) {
    const char *s = getenv(key);
    char *end;
    if (!s || !*s) fail("missing numeric launch guard");
    errno = 0;
    unsigned long value = strtoul(s, &end, 0);
    if (errno || *end) fail("invalid numeric launch guard");
    return value;
}

/* No allocation, dlsym, stdio file opening, or interposed ioctl in guards. */
static __attribute__((unused)) int file_equals(const char *path, const char *wanted) {
    char b[100];
    int fd = (int)syscall(SYS_openat, AT_FDCWD, path, O_RDONLY | O_CLOEXEC, 0);
    if (fd < 0) return 0;
    ssize_t n = syscall(SYS_read, fd, b, sizeof(b) - 1);
    syscall(SYS_close, fd);
    if (n < 0) return 0;
    while (n && (b[n - 1] == '\n' || b[n - 1] == ' ')) --n;
    b[n] = 0;
    return !strcmp(b, wanted);
}

static int mapped(uintptr_t address, size_t size, int writable) {
    char b[65536];
    size_t used = 0;
    if (!size || address + size < address) return 0;
    int fd = (int)syscall(SYS_openat, AT_FDCWD, "/proc/self/maps", O_RDONLY | O_CLOEXEC, 0);
    if (fd < 0) return 0;
    while (used < sizeof(b) - 1) {
        ssize_t n = syscall(SYS_read, fd, b + used, sizeof(b) - 1 - used);
        if (n <= 0) break;
        used += (size_t)n;
    }
    syscall(SYS_close, fd);
    if (used == sizeof(b) - 1) return 0;
    b[used] = 0;
    for (char *p = b; *p;) {
        char *next = strchr(p, '\n'), *end;
        unsigned long lo = strtoul(p, &end, 16);
        if (*end != '-') return 0;
        unsigned long hi = strtoul(end + 1, &end, 16);
        if (end[0] == ' ' && end[1] == 'r' && (!writable || end[2] == 'w') &&
            lo <= address && address + size <= hi) return 1;
        if (!next) break;
        p = next + 1;
    }
    return 0;
}

static uintptr_t *frame_at(uintptr_t address, uintptr_t previous) {
    if ((address & 7) || address <= previous || address - previous > 0x10000 ||
        !mapped(address - 0x60, 0x80, 1)) fail("invalid pinned helper frame");
    return (uintptr_t *)address;
}

static void device_guard(int fd) {
    struct stat s;
    if (fstat(fd, &s)) fail("helper device descriptor unavailable");
#ifdef BRIDGE_FIXTURE
    if (!S_ISREG(s.st_mode) || s.st_ino != number("RTBT_FIXTURE_FD_INO"))
        fail("inert fixture descriptor mismatch");
#else
    struct stat node;
    if (!S_ISCHR(s.st_mode) || major(s.st_rdev) != 192 || minor(s.st_rdev) != 0 ||
        stat("/dev/rtbth", &node) || s.st_dev != node.st_dev || s.st_ino != node.st_ino)
        fail("helper descriptor is not the existing rtbth node");
    char driver[300];
    ssize_t n = readlink("/sys/bus/pci/devices/0000:02:00.1/driver", driver, sizeof(driver) - 1);
    if (n < 0) fail("temporary PCI driver is absent");
    driver[n] = 0;
    char *base = strrchr(driver, '/');
    if (!base || strcmp(base + 1, "rtbt") || access("/sys/module/rtbth", F_OK) ||
        !file_equals("/sys/bus/pci/devices/0000:02:00.1/vendor", "0x1814") ||
        !file_equals("/sys/bus/pci/devices/0000:02:00.1/device", "0x3298"))
        fail("temporary module or PCI identity mismatch");
#endif
}

static int real_ioctl(int fd, unsigned long request, void *arg) {
#ifdef BRIDGE_FIXTURE
    (void)fd;
    if (request == IO_READ32) {
        struct bridge_read32 *r = arg;
        if (r->address != 0x300) fail("unexpected inert fixture register");
        r->value = fixture_word;
        ++fixture_reads;
        return 0;
    }
    if (request == IO_SYNC) { ++fixture_syncs; return 0; }
    fail("inert fixture forbids every real ioctl");
#else
    return (int)syscall(SYS_ioctl, fd, request, arg);
#endif
}

/* Called AFTER the actual configuration clear and before table selection. */
static void after_clear(void *destination, size_t length, int value, uintptr_t own_frame) {
    if (!ready || length != CFG_SIZE || value != 0) return;
    uintptr_t *own = (uintptr_t *)own_frame;
    if (own[1] != RET_FILL) return;
    uintptr_t *fill = frame_at(own[0], own_frame);
    if (fill[1] != RET_CFG_CLEAR) return;
    uintptr_t *cfg = frame_at(fill[0], (uintptr_t)fill);
    if (cfg[1] == RET_SOFT_CFG) return; /* Soft reset preserves imported fields. */
    if (cfg[1] != RET_BT_CFG) fail("unreviewed capability initialization caller");
    uintptr_t *bt = frame_at(cfg[0], (uintptr_t)cfg);
    uintptr_t *core = frame_at(bt[0], (uintptr_t)bt);
    uintptr_t p = (uintptr_t)destination - CFG_OFFSET;
    if (bt[1] != RET_EVENT_INIT || *(uint32_t *)((uintptr_t)core - 0x18) != 3 ||
        *(uintptr_t *)((uintptr_t)cfg - 0x28) != p ||
        *(uintptr_t *)((uintptr_t)bt - 0x18) != p ||
        *(uintptr_t *)((uintptr_t)core - 0x38) != p)
        fail("not the reviewed event3 adapter and caller chain");
    if ((p & 7) || !p || !mapped(p, ADAPTER_SIZE, 1) || (adapter && adapter != p))
        fail("adapter mapping or identity mismatch");
    if (pending_sync) fail("new initialization before prior event acknowledgment");
    adapter = p;
    verified = 0;
    if (*(uint64_t *)(p + ASIC_OFFSET) != 0x32900003 || *(uint8_t *)(p + FLAG_OFFSET) != 0)
        fail("original helper field preimage mismatch");
    emit("before_import", NULL);
    int fd = *(int *)(p + FD_OFFSET);
    device_guard(fd);
    struct bridge_read32 request = {0x300, 0xffffffff, 0};
    if (real_ioctl(fd, IO_READ32, &request) || request.address != 0x300 || request.value != 0x32900015)
        fail("ASIC READ32 is not the reviewed family and revision");
    /* Word is zero-extended from the real u32; flag follows its vendor gate. */
    *(volatile uint64_t *)(p + ASIC_OFFSET) = (uint64_t)request.value;
    *(volatile uint8_t *)(p + FLAG_OFFSET) = (request.value >> 16 == 0x3290 &&
                                            (request.value & 0xffff) >= 0x11);
    if (*(uint64_t *)(p + ASIC_OFFSET) != 0x32900015 || *(uint8_t *)(p + FLAG_OFFSET) != 1)
        fail("import field readback mismatch");
    ++imports;
    pending_sync = 1;
    verified = 0;
    emit("imported_before_capability_selection", NULL);
}

/* Volatile loop plus -fno-builtin prevents recursion through libc resolution. */
__attribute__((noinline)) void *memset(void *destination, int value, size_t length) {
    volatile unsigned char *p = destination;
    for (size_t i = 0; i < length; ++i) p[i] = (unsigned char)value;
    after_clear(destination, length, value, (uintptr_t)__builtin_frame_address(0));
    return destination;
}

/* Preserve the raw ABI argument register without va_arg on no-argument ioctls.
 * The entry tail-jumps with the helper return PC as a fourth C argument. */
__asm__(".text\n.globl ioctl\n.type ioctl,@function\nioctl:\n"
        "mov (%rsp),%rcx\njmp rtbt_bridge_ioctl3\n.size ioctl,.-ioctl\n");
__attribute__((used,visibility("hidden")))
int rtbt_bridge_ioctl3(int fd, unsigned long request, void *arg, uintptr_t caller) {
    if (ready && request == IO_SYNC && caller == RET_SYNC) {
        if (!pending_sync || !adapter || fd != *(int *)(adapter + FD_OFFSET) ||
            !mapped(adapter, ADAPTER_SIZE, 1)) fail("event3 SYNC without a matching import");
        device_guard(fd);
        if (!arg || !mapped((uintptr_t)arg, sizeof(int), 1) || *(int *)arg != 0)
            fail("event3 SYNC argument mismatch");
        if (*(uint64_t *)(adapter + ASIC_OFFSET) != 0x32900015 ||
            *(uint8_t *)(adapter + FLAG_OFFSET) != 1 ||
            *(uint64_t *)(adapter + 0x2ea48) != 0x4d71e0 ||
            *(uint8_t *)(adapter + 0x2ea76) != 6 || *(uint8_t *)(adapter + 0x2ea77) != 6 ||
            *(uint64_t *)(adapter + 0x2ea80) != 1 ||
            *(uint32_t *)(adapter + 0x2eb90) || *(uint32_t *)(adapter + 0x2eb94) ||
            *(uint64_t *)(adapter + 0x2ebe0)) fail("post-initialization state mismatch");
        verified = 1;
        emit("verified_after_initialization_before_SYNC", NULL);
        int status = real_ioctl(fd, request, arg);
        if (status) fail("event3 SYNC ioctl failed");
        pending_sync = 0;
        emit("SYNC_forwarded", NULL);
        return status;
    }
    return real_ioctl(fd, request, arg);
}

__attribute__((constructor)) static void initialize(void) {
    struct stat self, image, log, lock, named_lock;
    /* Keep interposition out of any later exec'd helper children. */
    unsetenv("LD_PRELOAD");
    log_fd = (int)number("RTBT_BRIDGE_LOG_FD");
    if (log_fd < 3 || fstat(log_fd, &log) || !S_ISREG(log.st_mode) ||
        log.st_uid != geteuid() || (log.st_mode & 077)) {
        log_fd = -1;
        fail("private inherited evidence descriptor required");
    }
    char stat_text[2000];
    int stat_fd = (int)syscall(SYS_openat, AT_FDCWD, "/proc/self/stat", O_RDONLY | O_CLOEXEC, 0);
    ssize_t stat_n = stat_fd < 0 ? -1 : syscall(SYS_read, stat_fd, stat_text, sizeof(stat_text) - 1);
    if (stat_fd >= 0) syscall(SYS_close, stat_fd);
    if (stat_n <= 0) fail("process start time unavailable");
    stat_text[stat_n] = 0;
    char *field = strrchr(stat_text, ')');
    if (!field || field[1] != ' ') fail("malformed process identity");
    field += 2;
    for (int i = 0; i < 19; ++i) {
        field = strchr(field, ' ');
        if (!field) fail("incomplete process identity");
        while (*field == ' ') ++field;
    }
    start_ticks = strtoul(field, NULL, 10);
    if (!start_ticks) fail("invalid process start time");
    const char *lock_path = getenv("RTBT_BRIDGE_LOCK_PATH");
    if (!lock_path || fstat(9, &lock) || stat(lock_path, &named_lock) ||
        lock.st_dev != named_lock.st_dev || lock.st_ino != named_lock.st_ino ||
        flock(9, LOCK_EX | LOCK_NB)) fail("inherited common hardware lock required");
    int image_fd = (int)number("RTBT_BRIDGE_IMAGE_FD");
    if (stat("/proc/self/exe", &self) || fstat(image_fd, &image) ||
        self.st_dev != image.st_dev || self.st_ino != image.st_ino ||
        fcntl(image_fd, F_GET_SEALS) != (F_SEAL_WRITE | F_SEAL_GROW | F_SEAL_SHRINK | F_SEAL_SEAL))
        fail("launcher-verified sealed executable identity required");
#ifdef BRIDGE_FIXTURE
    fixture_word = (uint32_t)number("RTBT_FIXTURE_ASIC");
#else
    struct utsname u;
    if (geteuid() != 0 || uname(&u) || strcmp(u.machine, "x86_64") ||
        strcmp(u.release, "6.8.0-149-generic")) fail("reviewed root x86-64 kernel required");
    static const unsigned char word_store[] = {0x48,0xc7,0x40,0x20,0x03,0,0x90,0x32};
    static const unsigned char flag_store[] = {0xc6,0x80,0x6d,0xec,0x02,0,0};
    if (!mapped(0x4a38a6, sizeof(word_store), 0) || !mapped(0x4a38f6, sizeof(flag_store), 0) ||
        memcmp((void *)0x4a38a6, word_store, sizeof(word_store)) ||
        memcmp((void *)0x4a38f6, flag_store, sizeof(flag_store)))
        fail("original instruction preimages required");
#endif
    ready = 1;
    emit("armed", NULL);
}
