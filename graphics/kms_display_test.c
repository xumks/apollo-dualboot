/* SPDX-License-Identifier: MIT. Fake DRM only. No worker entry or device. */
#define _GNU_SOURCE
#include <assert.h>
#include <time.h>
static int fake_delay(const struct timespec *,struct timespec *);
#define nanosleep fake_delay
#define main unused_worker
#define drmModeAtomicCommit fake_commit
#define drmModeAtomicAddProperty fake_add
#define drmModeObjectGetProperties fake_get
#define drmModeFreeObjectProperties fake_free
#ifdef APOLLO_G3
#define G3_MOCK
static int mock_render_failure(unsigned);
#endif
#include "kms_bars.c"
#undef main

static unsigned writes,delays;
static int active,fail,readback;
#ifdef APOLLO_G3
static int mock_render_failure(unsigned f){ delays=f;return fail==102 && f==17; }
#endif
static drmModeAtomicReq *requests[3];
static unsigned lengths[3];
int fake_add(drmModeAtomicReq *req,uint32_t obj,uint32_t prop,uint64_t value) {
    unsigned k=0;
    while (k<3 && requests[k] && requests[k]!=req) ++k;
#ifdef APOLLO_CYCLE
    if (k==3) {
        assert(active && obj==saved[3].object && prop==saved[3].property);
        assert(value==(delays%2 ? alt_fb:103));
        return 1;
    }
#endif
    assert(k<3);requests[k]=req;
    unsigned i=lengths[k]++;
    assert(i<13 && obj==saved[i].object && prop==saved[i].property);
    assert(value==(k ? saved[i].value:saved[i].requested));
    return 1;
}
int fake_commit(int fd,drmModeAtomicReq *req,uint32_t flags,void *data) {
    assert(fd==123 && !data && lengths[0]==13 && lengths[1]==13 && lengths[2]==5);
    int test=!!(flags&DRM_MODE_ATOMIC_TEST_ONLY);
#ifdef APOLLO_CYCLE
    if (req!=requests[0] && req!=requests[1] && req!=requests[2]) {
        assert(active && flags==(test?DRM_MODE_ATOMIC_TEST_ONLY:0));
        if (fail==100+test) { errno=EINVAL;return -1; }
        return 0;
    }
#endif
    assert(flags==(unsigned)(DRM_MODE_ATOMIC_ALLOW_MODESET | (test?DRM_MODE_ATOMIC_TEST_ONLY:0)));
    int event=req==requests[0] ? (test?PRE_ON:APPLY_ON):
              req==requests[1] ? (test?(active?ACTIVE_OFF_CHECK:PRE_OFF):APPLY_OFF):
              (test?FALLBACK_CHECK:FALLBACK_OFF);
    if (!test) {
        assert(results[PRE_OFF]==0 && results[PRE_ON]==0);
        if (event==APPLY_OFF) assert(results[ACTIVE_OFF_CHECK]==0);
        if (event==FALLBACK_OFF) assert(results[FALLBACK_CHECK]==0);
        ++writes;
    }
    if (fail==98 && event==APPLY_ON) { active=1;errno=EIO;return -1; }
    if (event==fail || (fail==99 && (event==APPLY_OFF || event==FALLBACK_OFF))) {
        errno=EINVAL;return -1;
    }
    if (!test) active=event==APPLY_ON;
    return 0;
}
drmModeObjectProperties *fake_get(int fd,uint32_t obj,uint32_t type) {
    static drmModeObjectProperties p;
    static uint32_t ids[16];static uint64_t values[16];
    assert(fd==123 && obj && type);
    if (readback && active) return NULL;
    p.props=ids;p.prop_values=values;p.count_props=saved_count;
    for (unsigned i=0;i<saved_count;i++) {
        ids[i]=saved[i].property;values[i]=active && saved[i].restore?saved[i].requested:saved[i].value;
    }
    return &p;
}
void fake_free(drmModeObjectProperties *p) { assert(p); }
static int fake_delay(const struct timespec *ts,struct timespec *unused) {
#ifdef APOLLO_CYCLE
    assert(active && ts->tv_sec==5 && !unused && results[ACTIVE_OFF_CHECK]==0);
    if (fail==102) return -1;
#else
    assert(active && ts->tv_sec==2 && !unused && results[ACTIVE_OFF_CHECK]==0);
#endif
    ++delays;return 0;
}
static int simulate(int fault,int bad_read) {
    memset(requests,0,sizeof requests);memset(lengths,0,sizeof lengths);
    for (int i=0;i<EVENTS;i++) results[i]=-1;
    active=changed=restored=prechecked=active_seen=rotation_preserved=0;
    fail=fault;readback=bad_read;writes=delays=0;
    assert(!clock_gettime(CLOCK_MONOTONIC,&worker_start));
#ifdef APOLLO_CYCLE
#ifdef APOLLO_G3
    (void)fake_delay;presented=elapsed_ms=max_gap_ms=0;
    alt_fb=222;saved[3].requested=103;
#else
    alt_fb=222;holds=0;saved[3].requested=103;
#endif
#endif
    return show_once(123);
}
int main(void) {
    struct trial t={.id=80,.type=DRM_PLANE_TYPE_PRIMARY};
    assert(approved_primary(&t));t.id=58;assert(!approved_primary(&t));
    t.id=80;t.conflict=1;assert(!approved_primary(&t));
    t.conflict=0;t.steps[FULL_FORWARD]=22;assert(!approved_primary(&t));
    saved_count=14;
    for (unsigned i=0;i<saved_count;i++) saved[i]=(struct saved){1,i+1,0,i+100,1};
    saved[13]=(struct saved){1,14,0,DRM_MODE_ROTATE_0,0};
#ifdef APOLLO_CYCLE
#ifdef APOLLO_G3
    assert(simulate(-1,0) && writes==2 && presented==240 && restored && !active && rotation_preserved);
#else
    uint32_t *buf=calloc(2400,4352);assert(buf);horizontal(buf);
    assert(buf[0]==255 && buf[800*1088]==0xffffff && buf[1200*1088]==0xff0000 &&
           buf[2399*1088+1079]==255 && buf[1080]==0);free(buf);
    assert(simulate(-1,0) && writes==2 && delays==3 && holds==3 && restored && !active && rotation_preserved);
    for (int i=0;i<4;i++) assert(!flips[i]);
#endif
    for (int i=100;i<=102;i++) assert(!simulate(i,0) && restored && !active);
#else
    assert(simulate(-1,0) && writes==2 && delays==1 && restored && !active && rotation_preserved);
#endif
    assert(!simulate(PRE_ON,0) && !writes);
    assert(!simulate(PRE_OFF,0) && !writes);
    assert(!simulate(APPLY_ON,0) && !delays && !active);
    assert(!simulate(98,0) && !delays && restored && !active && writes==2);
    assert(!simulate(ACTIVE_OFF_CHECK,0) && restored && !delays && !active);
    assert(!simulate(APPLY_OFF,0) && restored && writes==3 && !active);
    assert(!simulate(-1,1) && !delays && restored);
    assert(!simulate(99,0) && !restored && active);
    puts("display mocks passed");
}
