/* SPDX-License-Identifier: MIT
 * Apollo DualBoot diagnostic PID 1. Never used for a normal boot: it exists so a
 * failed persistent start leaves a record that survives the return to Android.
 *
 * It repeats the checks of initramfs/persistent.c (GPT unique PARTUUID + ext4
 * superblock UUID + clean state) but writes a 4 KiB text log into the last block
 * of the partition whose PARTUUID matches the compiled value, then reboots after
 * a short bounded window. That block belongs to the Linux partition and is
 * deliberately sacrificed; the partition is re-flashed afterwards from the clean
 * image. Nothing else is written, no Android partition is opened read-write, and
 * there is no shell.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <time.h>
#include <unistd.h>

#ifndef APOLLO_ROOT_PARTUUID
#define APOLLO_ROOT_PARTUUID ""
#endif
#ifndef APOLLO_ROOT_UUID
#define APOLLO_ROOT_UUID ""
#endif
#ifndef APOLLO_DIAGNOSE_SECONDS
#define APOLLO_DIAGNOSE_SECONDS 20
#endif
#define LOG_BYTES 4096
#define MAX_ENTRY_SIZE 4096
#define LOG_DEVICE "/dev/apollo-diag"
#define ROOT_POINT "/diag-root"
#ifndef BLKSSZGET
#define BLKSSZGET _IO(0x12, 104)
#endif
#ifndef BLKGETSIZE64
#define BLKGETSIZE64 _IOR(0x12, 114, size_t)
#endif

static char log_text[LOG_BYTES];
static size_t log_used;

static void logf(const char *format, ...) {
    if (log_used + 2 >= sizeof log_text) return;
    char line[512];
    va_list args;
    va_start(args, format);
    int wrote = vsnprintf(line, sizeof line, format, args);
    va_end(args);
    if (wrote <= 0) return;
    dprintf(2, "Apollo-diag: %s", line);
    size_t take = (size_t)wrote < sizeof log_text - log_used - 1 ? (size_t)wrote : sizeof log_text - log_used - 1;
    memcpy(log_text + log_used, line, take);
    log_used += take;
    log_text[log_used] = 0;
}

static void hex_byte(char *out, uint8_t value) {
    static const char digits[] = "0123456789abcdef";
    out[0] = digits[value >> 4];
    out[1] = digits[value & 15];
}

static void guid_text(const uint8_t raw[16], char out[37]) {
    hex_byte(out + 0, raw[3]); hex_byte(out + 2, raw[2]);
    hex_byte(out + 4, raw[1]); hex_byte(out + 6, raw[0]);
    out[8] = '-';
    hex_byte(out + 9, raw[5]); hex_byte(out + 11, raw[4]);
    out[13] = '-';
    hex_byte(out + 14, raw[7]); hex_byte(out + 16, raw[6]);
    out[18] = '-';
    hex_byte(out + 19, raw[8]); hex_byte(out + 21, raw[9]);
    out[23] = '-';
    for (unsigned index = 0; index < 6; ++index) hex_byte(out + 24 + 2 * index, raw[10 + index]);
    out[36] = 0;
}

static void uuid_text(const uint8_t raw[16], char out[37]) {
    for (unsigned index = 0; index < 4; ++index) hex_byte(out + 2 * index, raw[index]);
    out[8] = '-';
    for (unsigned index = 0; index < 2; ++index) hex_byte(out + 9 + 2 * index, raw[4 + index]);
    out[13] = '-';
    for (unsigned index = 0; index < 2; ++index) hex_byte(out + 14 + 2 * index, raw[6 + index]);
    out[18] = '-';
    for (unsigned index = 0; index < 2; ++index) hex_byte(out + 19 + 2 * index, raw[8 + index]);
    out[23] = '-';
    for (unsigned index = 0; index < 6; ++index) hex_byte(out + 24 + 2 * index, raw[10 + index]);
    out[36] = 0;
}

static uint16_t le16(const uint8_t *data) { return (uint16_t)(data[0] | (uint16_t)data[1] << 8); }
static uint32_t le32(const uint8_t *data) {
    return (uint32_t)data[0] | (uint32_t)data[1] << 8 | (uint32_t)data[2] << 16 | (uint32_t)data[3] << 24;
}
static uint64_t le64(const uint8_t *data) { return (uint64_t)le32(data) | (uint64_t)le32(data + 4) << 32; }

static int read_text(const char *path, char *value, size_t length) {
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return -1;
    ssize_t count = read(fd, value, length - 1);
    close(fd);
    if (count <= 0) return -1;
    value[count] = 0;
    return 0;
}

static int sysfs_dev(const char *name, unsigned *major_out, unsigned *minor_out) {
    char path[256], text[64];
    if (snprintf(path, sizeof path, "/sys/class/block/%s/dev", name) >= (int)sizeof path) return -1;
    if (read_text(path, text, sizeof text)) return -1;
    char *end;
    errno = 0;
    unsigned long device = strtoul(text, &end, 10);
    if (errno || *end != ':') return -1;
    unsigned long part = strtoul(end + 1, &end, 10);
    if (errno || (*end && *end != '\n') || device > 4095 || part > 1048575) return -1;
    *major_out = (unsigned)device;
    *minor_out = (unsigned)part;
    return 0;
}

static int safe_name(const char *name) {
    if (!*name || !strcmp(name, ".") || !strcmp(name, "..")) return 0;
    for (const char *at = name; *at; ++at)
        if (!((*at >= 'a' && *at <= 'z') || (*at >= '0' && *at <= '9'))) return 0;
    return 1;
}

static int partitioned(const char *name, unsigned *number) {
    char path[256], text[32];
    if (snprintf(path, sizeof path, "/sys/class/block/%s/partition", name) >= (int)sizeof path) return -1;
    if (read_text(path, text, sizeof text)) return -1;
    char *end;
    errno = 0;
    unsigned long value = strtoul(text, &end, 10);
    if (errno || (*end && *end != '\n') || !value || value > 1024) return -1;
    *number = (unsigned)value;
    return 0;
}

static int disk_of(const char *name, char *out, size_t length) {
    char path[256], resolved[4096];
    if (snprintf(path, sizeof path, "/sys/class/block/%s", name) >= (int)sizeof path) return -1;
    if (!realpath(path, resolved)) return -1;
    char *slash = strrchr(resolved, '/');
    if (!slash || slash == resolved) return -1;
    *slash = 0;
    slash = strrchr(resolved, '/');
    if (!slash) return -1;
    if (strlen(slash + 1) + 1 > length) return -1;
    strcpy(out, slash + 1);
    return safe_name(out) ? 0 : -1;
}

static int node_for(const char *path, unsigned major, unsigned minor) {
    unlink(path);
    return mknod(path, S_IFBLK | 0600, makedev(major, minor));
}

/* Reads the GPT entry of one partition and returns its unique PARTUUID. Only the
 * entry the kernel named is read; no CRC claim is made, because the ext4 UUID is
 * checked on the same partition by the caller. */
static int partition_partuuid(const char *name, unsigned number, char out[37]) {
    out[0] = 0;
    char disk[64];
    unsigned disk_major, disk_minor, major, minor;
    if (sysfs_dev(name, &major, &minor)) return -1;
    if (disk_of(name, disk, sizeof disk)) return -1;
    if (sysfs_dev(disk, &disk_major, &disk_minor)) return -1;
    if (node_for(LOG_DEVICE, disk_major, disk_minor)) return -1;
    int whole = open(LOG_DEVICE, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (whole < 0) return -1;
    int result = -1;
    int sector = 0;
    uint8_t header[512], entry[4096];
    uint64_t entries_lba;
    uint32_t count, stride;
    if (ioctl(whole, BLKSSZGET, &sector) || sector < 512 || sector > 65536 || (sector & (sector - 1))) goto done;
    if (pread(whole, header, sizeof header, (off_t)sector) != (ssize_t)sizeof header) goto done;
    if (memcmp(header, "EFI PART", 8)) goto done;
    uint32_t size = le32(header + 12);
    if (size < 92 || size > (uint32_t)sizeof header) goto done;
    entries_lba = le64(header + 72);
    count = le32(header + 80);
    stride = le32(header + 84);
    if (!entries_lba || !count || count > 1024 || stride < 128 || stride > sizeof entry || stride % 8) goto done;
    if (number > count) goto done;
    off_t offset = (off_t)(entries_lba * (uint64_t)sector) + (off_t)(number - 1) * (off_t)stride;
    if (pread(whole, entry, stride, offset) != (ssize_t)stride) goto done;
    guid_text(entry + 16, out);
    result = 0;
done:
    close(whole);
    unlink(LOG_DEVICE);
    return result;
}

static int make_directory(const char *path) {
    return (mkdir(path, 0755) < 0 && errno != EEXIST) ? -1 : 0;
}

/* Rewrites the whole log block so the newest stage survives even if this process
 * is replaced by the target init before the next write. */
static void persist(int fd, uint64_t size) {
    char block[LOG_BYTES] = {0};
    size_t take = log_used < sizeof block ? log_used : sizeof block - 1;
    memcpy(block, log_text, take);
    if (pwrite(fd, block, sizeof block, (off_t)(size - LOG_BYTES)) == (ssize_t)sizeof block) fsync(fd);
}

/* Verbatim copy of matches() from initramfs/persistent.c, with diagnostic node
 * names, so this tool reports the same return code the production init would see. */
static int matches_like_production(const char *name, unsigned number, unsigned *major_out,
                                   unsigned *minor_out, char *detail, size_t length) {
    unsigned major, minor, disk_major, disk_minor;
    if (sysfs_dev(name, &major, &minor)) return -1;
    if (node_for("/dev/diag-root", major, minor)) return -1;
    int fd = open("/dev/diag-root", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return -1;
    uint8_t super[2048];
    ssize_t got = pread(fd, super, sizeof super, 0);
    close(fd);
    if (got != (ssize_t)sizeof super) return 0;
    const uint8_t *sb = super + 1024;
    if (le16(sb + 0x38) != 0xEF53) return 0;
    char uuid[37];
    uuid_text(sb + 0x68, uuid);
    if (strcmp(uuid, APOLLO_ROOT_UUID)) return 0;
    int clean = (le16(sb + 0x3A) & 1) && !(le16(sb + 0x3A) & 2) && !(le32(sb + 0x60) & 0x4);
    char disk[64];
    if (disk_of(name, disk, sizeof disk)) return -1;
    if (sysfs_dev(disk, &disk_major, &disk_minor)) return -1;
    if (node_for("/dev/diag-disk", disk_major, disk_minor)) return -1;
    int whole = open("/dev/diag-disk", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (whole < 0) return -1;
    int result = -1;
    int sector = 0;
    uint8_t header[512], entry[MAX_ENTRY_SIZE];
    uint64_t entries_lba;
    uint32_t count, stride;
    if (ioctl(whole, BLKSSZGET, &sector) || sector < 512 || sector > 65536 || (sector & (sector - 1))) {
        close(whole);
        return -1;
    }
    if (pread(whole, header, sizeof header, (off_t)sector) != (ssize_t)sizeof header) goto done;
    if (memcmp(header, "EFI PART", 8)) goto done;
    if (le32(header + 12) < 92) goto done;
    entries_lba = le64(header + 72);
    count = le32(header + 80);
    stride = le32(header + 84);
    if (!entries_lba || !count || count > 1024 || stride < 128 || stride > sizeof entry || stride % 8) goto done;
    if (number > count) goto done;
    off_t offset = (off_t)(entries_lba * (uint64_t)sector) + (off_t)(number - 1) * (off_t)stride;
    if (pread(whole, entry, stride, offset) != (ssize_t)stride) goto done;
    char partuuid[37];
    if (memcmp(entry, (const uint8_t[16]){0}, 16) || memcmp(entry + 16, (const uint8_t[16]){0}, 16)) {
        guid_text(entry + 16, partuuid);
        if (!strcmp(partuuid, APOLLO_ROOT_PARTUUID)) result = clean ? 1 : 2;
    }
    if (result == 2) snprintf(detail, length, "%s not clean", name);
done:
    close(whole);
    unlink("/dev/diag-disk");
    if (result != 1) unlink("/dev/diag-root");
    *major_out = major;
    *minor_out = minor;
    return result;
}

static void wait_and_reboot(unsigned seconds) {
    struct timespec pause = {.tv_sec = (long)seconds, .tv_nsec = 0};
    while (nanosleep(&pause, &pause) && errno == EINTR) {}
    sync();
    reboot(RB_AUTOBOOT);
    for (;;) sleep(30);
}

int main(void) {
    if (getpid() != 1) {
        dprintf(2, "Apollo diagnose init must only run as PID 1\n");
        return 64;
    }
    umask(077);
    mkdir("/dev", 0755);
    if (mount("tmpfs", "/dev", "tmpfs", MS_NOSUID | MS_NOEXEC, "mode=0755,size=1m")) return 65;
    mknod("/dev/console", S_IFCHR | 0600, makedev(5, 1));
    mknod("/dev/null", S_IFCHR | 0666, makedev(1, 3));
    int console = open("/dev/console", O_RDWR | O_CLOEXEC);
    if (console >= 0) {
        for (int index = 0; index < 3; ++index) dup2(console, index);
        if (console > 2) close(console);
    }
    mkdir("/proc", 0755);
    mkdir("/sys", 0755);
    if (mount("proc", "/proc", "proc", MS_RDONLY | MS_NODEV | MS_NOSUID | MS_NOEXEC, NULL) ||
        mount("sysfs", "/sys", "sysfs", MS_RDONLY | MS_NODEV | MS_NOSUID | MS_NOEXEC, NULL))
        return 66;

    logf("DIAGNOSE v1 partuuid=%s uuid=%s\n", APOLLO_ROOT_PARTUUID, APOLLO_ROOT_UUID);
    char command[1024] = {0};
    if (!read_text("/proc/cmdline", command, sizeof command)) logf("cmdline=%s", command);
    else logf("cmdline=unreadable\n");

    DIR *dir = opendir("/sys/class/block");
    if (!dir) { logf("block inventory unavailable\n"); }
    unsigned partitions = 0, ext4_seen = 0, part_match = 0, uuid_match = 0;
    unsigned target_major = 0, target_minor = 0;
    if (dir) {
        struct dirent *entry;
        while ((entry = readdir(dir))) {
            if (entry->d_name[0] == '.' || !safe_name(entry->d_name)) continue;
            unsigned number, major, minor;
            if (partitioned(entry->d_name, &number)) continue;
            ++partitions;
            if (sysfs_dev(entry->d_name, &major, &minor)) continue;
            if (node_for(LOG_DEVICE, major, minor)) continue;
            int fd = open(LOG_DEVICE, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
            if (fd < 0) { unlink(LOG_DEVICE); continue; }
            uint8_t super[2048];
            ssize_t got = pread(fd, super, sizeof super, 0);
            close(fd);
            unlink(LOG_DEVICE);
            if (got != (ssize_t)sizeof super) { logf("%s read=%ld\n", entry->d_name, (long)got); continue; }
            const uint8_t *sb = super + 1024;
            if (le16(sb + 0x38) != 0xEF53) continue;
            ++ext4_seen;
            char uuid[37], partuuid[37] = "-";
            uuid_text(sb + 0x68, uuid);
            if (partition_partuuid(entry->d_name, number, partuuid)) strcpy(partuuid, "err");
            int clean = (le16(sb + 0x3A) & 1) && !(le16(sb + 0x3A) & 2) && !(le32(sb + 0x60) & 0x4);
            int uuid_ok = !strcmp(uuid, APOLLO_ROOT_UUID);
            int part_ok = !strcmp(partuuid, APOLLO_ROOT_PARTUUID);
            if (uuid_ok) ++uuid_match;
            if (part_ok) { ++part_match; target_major = major; target_minor = minor; }
            char prod_detail[128] = {0};
            unsigned pmajor = 0, pminor = 0;
            int prod = matches_like_production(entry->d_name, number, &pmajor, &pminor,
                                               prod_detail, sizeof prod_detail);
            logf("%s#%u uuid=%s clean=%d state=%04x incompat=%08x partuuid=%s match=%d/%d prod=%d %s\n",
                 entry->d_name, number, uuid, clean, le16(sb + 0x3A), le32(sb + 0x60), partuuid,
                 uuid_ok, part_ok, prod, prod_detail);
        }
        int saved = errno;
        closedir(dir);
        if (saved) logf("inventory read error %d\n", saved);
    }
    logf("summary partitions=%u ext4=%u uuid_match=%u part_match=%u\n",
         partitions, ext4_seen, uuid_match, part_match);

    if (!(target_major || target_minor)) {
        logf("no partition carries the compiled PARTUUID; nothing to mount\n");
        wait_and_reboot(APOLLO_DIAGNOSE_SECONDS);
    }

    /* The log device stays open across the handover, because /dev is moved into
     * the target root and its nodes disappear afterwards. */
    if (node_for(LOG_DEVICE, target_major, target_minor)) {
        logf("target node mknod errno=%d\n", errno);
        wait_and_reboot(APOLLO_DIAGNOSE_SECONDS);
    }
    int sink = open(LOG_DEVICE, O_RDWR | O_CLOEXEC | O_NOFOLLOW);
    uint64_t sink_size = 0;
    if (sink < 0 || ioctl(sink, BLKGETSIZE64, &sink_size) || sink_size < LOG_BYTES) {
        logf("log sink unavailable errno=%d\n", errno);
        wait_and_reboot(APOLLO_DIAGNOSE_SECONDS);
    }

    /* Everything below is the exact order of initramfs/persistent.c, with the log
     * persisted after each step so the surviving record names the first failure. */
    mkdir(ROOT_POINT, 0755);
    errno = 0;
    int mounted = mount(LOG_DEVICE, ROOT_POINT, "ext4", MS_RDONLY | MS_NOSUID | MS_NODEV, NULL);
    logf("1 mount-ro ok=%d errno=%d\n", mounted == 0, mounted ? errno : 0);
    persist(sink, sink_size);
    if (mounted) wait_and_reboot(APOLLO_DIAGNOSE_SECONDS);
    logf("2 os-release=%d sbin-init=%d\n",
         access(ROOT_POINT "/etc/os-release", R_OK) == 0,
         access(ROOT_POINT "/sbin/init", X_OK) == 0);
    persist(sink, sink_size);
    errno = 0;
    int rw = mount(NULL, ROOT_POINT, NULL, MS_REMOUNT | MS_NOSUID | MS_NODEV, NULL);
    logf("3 remount-rw ok=%d errno=%d\n", rw == 0, rw ? errno : 0);
    persist(sink, sink_size);
    if (rw) wait_and_reboot(APOLLO_DIAGNOSE_SECONDS);
    int proc_rw = 0, sys_rw = 0;
    errno = 0;
    proc_rw = mount(NULL, "/proc", NULL, MS_REMOUNT, NULL);
    int proc_errno = proc_rw ? errno : 0;
    errno = 0;
    sys_rw = mount(NULL, "/sys", NULL, MS_REMOUNT, NULL);
    logf("4 proc-rw ok=%d errno=%d sys-rw ok=%d errno=%d\n",
         proc_rw == 0, proc_errno, sys_rw == 0, sys_rw ? errno : 0);
    persist(sink, sink_size);
    logf("5 mkdir=%d\n", make_directory(ROOT_POINT "/proc") || make_directory(ROOT_POINT "/sys") ||
                          make_directory(ROOT_POINT "/dev"));
    persist(sink, sink_size);
    errno = 0;
    logf("6 chdir=%d errno=%d\n", chdir(ROOT_POINT) == 0, errno);
    persist(sink, sink_size);
    errno = 0;
    int move_proc = mount("proc", ROOT_POINT "/proc", NULL, MS_MOVE, NULL);
    int move_errno = move_proc ? errno : 0;
    errno = 0;
    int move_sys = mount("sysfs", ROOT_POINT "/sys", NULL, MS_MOVE, NULL);
    int move_sys_errno = move_sys ? errno : 0;
    errno = 0;
    int move_dev = mount("tmpfs", ROOT_POINT "/dev", NULL, MS_MOVE, NULL);
    logf("7 move proc=%d/%d sys=%d/%d dev=%d/%d\n",
         move_proc == 0, move_errno, move_sys == 0, move_sys_errno, move_dev == 0, move_dev ? errno : 0);
    persist(sink, sink_size);
    errno = 0;
    int rooted = chroot(".");
    int chroot_errno = rooted ? errno : 0;
    int entered = rooted ? -1 : chdir("/");
    logf("8 chroot=%d/%d chdir=/ %d\n", rooted == 0, chroot_errno, entered);
    persist(sink, sink_size);
    logf("9 stopping before exec so the record survives this run\n");
    persist(sink, sink_size);
    close(sink);
    wait_and_reboot(APOLLO_DIAGNOSE_SECONDS);
    return 0;
}
