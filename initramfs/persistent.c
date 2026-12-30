/* SPDX-License-Identifier: MIT
 * Apollo DualBoot Phase A persistent PID 1. Built offline, never run on hardware
 * by this repository. It is the initramfs init for omarchy-boot.img and
 * omarchy-rescue.img.
 *
 * Contract:
 *  - Block devices are only ever opened O_RDONLY, and only the single partition
 *    whose GPT unique PARTUUID and ext4 superblock UUID both equal the values
 *    compiled into this binary.
 *  - Both identifiers are checked before anything is mounted. Mounting then
 *    happens in the order the volume requires: read-only first when it is clean,
 *    or read-write straight away when the previous shutdown left a journal to
 *    replay. Replaying the volume's own journal is normal kernel behaviour and is
 *    not a repair; no filesystem checker or repair tool is ever executed.
 *  - No Android partition is mounted, formatted, checked, repaired or written.
 *  - Any failure ends in the bounded rescue path: the root is unmounted and the
 *    machine returns to the normal boot partition after APOLLO_RESCUE_SECONDS.
 *    There is no shell and no command interface.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <time.h>
#include <unistd.h>
#ifndef APOLLO_HOST_TEST
#include <sys/mount.h>
#include <sys/reboot.h>
#endif

/* Supplied by the offline build from initramfs/root-provision.json. An empty
 * value means "not provisioned": the binary then refuses every block device. */
#ifndef APOLLO_ROOT_PARTUUID
#define APOLLO_ROOT_PARTUUID ""
#endif
#ifndef APOLLO_ROOT_UUID
#define APOLLO_ROOT_UUID ""
#endif
#ifndef APOLLO_RESCUE_SECONDS
#define APOLLO_RESCUE_SECONDS 180
#endif
/* Per-image default. omarchy-boot.img is built with "root" and
 * omarchy-rescue.img with "rescue", so a lost command line can never turn the
 * rescue image into a root-mounting image. */
#ifndef APOLLO_DEFAULT_MODE
#define APOLLO_DEFAULT_MODE "rescue"
#endif
#ifndef BLKSSZGET
#define BLKSSZGET _IO(0x12, 104)
#endif

#define ROOT_DEVICE "/dev/apollo-root"
#define DISK_DEVICE "/dev/apollo-disk"
#define ROOT_POINT "/root"
#define MAX_ENTRY_SIZE 4096
#define MIN_SECTOR 512
#define MAX_SECTOR 65536

static void hex_byte(char *out, uint8_t value) {
    static const char digits[] = "0123456789abcdef";
    out[0] = digits[value >> 4];
    out[1] = digits[value & 15];
}

/* UEFI stores the first three GUID fields little-endian. */
static void guid_text(const uint8_t raw[16], char out[37]) {
    hex_byte(out + 0, raw[3]);
    hex_byte(out + 2, raw[2]);
    hex_byte(out + 4, raw[1]);
    hex_byte(out + 6, raw[0]);
    out[8] = '-';
    hex_byte(out + 9, raw[5]);
    hex_byte(out + 11, raw[4]);
    out[13] = '-';
    hex_byte(out + 14, raw[7]);
    hex_byte(out + 16, raw[6]);
    out[18] = '-';
    hex_byte(out + 19, raw[8]);
    hex_byte(out + 21, raw[9]);
    out[23] = '-';
    for (unsigned index = 0; index < 6; ++index) hex_byte(out + 24 + 2 * index, raw[10 + index]);
    out[36] = 0;
}

/* ext4 stores its UUID as a plain 16-byte array. */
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

static uint16_t le16(const uint8_t *data) {
    return (uint16_t)(data[0] | (uint16_t)data[1] << 8);
}

static uint32_t le32(const uint8_t *data) {
    return (uint32_t)data[0] | (uint32_t)data[1] << 8 | (uint32_t)data[2] << 16 | (uint32_t)data[3] << 24;
}

static uint64_t le64(const uint8_t *data) {
    return (uint64_t)le32(data) | (uint64_t)le32(data + 4) << 32;
}

/* Bounds-checked GPT header geometry. No CRC claim is made here: the header is
 * used for identity only, and a corrupt table cannot forge the ext4 UUID that is
 * checked on the same partition. */
static int gpt_geometry(const uint8_t *header, size_t bytes, uint64_t *entries_lba,
                        uint32_t *count, uint32_t *stride) {
    if (!header || bytes < 92 || memcmp(header, "EFI PART", 8)) return -1;
    uint32_t size = le32(header + 12);
    if (size < 92 || size > bytes) return -1;
    uint64_t lba = le64(header + 72);
    uint32_t total = le32(header + 80);
    uint32_t entry = le32(header + 84);
    if (!lba || !total || total > 1024 || entry < 128 || entry > MAX_ENTRY_SIZE || entry % 8) return -1;
    *entries_lba = lba;
    *count = total;
    *stride = entry;
    return 0;
}

static int gpt_partuuid(const uint8_t *entry, size_t bytes, char out[37]) {
    if (!entry || bytes < 128) return -1;
    static const uint8_t zero[16] = {0};
    if (!memcmp(entry, zero, 16) || !memcmp(entry + 16, zero, 16)) return -1;
    guid_text(entry + 16, out);
    return 0;
}

/* Reads an ext4 superblock from the first two KiB of a partition. "clean" means
 * the volume was unmounted properly; otherwise it carries a journal that the kernel
 * replays when it is mounted read-write. */
static int ext4_probe(const uint8_t *block, size_t bytes, char uuid[37], int *clean) {
    if (!block || bytes < 2048) return -1;
    const uint8_t *super = block + 1024;
    if (le16(super + 0x38) != 0xEF53) return -1;
    uuid_text(super + 0x68, uuid);
    uint16_t state = le16(super + 0x3A);
    uint32_t incompat = le32(super + 0x60);
    *clean = (state & 1) && !(state & 2) && !(incompat & 0x0004);
    return 0;
}

static int token_value(const char *text, const char *key, char *out, size_t length) {
    size_t keylen = strlen(key);
    for (const char *at = text; *at; ) {
        while (*at == ' ') ++at;
        const char *end = at;
        while (*end && *end != ' ') ++end;
        if ((size_t)(end - at) > keylen && !strncmp(at, key, keylen) && at[keylen] == '=') {
            size_t size = (size_t)(end - at) - keylen - 1;
            if (size >= length) return -1;
            memcpy(out, at + keylen + 1, size);
            out[size] = 0;
            return 1;
        }
        at = end;
    }
    return 0;
}

#ifndef APOLLO_HOST_TEST

/* /dev/kmsg mirrors these lines into the kernel ring buffer so a pstore
 * console-ramoops record can still be read after the bounded reboot. */
static int kmsg = -1;

static void note(const char *text) {
    dprintf(2, "Apollo: %s\n", text);
    if (kmsg >= 0) dprintf(kmsg, "<6>Apollo: %s\n", text);
}

/* PID 1 silently discards unhandled signals, which still returns EINTR from
 * sleep/nanosleep; a plain sleep() would shorten the bounded window. */
static void wait_window(unsigned seconds) {
    struct timespec start, now;
    if (clock_gettime(CLOCK_MONOTONIC, &start)) { sleep(seconds); return; }
    for (;;) {
        long elapsed;
        if (!clock_gettime(CLOCK_MONOTONIC, &now)) {
            elapsed = now.tv_sec - start.tv_sec;
            if (elapsed >= (long)seconds) return;
        } else {
            sleep(seconds);
            return;
        }
        struct timespec remaining = {.tv_sec = (long)seconds - elapsed, .tv_nsec = 0};
        nanosleep(&remaining, NULL);
    }
}

static void rescue(const char *reason) __attribute__((noreturn));

static void rescue(const char *reason) {
    char message[600];
    snprintf(message, sizeof message, "RESCUE: %s", reason);
    note(message);
    note("nothing writable mounted; returning to Android");
    umount2(ROOT_POINT, MNT_DETACH);
    unlink(ROOT_DEVICE);
    unlink(DISK_DEVICE);
    wait_window(APOLLO_RESCUE_SECONDS);
    note("rebooting the normal boot partition");
    reboot(RB_AUTOBOOT);
    for (;;) sleep(30);
}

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
    /* sysfs attributes always end with a newline, so this must accept it. */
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

/* Derives the parent disk name from the canonical sysfs path of the partition. */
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

/* Returns 1 for a full PARTUUID+UUID match, 2 for a match that is not clean,
 * 0 for no match, -1 for a read error. The matched device number is reported so
 * the caller can create exactly one node after the scan. */
static int matches(const char *name, unsigned number, unsigned *major_out, unsigned *minor_out,
                   char *detail, size_t length) {
    unsigned major, minor, disk_major, disk_minor;
    if (sysfs_dev(name, &major, &minor)) return -1;
    if (node_for(ROOT_DEVICE, major, minor)) return -1;
    int fd = open(ROOT_DEVICE, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return -1;
    /* One full logical block: this storage reports a 4096-byte logical block size,
     * so the probe asks for exactly one block and only inspects its first 2 KiB. */
    uint8_t super[4096];
    ssize_t got = pread(fd, super, sizeof super, 0);
    close(fd);
    if (got != (ssize_t)sizeof super) return 0;
    char uuid[37];
    int clean = 0;
    if (ext4_probe(super, sizeof super, uuid, &clean)) return 0;
    if (strcmp(uuid, APOLLO_ROOT_UUID)) return 0;
    char disk[64];
    if (disk_of(name, disk, sizeof disk)) return -1;
    if (sysfs_dev(disk, &disk_major, &disk_minor)) return -1;
    if (node_for(DISK_DEVICE, disk_major, disk_minor)) return -1;
    int whole = open(DISK_DEVICE, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (whole < 0) return -1;
    int sector = 0;
    if (ioctl(whole, BLKSSZGET, &sector) || sector < MIN_SECTOR || sector > MAX_SECTOR || (sector & (sector - 1))) {
        close(whole);
        return -1;
    }
    uint8_t header[512], entry[MAX_ENTRY_SIZE];
    uint64_t entries_lba;
    uint32_t count, stride;
    int result = -1;
    if (pread(whole, header, sizeof header, (off_t)sector) != (ssize_t)sizeof header) goto done;
    if (gpt_geometry(header, sizeof header, &entries_lba, &count, &stride) ||
        number > count || !entries_lba) goto done;
    if (stride > sizeof entry) goto done;
    off_t offset = (off_t)(entries_lba * (uint64_t)sector) + (off_t)(number - 1) * (off_t)stride;
    if (pread(whole, entry, stride, offset) != (ssize_t)stride) goto done;
    char partuuid[37];
    if (gpt_partuuid(entry, stride, partuuid)) goto done;
    if (strcmp(partuuid, APOLLO_ROOT_PARTUUID)) goto done;
    result = clean ? 1 : 2;
    if (result == 2) snprintf(detail, length, "%s (%s) was not unmounted cleanly", name, uuid);
    *major_out = major;
    *minor_out = minor;
done:
    close(whole);
    unlink(DISK_DEVICE);
    if (result != 1) unlink(ROOT_DEVICE);
    return result;
}

/* Only one block device may satisfy both identifiers; ambiguity is refused. */
/* Set by find_root when the verified root was not unmounted cleanly and therefore
 * has to be mounted read-write straight away so ext4 can replay its own journal. */
static int root_needs_recovery;

static int find_root(char *detail, size_t length) {
    if (!*APOLLO_ROOT_PARTUUID || !*APOLLO_ROOT_UUID) {
        snprintf(detail, length, "this build has no provisioned root PARTUUID/UUID");
        return -1;
    }
    DIR *dir = opendir("/sys/class/block");
    if (!dir) {
        snprintf(detail, length, "block inventory unavailable");
        return -1;
    }
    unsigned found = 0, dirty = 0, major = 0, minor = 0;
    unsigned dirty_major = 0, dirty_minor = 0;
    char other[64] = {0};
    struct dirent *entry;
    for (;;) {
        errno = 0;
        entry = readdir(dir);
        if (!entry) break;
        if (entry->d_name[0] == '.' || !safe_name(entry->d_name)) continue;
        unsigned number, device_major, device_minor;
        if (partitioned(entry->d_name, &number)) continue;
        int result = matches(entry->d_name, number, &device_major, &device_minor, detail, length);
        if (result == 1) {
            ++found;
            major = device_major;
            minor = device_minor;
        } else if (result == 2) {
            ++dirty;
            dirty_major = device_major;
            dirty_minor = device_minor;
        } else if (result < 0 && !other[0]) {
            snprintf(other, sizeof other, "%s", entry->d_name);
        }
    }
    int failed = errno;
    closedir(dir);
    if (failed) {
        snprintf(detail, length, "block inventory read failed");
        return -1;
    }
    if (found > 1 || (found && dirty)) {
        snprintf(detail, length, "more than one partition matches the compiled identifiers");
        return -1;
    }
    if (found == 1) {
        if (node_for(ROOT_DEVICE, major, minor)) {
            snprintf(detail, length, "cannot create the verified root device node");
            return -1;
        }
        root_needs_recovery = 0;
        return 0;
    }
    if (dirty > 1) {
        snprintf(detail, length, "more than one partition matches the compiled identifiers");
        return -1;
    }
    if (dirty == 1) {
        if (node_for(ROOT_DEVICE, dirty_major, dirty_minor)) {
            snprintf(detail, length, "cannot create the verified root device node");
            return -1;
        }
        root_needs_recovery = 1;
        return 0;
    }
    if (!detail[0])
        snprintf(detail, length, "no partition matches the compiled PARTUUID and ext4 UUID%s%s",
                 other[0] ? "; probe error on " : "", other);
    return -1;
}

static int make_directory(const char *path) {
    return (mkdir(path, 0755) < 0 && errno != EEXIST) ? -1 : 0;
}

/* The kernel is built with CONFIG_SCSI_SCAN_ASYNC, so the UFS partitions can
 * appear in sysfs a moment after this init runs; an immediate scan finds an empty
 * inventory and would end in the rescue path for a perfectly good root. The scan
 * is retried inside a bounded window and the last reason is reported. */
#define ROOT_SCAN_ATTEMPTS 60
#define ROOT_SCAN_PAUSE_US 250000

static int find_root_wait(char *detail, size_t length) {
    for (unsigned attempt = 1; attempt <= ROOT_SCAN_ATTEMPTS; ++attempt) {
        char current[512] = {0};
        if (!find_root(current, sizeof current)) {
            if (attempt > 1) note("verified root after waiting for the storage scan");
            return 0;
        }
        if (attempt == ROOT_SCAN_ATTEMPTS) {
            snprintf(detail, length, "%s", current[0] ? current : "no matching partition appeared");
            return -1;
        }
        usleep(ROOT_SCAN_PAUSE_US);
    }
    snprintf(detail, length, "storage scan retry loop ended unexpectedly");
    return -1;
}

#ifdef APOLLO_STAGE_LOG
/* Diagnostic build only. Each boot stage is written into one 64-byte slot of a
 * preallocated probe file whose block map is fixed at image build time, so the
 * evidence survives a hard reset even when no userspace process ever runs. It is
 * never compiled into the reviewed image. */
static unsigned stage_slot;
static const char *stage_prefix = ROOT_POINT;

static void stage(const char *message) {
    char record[64]={0};
    char path[128];
    snprintf(record, sizeof record, "s%u %s", stage_slot, message);
    snprintf(path, sizeof path, "%s/apollo/status-early.bin", stage_prefix);
    int fd = open(path, O_WRONLY | O_CLOEXEC);
    if (fd >= 0) {
        pwrite(fd, record, sizeof record, (off_t)stage_slot * 64);
        fsync(fd);
        close(fd);
    }
    ++stage_slot;
}

/* Reads a large file from the mounted root to show whether storage I/O still
 * completes after the first page. */
static long stage_read(const char *path, size_t limit) {
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return -1;
    char buffer[65536];
    size_t done = 0;
    while (done < limit) {
        ssize_t got = read(fd, buffer, sizeof buffer);
        if (got <= 0) break;
        done += (size_t)got;
    }
    close(fd);
    return (long)done;
}
#endif

/* Diagnostic only: keeps a reader of the kernel ring buffer alive across the
 * exec, so whatever the target init writes to kmsg can still be recovered from
 * the preallocated probe file. Each line owns one 128-byte slot. */
#ifdef APOLLO_STAGE_LOG
static void probe_record(int fd,unsigned slot,const char *str) {
    char row[128]={0};
    snprintf(row,sizeof row,"%s",str);
    if(slot<128 && pwrite(fd,row,sizeof row,slot*128)==128 && (slot<43 || slot%16==0)) fsync(fd);
}
static void capture_kernel_log(int source,int sink) {
    char line[8192],row[256],comm[64],wchan[64],exe[96];
    unsigned count=0;

    struct timespec base,now;
    clock_gettime(CLOCK_MONOTONIC,&base);
    unsigned next=0,point=0;
    for(;;){
        clock_gettime(CLOCK_MONOTONIC,&now);
        unsigned sec=(unsigned)(now.tv_sec-base.tv_sec);
        if(sec>=180)break;
        if(sec>=next && point<15){
            memset(comm,0,sizeof comm);memset(wchan,0,sizeof wchan);
            read_text("/proc/1/comm",comm,sizeof comm);
            read_text("/proc/1/wchan",wchan,sizeof wchan);
            ssize_t len=readlink("/proc/1/exe",exe,sizeof exe-1);
            exe[len<0?0:len]=0;
            snprintf(row,sizeof row,"T%u %.32s %.48s %.40s",sec,comm,wchan,exe);
            probe_record(sink,1+point++,row);
            char kids[128]={0},call[256]={0};
            read_text("/proc/1/task/1/children",kids,sizeof kids);
            read_text("/proc/1/syscall",call,sizeof call);
            snprintf(row,sizeof row,"pid=%d kids=%.45s syscall=%.55s",getpid(),kids,call);
            probe_record(sink,15+point,row);
            if(point==3 || point==7){
                char *save=NULL;
                unsigned index=0;
                for(char *kid=strtok_r(kids," ",&save);kid && index<6;kid=strtok_r(NULL," ",&save)){
                    char f[80],name[64]={0},wait[64]={0};
                    snprintf(f,sizeof f,"/proc/%.12s/comm",kid);read_text(f,name,sizeof name);
                    snprintf(f,sizeof f,"/proc/%.12s/wchan",kid);read_text(f,wait,sizeof wait);
                    snprintf(row,sizeof row,"child %.12s %.40s %.48s",kid,name,wait);
                    probe_record(sink,31+(point==7?6:0)+index++,row);
                }
            }
            next=sec+(sec<5?1:15);
        }
        for(int i=0;i<128;i++){
            ssize_t got=read(source,line,sizeof line-1);
            if(got<0 && errno==EPIPE)continue;
            if(got<=0)break;
            line[got]=0;
            char *msg=strchr(line,';');
            if(!msg)continue;
            msg++;
            if(atoi(line)<8 && !strstr(msg,"systemd") && !strstr(msg,"init[") &&
               !strstr(msg,"panic") && !strstr(msg,"segv") && !strstr(msg,"EXT4-fs"))continue;
            snprintf(row,sizeof row,"%u:%.116s",count,msg);
            unsigned slot=count<25?43+count:68+(count-25)%60;
            probe_record(sink,slot,row);count++;
        }
        usleep(100000);
    }

    probe_record(sink,0,"P5 watchdog expired, sync and return");
    sync();
    reboot(RB_AUTOBOOT);
    _exit(1);
}
static void start_probe(void) {
    int source=open("/dev/kmsg",O_RDONLY|O_NONBLOCK|O_CLOEXEC);
    int sink=open(ROOT_POINT "/apollo/status-boot.bin",O_WRONLY|O_NOFOLLOW|O_CLOEXEC);
    struct stat st;
    if(source<0 || sink<0 || fstat(sink,&st) || !S_ISREG(st.st_mode) || st.st_size!=16384 ||
       lseek(source,0,SEEK_END)<0)rescue("probe unavailable");
    static char zero[16384];
    if(pwrite(sink,zero,sizeof zero,0)!=sizeof zero)rescue("probe reset failed");
    probe_record(sink,0,"P5 tail probe armed");
    pid_t child=fork();
    if(child<0)rescue("probe fork failed");
    if(!child)capture_kernel_log(source,sink);
    close(source);close(sink);
}
#endif

static void boot_root(void) {
    char detail[512] = {0};
    if (find_root_wait(detail, sizeof detail)) rescue(detail);
#ifdef APOLLO_STAGE_LOG
    stage("found-root");
#endif
    if (make_directory(ROOT_POINT)) rescue("cannot create the root mount point");
    if (root_needs_recovery) {
        /* The last shutdown was not clean, so ext4 has a journal to replay and
         * refuses a read-only mount. Mounting read-write is what any Linux boot
         * does in this situation, and both identifiers were already verified on
         * this partition before a single byte is written. No filesystem checker is
         * ever run. */
        note("root was not unmounted cleanly; mounting read-write to replay the journal");
        if (mount(ROOT_DEVICE, ROOT_POINT, "ext4", MS_NOSUID | MS_NODEV, NULL))
            rescue("read-write ext4 mount with journal replay failed");
    } else if (mount(ROOT_DEVICE, ROOT_POINT, "ext4", MS_RDONLY | MS_NOSUID | MS_NODEV, NULL)) {
        rescue("read-only ext4 mount of the verified root failed");
    }
    if (access(ROOT_POINT "/etc/os-release", R_OK)) rescue("verified root has no etc/os-release");
    if (access(ROOT_POINT "/sbin/init", X_OK)) rescue("verified root has no executable sbin/init");
#ifdef APOLLO_STAGE_LOG
    stage("mounted-and-checked");
#endif
    if (!root_needs_recovery) {
        char message[128];
        snprintf(message, sizeof message, "verified %s; remounting read-write", APOLLO_ROOT_UUID);
        note(message);
        if (mount(NULL, ROOT_POINT, NULL, MS_REMOUNT | MS_NOSUID | MS_NODEV, NULL))
            rescue("remounting the verified root read-write failed");
    }
    if (make_directory(ROOT_POINT "/proc") || make_directory(ROOT_POINT "/sys") ||
        make_directory(ROOT_POINT "/dev")) rescue("target root lacks proc, sys or dev");
#ifdef APOLLO_STAGE_LOG
    stage("writable");
    {
        char line[64];
        long got = stage_read(ROOT_POINT "/usr/bin/bash", 8u * 1024u * 1024u);
        snprintf(line, sizeof line, "read-bash=%ld", got);
        stage(line);
    }
    start_probe();
    if(mount("proc",ROOT_POINT "/proc","proc",MS_NOSUID|MS_NODEV|MS_NOEXEC,NULL) ||
       mount("sysfs",ROOT_POINT "/sys","sysfs",MS_NOSUID|MS_NODEV|MS_NOEXEC,NULL) ||
       mount("devtmpfs",ROOT_POINT "/dev","devtmpfs",MS_NOSUID,"mode=0755")){
        stage(strerror(errno));rescue("diagnostic API filesystem setup failed");
    }
    stage("api-mounts-ok");
#endif
#ifdef APOLLO_P5_ACCESS
    /* The initramfs carries the NCM service that was reviewed together with this
     * kernel, and binds it over the copy inside the root filesystem. A stale
     * installed script can therefore never take the only out-of-band channel down;
     * the file on disk stays untouched. */
    #include "p5_gadget.h"
    int tmp=open("/p5-gadget",O_CREAT|O_EXCL|O_WRONLY|O_CLOEXEC,0700);
    if(tmp<0 || write(tmp,gadget_script,sizeof gadget_script-1)!=sizeof gadget_script-1 ||
       close(tmp) || mount("/p5-gadget",ROOT_POINT "/usr/local/lib/apollo/usb-gadget",NULL,MS_BIND,NULL))
        rescue("cannot stage temporary NCM service");
#ifdef APOLLO_STAGE_LOG
    stage("gadget-bind-ok");
#endif
#endif
    if (chdir(ROOT_POINT)) rescue("cannot enter the target root");
    /* /proc, /sys and /dev are deliberately not carried across. Moving them with
     * MS_MOVE failed on this kernel (EINVAL for proc, ENOENT for sys and dev), and
     * the target init mounts its own copies with the flags it needs. The
     * initramfs copies stay behind in the old root, unreachable after the chroot. */
    if (chroot(".")) rescue("chroot into the target root failed");
    if (chdir("/")) rescue("cannot enter the target root directory");
#ifdef APOLLO_STAGE_LOG
    stage_prefix = "";
    stage("chroot-ok");
#ifdef APOLLO_P5_ACCESS
    int good=open("/usr/lib/systemd/systemd-executor",O_PATH|O_CLOEXEC);
    int bad=open("/etc/os-release",O_PATH|O_CLOEXEC);
    if(good<0 || bad<0 || syscall(439,good,"",X_OK,0x1000)!=0 ||
       syscall(439,bad,"",X_OK,0x1000)!=-1 || errno!=EACCES){
        stage("access-check-failed");rescue("faccessat2 self test");
    }
    close(good);close(bad);stage("access-allow-deny-ok");
#endif
    stage("about-to-exec");
#endif
#ifndef APOLLO_STAGE_LOG
    char *const argv[] = {"/sbin/init", NULL};
#else
    char *const argv[] = {"/sbin/init","--log-target=kmsg","--log-level=debug",NULL};
    setenv("SYSTEMD_LOG_TARGET","kmsg",1);
    setenv("SYSTEMD_LOG_LEVEL","info",1);
#endif
    execv(argv[0], argv);
#ifdef APOLLO_STAGE_LOG
    stage(strerror(errno));
#endif
    rescue("executing the persistent init failed");
}

int main(void) {
    if (getpid() != 1) {
        dprintf(2, "Apollo init must only run as PID 1\n");
        return 64;
    }
    umask(077);
    if (make_directory("/dev")) return 65;
    if (mount("tmpfs", "/dev", "tmpfs", MS_NOSUID | MS_NOEXEC, "mode=0755,size=1m"))
        rescue("temporary dev mount failed");
    if (mknod("/dev/console", S_IFCHR | 0600, makedev(5, 1)) ||
        mknod("/dev/null", S_IFCHR | 0666, makedev(1, 3)) ||
        mknod("/dev/zero", S_IFCHR | 0666, makedev(1, 5)) ||
        mknod("/dev/urandom", S_IFCHR | 0600, makedev(1, 9)))
        rescue("character device setup failed");
    int console = open("/dev/console", O_RDWR | O_CLOEXEC);
    if (console >= 0) {
        for (int index = 0; index < 3; ++index) if (dup2(console, index) < 0) rescue("console setup failed");
        if (console > 2) close(console);
    }
    if (!mknod("/dev/kmsg", S_IFCHR | 0600, makedev(1, 11)))
        kmsg = open("/dev/kmsg", O_WRONLY | O_CLOEXEC | O_NOFOLLOW);
    note("persistent init; offline build; not device-validated");
    if (make_directory("/proc") || make_directory("/sys")) rescue("temporary proc or sys mount point failed");
    /* Both must be writable. This tree has one sysfs superblock for the whole
     * system: mounting it read-only here would keep /sys read-only after the
     * hand-over, which makes udev skip itself (ConditionPathIsReadWrite=/sys)
     * and breaks every service that writes a kernel tunable. The initramfs
     * only reads /proc/cmdline and scans /sys/class/block. */
    if (mount("proc", "/proc", "proc", MS_NODEV | MS_NOSUID | MS_NOEXEC, NULL) ||
        mount("sysfs", "/sys", "sysfs", MS_NODEV | MS_NOSUID | MS_NOEXEC, NULL))
        rescue("proc/sys unavailable");
    char command[1024], requested[16] = {0}, mode[16] = APOLLO_DEFAULT_MODE;
    if (read_text("/proc/cmdline", command, sizeof command)) rescue("kernel command line unreadable");
    if (token_value(command, "apollo.mode", requested, sizeof requested) < 0) rescue("invalid apollo.mode");
    if (requested[0]) memcpy(mode, requested, sizeof mode);
    if (strcmp(mode, "root")) rescue("this image runs the read-only rescue path");
    boot_root();
    rescue("unreachable persistent init return");
}

#endif /* APOLLO_HOST_TEST */
