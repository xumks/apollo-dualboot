/* SPDX-License-Identifier: MIT. Included only by the short-display profile. */
#ifdef APOLLO_KMS_DIAGNOSTIC_ONLY
#error Incompatible KMS profiles
#endif
enum { PRE_OFF, PRE_ON, APPLY_ON, ACTIVE_OFF_CHECK, APPLY_OFF, FALLBACK_CHECK, FALLBACK_OFF, EVENTS };
static int results[EVENTS]={-1,-1,-1,-1,-1,-1,-1};
static int changed,restored,active_seen,rotation_preserved,prechecked;
static struct timespec worker_start;

static int verify_snapshot(int fd,int active) {
    for (unsigned i=0;i<saved_count;i++) {
        uint32_t type=i==0 ? DRM_MODE_OBJECT_CONNECTOR:i<3 ? DRM_MODE_OBJECT_CRTC:DRM_MODE_OBJECT_PLANE;
        drmModeObjectProperties *p=drmModeObjectGetProperties(fd,saved[i].object,type);
        if (!p) return 0;
        uint64_t expected=active && saved[i].restore ? saved[i].requested:saved[i].value;
        int found=0;
        for (unsigned j=0;j<p->count_props;j++)
            if (p->props[j]==saved[i].property && p->prop_values[j]==expected) found=1;
        drmModeFreeObjectProperties(p);
        if (!found) return 0;
    }
    return 1;
}
static int transfer(int fd,drmModeAtomicReq *req,unsigned event) {
    uint32_t flags=DRM_MODE_ATOMIC_ALLOW_MODESET;
    if (event!=APPLY_ON && event!=APPLY_OFF && event!=FALLBACK_OFF)
        flags|=DRM_MODE_ATOMIC_TEST_ONLY;
    errno=0;
    int rc=drmModeAtomicCommit(fd,req,flags,NULL);
    results[event]=rc ? (errno ? errno:EIO):0;
    return results[event];
}
static int time_left(void) {
    struct timespec now;
    return !clock_gettime(CLOCK_MONOTONIC,&now) &&
        (now.tv_sec-worker_start.tv_sec)*1000000000LL+now.tv_nsec-worker_start.tv_nsec<3000000000LL;
}
#ifdef APOLLO_CYCLE
static uint32_t alt_fb;
#ifdef APOLLO_G3
#include "g3_gpu.h"
static void *maps[2];
static unsigned presented,elapsed_ms,max_gap_ms;
static int flip_error;
#else
static unsigned holds;
static int flips[4]={-1,-1,-1,-1};
static void horizontal(void *map) {
    for (unsigned y=0;y<2400;y++) {
        uint32_t *row=(uint32_t *)((char *)map+y*4352);
        uint32_t colour=y<800 || y>=1600 ? 0x0000ff : y<1200 ? 0xffffff : 0xff0000;
        for (unsigned x=0;x<1080;x++) row[x]=colour;
    }
}
#endif
static int make_alternate(int fd) {
    struct drm_mode_create_dumb d={.width=1080,.height=2400,.bpp=32};
    if (ioctl(fd,DRM_IOCTL_MODE_CREATE_DUMB,&d) || d.pitch!=4352 ||
        d.size<4352*2400 || d.size>64*1024*1024) return 0;
    struct drm_mode_map_dumb m={.handle=d.handle};
    if (ioctl(fd,DRM_IOCTL_MODE_MAP_DUMB,&m)) return 0;
    void *p=mmap(NULL,d.size,PROT_READ|PROT_WRITE,MAP_SHARED,fd,m.offset);
    if (p==MAP_FAILED) return 0;
#ifdef APOLLO_G3
    maps[1]=p;
#else
    horizontal(p);
    if (munmap(p,d.size)) return 0;
#endif
    uint32_t handles[4]={d.handle},pitches[4]={d.pitch},offsets[4]={0};
    return !drmModeAddFB2(fd,1080,2400,DRM_FORMAT_XRGB8888,handles,pitches,offsets,&alt_fb,0);
}
/* Only change FB_ID on the already active plane. Never allow a modeset here. */
static int cycle_frames(int fd,drmModeAtomicReq *off) {
    uint32_t frames[2]={alt_fb,saved[3].requested};
#ifdef APOLLO_G3
    struct timespec start,now;
    if (clock_gettime(CLOCK_MONOTONIC,&start)) return 0;
    presented=1;
    for (unsigned i=0;i<239;i++) {
        unsigned f=i+1;
#ifdef G3_MOCK
        if (mock_render_failure(f)) return 0;
#else
        if (!gpu_frame(f,maps[f%2])) return 0;
#endif
        struct timespec target=start;
        target.tv_sec+=f/20;
        target.tv_nsec+=(f%20)*50000000L;
        if(target.tv_nsec>=1000000000L){target.tv_nsec-=1000000000L;target.tv_sec++;}
#ifndef G3_MOCK
        if(clock_nanosleep(CLOCK_MONOTONIC,TIMER_ABSTIME,&target,NULL)) return 0;
#else
        (void)target;
#endif
#else
    struct timespec delay={5,0};
    for (unsigned i=0;i<3;i++) {
        if (nanosleep(&delay,NULL)) return 0;
        ++holds;
        if (i==2) return verify_snapshot(fd,1);
#endif
        drmModeAtomicReq *r=drmModeAtomicAlloc();
        if (!r) return 0;
        int ok=drmModeAtomicAddProperty(r,saved[3].object,saved[3].property,frames[i%2])>=0;
        for (unsigned j=0;ok && j<2;j++) {
            errno=0;
            ok=!drmModeAtomicCommit(fd,r,j?0:DRM_MODE_ATOMIC_TEST_ONLY,NULL);
#ifdef APOLLO_G3
            if (!ok) flip_error=errno?errno:EIO;
#else
            flips[2*i+j]=ok?0:errno?errno:EIO;
#endif
        }
        drmModeAtomicFree(r);
        if (!ok) return 0;
        saved[3].requested=frames[i%2];
        if (!verify_snapshot(fd,1) || transfer(fd,off,ACTIVE_OFF_CHECK)) return 0;
#ifdef APOLLO_G3
        if(clock_gettime(CLOCK_MONOTONIC,&now)) return 0;
        unsigned ms=((now.tv_sec-start.tv_sec)*1000000000LL+now.tv_nsec-start.tv_nsec)/1000000;
        if(ms-elapsed_ms>max_gap_ms) max_gap_ms=ms-elapsed_ms;
        elapsed_ms=ms;
        ++presented;
        if(ms>16000 || max_gap_ms>500) return 0;
        if(presented==240) {
#ifndef G3_MOCK
            struct timespec last={0,50000000};
            if(nanosleep(&last,NULL)) return 0;
#endif
            return verify_snapshot(fd,1);
        }
#endif
    }
    return 0;
}
#endif
static int show_once(int fd) {
    drmModeAtomicReq *on=drmModeAtomicAlloc(),*off=drmModeAtomicAlloc(),*disable=drmModeAtomicAlloc();
    int ok=0;
    if (!on || !off || !disable || saved_count<13) goto finish;
    for (unsigned i=0;i<saved_count;i++) {
        struct saved s=saved[i];
        if (i<5 && s.value) goto finish;
        /* An unset inactive rotation cannot be written back. Leave it
         * untouched in BOTH directions and test the resulting exact request. */
        if (!s.restore) {
            if (i<13 || s.value || s.requested!=DRM_MODE_ROTATE_0) goto finish;
            rotation_preserved=1;continue;
        }
        if (drmModeAtomicAddProperty(on,s.object,s.property,s.requested)<0 ||
            drmModeAtomicAddProperty(off,s.object,s.property,s.value)<0 ||
            (i<5 && drmModeAtomicAddProperty(disable,s.object,s.property,0)<0)) goto finish;
    }
    if (!verify_snapshot(fd,0) || transfer(fd,off,PRE_OFF) || transfer(fd,on,PRE_ON) ||
        !verify_snapshot(fd,0) || !time_left()) goto finish;
    prechecked=1;
    int failed=transfer(fd,on,APPLY_ON);
    if (failed && verify_snapshot(fd,0)) goto finish;
    /* Even a failed ioctl can leave state uncertain. Never wait in this case. */
    changed=!failed;
    active_seen=!failed && verify_snapshot(fd,1);
    int can_restore=!transfer(fd,off,ACTIVE_OFF_CHECK);
    if (active_seen && can_restore && time_left()) {
#ifdef APOLLO_CYCLE
        ok=cycle_frames(fd,off);
        can_restore=!transfer(fd,off,ACTIVE_OFF_CHECK);
#else
        struct timespec delay={2,0};
        ok=nanosleep(&delay,NULL)==0;
#endif
    }
    if (can_restore && !transfer(fd,off,APPLY_OFF)) restored=verify_snapshot(fd,0);
    if (!restored) {
        ok=0;
        if (!transfer(fd,disable,FALLBACK_CHECK) && !transfer(fd,disable,FALLBACK_OFF))
            restored=verify_snapshot(fd,0);
    }
finish:
    if (on) drmModeAtomicFree(on);
    if (off) drmModeAtomicFree(off);
    if (disable) drmModeAtomicFree(disable);
    return ok && restored;
}
static int approved_primary(const struct trial *t) {
    /* Restrict this hardware experiment to the proven Apollo routing.
     * IDs are additional guards, never a substitute for enumeration. */
    if (t->id!=80 || t->type!=DRM_PLANE_TYPE_PRIMARY || t->conflict || t->log_errno || t->limited || t->matches)
        return 0;
    for (unsigned j=0;j<STEP_COUNT;j++) if (t->steps[j]) return 0;
    return 1;
}
