/* SPDX-License-Identifier: MIT. Bounded read-only printk cursor; no ring clear. */
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <time.h>
#define KLOG_BYTES 65536u
#define KLOG_RECORDS 32u
#define KLOG_TEXT 112u
#define KLOG_PHASES 7u
#define KLOG_FORWARD_PHASE 4u
/* Pre-forward stages stop at 16 records / 32 KiB so phase 4 keeps at least
 * 16 records / 32 KiB of the total 32-record / 64 KiB bounded budget. */
#define KLOG_FORWARD_RESERVE_RECORDS 16u
#define KLOG_FORWARD_RESERVE_BYTES 32768u
struct kernel_diag {
    int fd,open_error,seek_error,read_error,phase,text_cut,budget_hit,reserve_hit,budget_phase,priority;
    unsigned records,bytes,stage_records[KLOG_PHASES],stage_matches[KLOG_PHASES];
    unsigned windows,limited,failed;
    char text[KLOG_TEXT+1];
};
static struct kernel_diag klog={.fd=-1,.phase=-1,.budget_phase=-1};
static int log_level(const char *record,size_t length) {
    unsigned priority=0;int digits=0;
    for (size_t i=0;i<length;++i) {
        char c=record[i];
        if (c==',' || c==';') break;
        if (c<'0' || c>'9') return -1;
        if (priority>100000u) return -1;
        priority=priority*10u+(unsigned)(c-'0');digits=1;
    }
    return digits ? (int)(priority&7u):-1;
}
static int log_message(struct kernel_diag *log,const char *record,size_t length,int phase) {
    int level=log_level(record,length);
    if (level<0) return 0;
    const char *start=memchr(record,';',length);
    if (!start) return 0;
    size_t offset=(size_t)(++start-record),size=length-offset;
    char line[8193];
    if (size>8192) return 0;
    memcpy(line,start,size);line[size]=0;
    /* Verified against the fixed source: SDE_ERROR is pr_err("[sde error]"...)
     * (source files prepend pr_fmt "[drm:func:line]"), DRM_ERROR is
     * KERN_ERR "[drm:func] *ERROR*", DRM_DEBUG/SDE_DEBUG are disabled unless
     * drm_debug or dynamic debug is enabled. Require an explicit error marker
     * or a warning-or-severer DRM-prefixed line so pr_info noise is excluded. */
    line[strcspn(line,"\n")]=0;
    size=strlen(line);
    int drm=strstr(line,"[drm:") || strstr(line,"[drm]");
    int error_text=strstr(line,"[sde error]") || (drm && strstr(line,"*ERROR*"));
    int drm_error=level<=4 && drm;
    if (!error_text && !drm_error) return 0;
    if (phase>=0 && (unsigned)phase<KLOG_PHASES) ++log->stage_matches[phase];
    /* Prefer the complete forward request (phase 4), then the first detailed
     * plane error over wrapper errors. Phase is collection context, not proof
     * that an asynchronous message came from that ioctl. */
    int priority=(phase==(int)KLOG_FORWARD_PHASE ? 8:0)+(strstr(line,"[sde error]plane") ? 3:strstr(line,"[sde error]") ? 2:1);
    if (priority<=log->priority) return 0;
    log->priority=priority;
    size_t kept=size>KLOG_TEXT ? KLOG_TEXT:size;
    for (size_t i=0;i<kept;++i) {
        unsigned char c=(unsigned char)line[i];
        log->text[i]=(c>=32 && c<=126 && c!='"' && c!='\\') ? (char)c:'_';
    }
    log->text[kept]=0;log->phase=phase;log->text_cut=size>kept;return 1;
}
static int scan_window;
static void kernel_log_open(void) {
    scan_window=1;
    /* /dev is the parent's RAM tmpfs. Only a fixed character node is created. */
    struct stat st;
    if (mknod("/dev/kmsg",S_IFCHR|0400,makedev(1,11)) && errno!=EEXIST) { klog.open_error=errno;return; }
    if (lstat("/dev/kmsg",&st) || !S_ISCHR(st.st_mode) || st.st_rdev!=makedev(1,11)) { klog.open_error=ENODEV;return; }
    klog.fd=open("/dev/kmsg",O_RDONLY|O_NONBLOCK|O_CLOEXEC|O_NOFOLLOW);
    if (klog.fd<0) { klog.open_error=errno;return; }
    /* SEEK_END advances only this cursor; no /proc/kmsg or ring clear. */
}
static int kernel_log_begin(unsigned phase) {
    if (klog.fd<0 || phase>=KLOG_PHASES) return 0;
    if (lseek(klog.fd,0,SEEK_END)<0) {
        klog.seek_error=errno;klog.failed|=1u<<phase;return 0;
    }
    klog.windows|=1u<<phase;
    return 1;
}
static void kernel_log_collect(int phase) {
    if (klog.fd<0 || (unsigned)phase>=KLOG_PHASES) return;
    static const unsigned limits[KLOG_PHASES]={2,2,2,4,32,3,3};
    int protected_phase=phase>=0 && (unsigned)phase<KLOG_FORWARD_PHASE;
    unsigned record_limit=protected_phase ? KLOG_RECORDS-KLOG_FORWARD_RESERVE_RECORDS:KLOG_RECORDS;
    unsigned byte_limit=protected_phase ? KLOG_BYTES-KLOG_FORWARD_RESERVE_BYTES:KLOG_BYTES;
    if (scan_window) { record_limit=4;byte_limit=8192; }
    struct timespec start,now;
    if (clock_gettime(CLOCK_MONOTONIC,&start)) goto failed;
    char record[8192];
    while (klog.records<record_limit && (scan_window ? klog.bytes<byte_limit:klog.bytes+sizeof record<=byte_limit) &&
           klog.stage_records[phase]<limits[phase]) {
        if (clock_gettime(CLOCK_MONOTONIC,&now)) goto failed;
        if ((now.tv_sec-start.tv_sec)*1000000000LL+now.tv_nsec-start.tv_nsec>=20000000LL) {
            klog.budget_hit=1;goto limited;
        }
        ssize_t n=read(klog.fd,record,scan_window ? byte_limit-klog.bytes:sizeof record);
        if (n<0) { if (errno==EAGAIN || errno==EWOULDBLOCK) return;goto failed; }
        if (!n) return;
        ++klog.records;klog.bytes+=(unsigned)n;
        if (phase>=0 && (unsigned)phase<KLOG_PHASES) ++klog.stage_records[phase];
        (void)log_message(&klog,record,(size_t)n,phase);
    }
    if (scan_window) klog.budget_hit=1;
    else if (klog.records>=KLOG_RECORDS || klog.bytes+sizeof record>KLOG_BYTES) klog.budget_hit=1;
    else if (protected_phase && (klog.records>=record_limit || klog.bytes+sizeof record>byte_limit)) klog.reserve_hit=1;
limited:
    klog.limited|=1u<<phase;
    if (klog.budget_phase<0) klog.budget_phase=phase;
    return;
failed:
    klog.failed|=1u<<phase;klog.read_error=errno;
}
