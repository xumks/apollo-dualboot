/* SPDX-License-Identifier: MIT. All atomic writes are replaced with memory mocks. */
#define main kms_worker_main
#define drmModeAtomicCommit mock_commit
#define drmModeAtomicAddProperty mock_add
#define drmModeObjectGetProperties mock_props
#define drmModeGetProperty mock_prop
#define drmModeFreeObjectProperties mock_free_props
#define drmModeFreeProperty mock_free_prop
#define _GNU_SOURCE
#include <unistd.h>
off_t mock_seek(int,off_t,int);
ssize_t mock_read(int,void *,size_t);
#define lseek mock_seek
#define read mock_read
#include "kms_bars.c"
#undef main
#undef read
#undef lseek
#include <assert.h>
static unsigned pending,seeks,kind;
off_t mock_seek(int fd,off_t offset,int whence) {
    assert(fd==50 && !offset && whence==SEEK_END);
    pending=0;++seeks;return 0;
}
ssize_t mock_read(int fd,void *buf,size_t size) {
    if (fd!=50) return read(fd,buf,size);
    if (!pending) { errno=EAGAIN;return -1; }
    --pending;
    const char *line=seeks==3 ? "3,8,0,-;[sde error]plane63 pipe:2 used in cont-splash on crtc:129" : seeks==1 ? "3,42,0,-;[drm:test] [sde error]plane58 rejected" : "3,1,0,-;other *ERROR*";
    assert(strlen(line)<size);memcpy(buf,line,strlen(line));return strlen(line);
}
drmModeObjectProperties *mock_props(int fd,uint32_t obj,uint32_t type) {
    static uint32_t ids[]={1,2};static uint64_t values[2];
    static drmModeObjectProperties props={.count_props=2,.props=ids,.prop_values=values};
    assert(fd==123 && obj==58 && type==DRM_MODE_OBJECT_PLANE);
    if (!kind) { errno=EPERM;return NULL; }
    return &props;
}
drmModePropertyRes *mock_prop(int fd,uint32_t id) {
    static drmModePropertyRes prop;
    assert(fd==123);
    if (kind==1 && id==1) { errno=EACCES;return NULL; }
    strcpy(prop.name,kind==3 ? "IN_FORMATS":"other");return &prop;
}
void mock_free_props(drmModeObjectProperties *p) { assert(p); }
void mock_free_prop(drmModePropertyRes *p) { assert(p); }

static uint32_t seen_ids[16];static uint64_t seen_values[16];
static unsigned seen_count,calls;
int mock_add(drmModeAtomicReq *r,uint32_t object,uint32_t id,uint64_t value) {
    assert(r && object==1 && seen_count<16);
    seen_ids[seen_count]=id;seen_values[seen_count++]=value;return (int)seen_count;
}
int mock_commit(int fd,drmModeAtomicReq *r,uint32_t flags,void *data) {
    static const unsigned counts[]={14,3,13,14,15,15,14};
    assert(fd==123 && r && !data && calls<7);
    static const unsigned order[]={0,1,2,4,3,5,6};
    unsigned step=(seeks==3 && calls==4) ? RESTORE_BASELINE:order[calls];
    if (step==FULL_FORWARD) assert(!pending);
    pending=step==FULL_FORWARD ? 16:40;
    assert(flags==(DRM_MODE_ATOMIC_TEST_ONLY|DRM_MODE_ATOMIC_ALLOW_MODESET));
    assert(seen_count==counts[step]);
    for (unsigned i=0;i<seen_count;++i) {
        if (step==BASELINE || step==RESTORE_BASELINE) assert(seen_ids[i]!=15 && seen_values[i]==0);
        if (step==MODE_ONLY) assert(seen_ids[i]<=3);
        if (step==DORMANT_GEOMETRY) assert(seen_ids[i]!=4 && seen_ids[i]!=5);
        if (step==PLANE_DEFAULT) assert(seen_ids[i]!=14);
        if (step==SMALL_RECT && (seen_ids[i]==8 || seen_ids[i]==9)) assert(seen_values[i]==(64u<<16));
        if (step==SMALL_RECT && (seen_ids[i]==12 || seen_ids[i]==13)) assert(seen_values[i]==64);
    }
    seen_count=0;errno=EINVAL;calls++;return step==FULL_FORWARD && seeks!=2 ? -1:0;
}
int main(void) {
    char *args[]={"memory-test","--selftest",NULL};
    assert(kms_worker_main(2,args)==0);
    assert(linear_formats(123,58)==-2 && in_formats_errno==EPERM);
    kind=1;assert(linear_formats(123,58)==-9 && in_formats_errno==EACCES);
    kind=2;assert(linear_formats(123,58)==-1 && !in_formats_errno);
    kind=3;assert(linear_formats(123,58)==-3 && !in_formats_errno);
    klog.fd=50;
    saved_count=15;translation_property=14;
    for (unsigned i=0;i<saved_count;++i) saved[i]=(struct saved){1,i+1,0,i+100,1};
    saved[14].restore=0;
    struct saved original[16];memcpy(original,saved,sizeof original);
    assert(!candidate(60,1,0,1,1) && !candidate(58,1,0,1,1));
    assert(candidate(61,1,0,1,1) && candidate(62,0,0,1,1));
    assert(!candidate(63,0,1,1,1) && !candidate(64,2,0,1,1));
    assert(!candidate(65,0,0,0,1) && !candidate(66,1,0,1,0));
    scan_window=1;
    struct trial t={.id=61};
    assert(!evaluate(123,&t) && t.steps[FULL_FORWARD]==EINVAL && !t.steps[6]);
    assert(calls==STEP_COUNT && !memcmp(original,saved,sizeof original));
    assert(klog.windows==16 && !klog.failed && klog.phase==4 && klog.records==4);
    assert(klog.stage_matches[4]==4 && klog.stage_matches[0]==0 && klog.stage_records[3]==0);
    calls=0;
    struct trial second={.id=62};
    assert(evaluate(123,&second) && calls==7 && seeks==2 && second.matches==0 && second.records==4);
    calls=0;
    struct trial splash={.id=63,.steps={-1,-1,-1,-1,-1,-1,-1}};
    assert(!evaluate(123,&splash) && calls==5 && splash.conflict && splash.steps[6]==0);
    assert(splash.steps[3]==-1 && splash.steps[5]==-1);
    puts("{\"all_seven_commits_test_only\":true,\"requests_independent\":true,\"device_access\":false}");
    return 0;
}
