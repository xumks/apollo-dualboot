/* SPDX-License-Identifier: MIT; fixed KMS colour bars, no desktop or GPU work. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>
#include <xf86drm.h>
#include <xf86drmMode.h>
#include <drm_fourcc.h>
#include "kms_diag.h"
_Static_assert(sizeof(drmModeModeInfo)==sizeof(struct drm_mode_modeinfo),"Mode blob ABI size differs");

struct saved { uint32_t object,property;uint64_t value,requested;int restore; };
static struct saved saved[16];static unsigned saved_count;
/* Step indices are stable in the NCM result and kernel log phase field. */
enum { BASELINE,MODE_ONLY,DORMANT_GEOMETRY,PLANE_DEFAULT,FULL_FORWARD,SMALL_RECT,RESTORE_BASELINE,STEP_COUNT };
_Static_assert(FULL_FORWARD==4,"Kernel log focus phase differs");
_Static_assert(STEP_COUNT==KLOG_PHASES,"Kernel log phase count differs");
_Static_assert(KLOG_FORWARD_PHASE==(unsigned)FULL_FORWARD,"Kernel log forward phase differs");
_Static_assert(KLOG_FORWARD_RESERVE_RECORDS<KLOG_RECORDS,"Kernel log record reserve invalid");
_Static_assert(KLOG_FORWARD_RESERVE_BYTES<KLOG_BYTES,"Kernel log byte reserve invalid");
static uint32_t translation_property;
static int step_value(unsigned step,unsigned i,uint64_t *value) {
    struct saved *s=&saved[i];
    *value=s->requested;
    if (step==BASELINE || step==RESTORE_BASELINE) { *value=s->value;return s->restore; }
    if (step==MODE_ONLY) return i<3;
    if (step==DORMANT_GEOMETRY && (i==3 || i==4)) return 0;
    if (step==PLANE_DEFAULT && s->property==translation_property) return 0;
    if (step==SMALL_RECT) {
        if (i==7 || i==8) *value=64u<<16;
        if (i==11 || i==12) *value=64;
    }
    return 1;
}
static int run_step(int fd,unsigned step) {
    drmModeAtomicReq *r=drmModeAtomicAlloc();
    if (!r) return ENOMEM;
    for (unsigned i=0;i<saved_count;++i) {
        uint64_t value;
        if (step_value(step,i,&value) && drmModeAtomicAddProperty(r,saved[i].object,saved[i].property,value)<0) {
            drmModeAtomicFree(r);return ENOMEM;
        }
    }
    int ready=step==FULL_FORWARD && kernel_log_begin(step);
    errno=0;
    int error=drmModeAtomicCommit(fd,r,DRM_MODE_ATOMIC_TEST_ONLY|DRM_MODE_ATOMIC_ALLOW_MODESET,NULL) ? (errno ? errno:EIO):0;
    if (ready) kernel_log_collect((int)step);
    drmModeAtomicFree(r);return error;
}
/* 0 means omit a setter for an unchanged inactive TEST_ONLY baseline. It does
 * not normalize the old state or permit real scanout restoration. */
static int rotation_restore_policy(uint64_t old,int inactive_state,int diagnostic) {
    uint64_t bits=old & DRM_MODE_ROTATE_MASK;
    if (bits && !(bits&(bits-1))) return 1;
    return old==0 && inactive_state && diagnostic ? 0:-1;
}
/* 0 found, -1 property absent, -2 object query failed. */
static int property_lookup(int fd,uint32_t object,uint32_t type,const char *name,uint32_t *id,uint64_t *value) {
    errno=0;
    drmModeObjectProperties *p=drmModeObjectGetProperties(fd,object,type);
    if (!p) return -2;
    int found=-1,lookup_error=0;
    for (uint32_t i=0;i<p->count_props;++i) {
        errno=0;
        drmModePropertyRes *r=drmModeGetProperty(fd,p->props[i]);
        if (!r && !lookup_error) lookup_error=errno ? errno:EIO;
        if (r && !strcmp(r->name,name)) { *id=r->prop_id;*value=p->prop_values[i];found=0; }
        if (r) drmModeFreeProperty(r);
    }
    drmModeFreeObjectProperties(p);
    if (found<0 && lookup_error) { errno=lookup_error;return -3; }
    return found;
}
static int property(int fd,uint32_t object,uint32_t type,const char *name,uint32_t *id,uint64_t *value) {
    return property_lookup(fd,object,type,name,id,value)<0 ? -1:0;
}
static int add(int fd,drmModeAtomicReq *r,uint32_t object,uint32_t type,const char *name,uint64_t value) {
    uint32_t id;uint64_t old;
    if (saved_count>=16 || property(fd,object,type,name,&id,&old)) return -1;
    saved[saved_count++]=(struct saved){object,id,old,value,1};
    return drmModeAtomicAddProperty(r,object,id,value)<0 ? -1:0;
}
static int inactive(int fd,uint32_t object,uint32_t type,const char *name) {
    uint32_t id;uint64_t value;
    return !property(fd,object,type,name,&id,&value) && value==0;
}
/* IN_FORMATS is evidence about advertised modifiers, not a replacement for
 * TEST_ONLY. Status 1 present pair, 0 absent pair; negative distinguishes a
 * missing property from lookup or GETPROPBLOB read failures and malformed data. */
enum linear_formats_status {
    LINEAR_FORMATS_PAIR_PRESENT=1,
    LINEAR_FORMATS_PAIR_ABSENT=0,
    LINEAR_FORMATS_PROPERTY_MISSING=-1,
    LINEAR_FORMATS_PROPERTY_QUERY_FAILED=-2,
    LINEAR_FORMATS_BLOB_ID_UNAVAILABLE=-3,
    LINEAR_FORMATS_LENGTH_QUERY_FAILED=-4,
    LINEAR_FORMATS_LENGTH_INVALID=-5,
    LINEAR_FORMATS_DATA_READ_FAILED=-6,
    LINEAR_FORMATS_LENGTH_CHANGED=-7,
    LINEAR_FORMATS_BLOB_MALFORMED=-8
};
static int linear_blob(const unsigned char *data,size_t size) {
    struct drm_format_modifier_blob header;
    if (size<sizeof header || size>8192) return -2;
    memcpy(&header,data,sizeof header);
    if (header.version!=1 || header.flags || header.count_formats>256 || header.count_modifiers>128 ||
        header.formats_offset<sizeof header || header.modifiers_offset<sizeof header ||
        (uint64_t)header.formats_offset+(uint64_t)header.count_formats*4>size ||
        (uint64_t)header.modifiers_offset+(uint64_t)header.count_modifiers*sizeof(struct drm_format_modifier)>size) return -2;
    for (unsigned i=0;i<header.count_formats;++i) {
        uint32_t format;memcpy(&format,data+header.formats_offset+i*4,4);
        if (format!=DRM_FORMAT_XRGB8888) continue;
        for (unsigned j=0;j<header.count_modifiers;++j) {
            struct drm_format_modifier modifier;
            memcpy(&modifier,data+header.modifiers_offset+j*sizeof modifier,sizeof modifier);
            if (!modifier.modifier && i>=modifier.offset && i-modifier.offset<64 &&
                (modifier.formats&(1ULL<<(i-modifier.offset)))) return 1;
        }
    }
    return 0;
}
static int in_formats_errno;
static int linear_formats(int fd,uint32_t plane) {
    uint32_t id;uint64_t value;
    in_formats_errno=0;
    int found=property_lookup(fd,plane,DRM_MODE_OBJECT_PLANE,"IN_FORMATS",&id,&value);
    if (found<=-2) { in_formats_errno=errno ? errno:EIO;return found==-3 ? -9:LINEAR_FORMATS_PROPERTY_QUERY_FAILED; }
    if (found<0) return LINEAR_FORMATS_PROPERTY_MISSING;
    if (!value || value>UINT32_MAX) return LINEAR_FORMATS_BLOB_ID_UNAVAILABLE;
    struct drm_mode_get_blob blob={.blob_id=(uint32_t)value};
    errno=0;
    if (ioctl(fd,DRM_IOCTL_MODE_GETPROPBLOB,&blob)) { in_formats_errno=errno;return LINEAR_FORMATS_LENGTH_QUERY_FAILED; }
    if (!blob.length || blob.length>8192) return LINEAR_FORMATS_LENGTH_INVALID;
    unsigned char bytes[8192];uint32_t length=blob.length;
    blob.data=(uintptr_t)bytes;errno=0;
    if (ioctl(fd,DRM_IOCTL_MODE_GETPROPBLOB,&blob)) { in_formats_errno=errno;return LINEAR_FORMATS_DATA_READ_FAILED; }
    if (blob.length!=length) return LINEAR_FORMATS_LENGTH_CHANGED;
    int result=linear_blob(bytes,length);
    return result<0 ? LINEAR_FORMATS_BLOB_MALFORMED:result;
}
static int nonsecure(int fd,drmModeAtomicReq *request,uint32_t plane) {
    uint32_t id;uint64_t old;
    int status=property_lookup(fd,plane,DRM_MODE_OBJECT_PLANE,"fb_translation_mode",&id,&old);
    if (status) return status==-1 ? 0:-1;
    drmModePropertyRes *p=drmModeGetProperty(fd,id);if (!p) return -1;
    int found=0;uint64_t value=0;
    for (int i=0;i<p->count_enums;++i) if (!strcmp(p->enums[i].name,"non_sec")) { found=1;value=p->enums[i].value; }
    drmModeFreeProperty(p);
    return found ? add(fd,request,plane,DRM_MODE_OBJECT_PLANE,"fb_translation_mode",value):-1;
}
static void fill(void *mapping,uint32_t pitch) {
    static const uint32_t colours[]={0xffffff,0xffff00,0x00ffff,0x00ff00,0xff00ff,0xff0000,0x0000ff,0};
    for (unsigned y=0;y<2400;++y) {
        uint32_t *row=(uint32_t *)((unsigned char *)mapping+(size_t)y*pitch);
        for (unsigned x=0;x<1080;++x) row[x]=colours[x*8/1080];
    }
}

#define SCAN_MAX 8
struct trial {
    uint32_t id;
    int type,format,steps[STEP_COUNT],log_errno,limited,conflict;
    unsigned records,matches;
};
_Static_assert(SCAN_MAX*4<=KLOG_RECORDS && SCAN_MAX*8192<=KLOG_BYTES,"Scan log budget");
static struct trial trials[SCAN_MAX];
static unsigned count,eligible,excluded,unreadable;
static uint32_t first_primary;
static char summary[KLOG_TEXT+1];
static uint32_t summary_id;
static int summary_rank;
static int candidate(uint32_t id,uint64_t type,int virt,int compatible,int idle) {
    if (type==DRM_PLANE_TYPE_PRIMARY && !first_primary) first_primary=id;
    /* Previous Apollo trace: plane 58 was the first physical primary (pipe 1).
     * Exclude both identities independently if DRM object numbers change. */
    if (id==58 || id==first_primary || virt ||
        (type!=DRM_PLANE_TYPE_PRIMARY && type!=DRM_PLANE_TYPE_OVERLAY)) return 0;
    return compatible && idle;
}
static int enumerate(int fd,drmModePlaneRes *planes,uint32_t crtc,int index) {
    if (planes->count_planes>32) return -1;
    struct trial pool[32]={0};
    for (unsigned i=0;i<planes->count_planes;i++) {
        uint32_t id=planes->planes[i],prop;
        uint64_t type,attached,fb,unused;
        if (property(fd,id,DRM_MODE_OBJECT_PLANE,"CRTC_ID",&prop,&attached) || attached==crtc ||
            property(fd,id,DRM_MODE_OBJECT_PLANE,"type",&prop,&type)) return -1;
        if (type==DRM_PLANE_TYPE_PRIMARY && !first_primary) first_primary=id;
        int virt=property_lookup(fd,id,DRM_MODE_OBJECT_PLANE,"multirect_mode",&prop,&unused);
        if (virt < -1 || property(fd,id,DRM_MODE_OBJECT_PLANE,"FB_ID",&prop,&fb)) { ++unreadable;continue; }
        drmModePlane *p=drmModeGetPlane(fd,id);
        if (!p) { ++unreadable;continue; }
        int xrgb=0;
        for (unsigned f=0;f<p->count_formats;f++) xrgb|=p->formats[f]==DRM_FORMAT_XRGB8888;
        int ok=candidate(id,type,virt==0,xrgb && (p->possible_crtcs&(1u<<index)),
                         !fb && !attached && !p->fb_id && !p->crtc_id);
        drmModeFreePlane(p);
        if (!ok) { ++excluded;continue; }
        int fmt=linear_formats(fd,id);
        if (fmt!=1 && fmt!=-1) { if (!fmt) ++excluded;else ++unreadable;continue; }
        pool[eligible++]=(struct trial){.id=id,.type=(int)type,.format=fmt};
    }
    for (int pass=0;pass<2;pass++) for (unsigned i=0;i<eligible && count<SCAN_MAX;i++) {
        if (pool[i].type!=(pass ? DRM_PLANE_TYPE_OVERLAY:DRM_PLANE_TYPE_PRIMARY)) continue;
        trials[count]=pool[i];
        for (unsigned j=0;j<STEP_COUNT;j++) trials[count].steps[j]=-1;
        ++count;
    }
    return count ? 0:-1;
}
static int baseline_idle(int fd,uint32_t conn,uint32_t crtc,uint32_t plane) {
    return inactive(fd,conn,DRM_MODE_OBJECT_CONNECTOR,"CRTC_ID") &&
           inactive(fd,crtc,DRM_MODE_OBJECT_CRTC,"ACTIVE") &&
           inactive(fd,crtc,DRM_MODE_OBJECT_CRTC,"MODE_ID") &&
           inactive(fd,plane,DRM_MODE_OBJECT_PLANE,"FB_ID") &&
           inactive(fd,plane,DRM_MODE_OBJECT_PLANE,"CRTC_ID");
}
static int prepare(int fd,uint32_t conn,uint32_t crtc,uint32_t plane,uint32_t fb,uint32_t blob) {
    saved_count=0;translation_property=0;
    if (!baseline_idle(fd,conn,crtc,plane)) return -1;
    drmModeAtomicReq *request=drmModeAtomicAlloc();
    if (!request) return -1;
    int result=-1;
#define ADD(obj,type,name,value) do { if (add(fd,request,obj,type,name,value)) goto cleanup; } while (0)
    ADD(conn,DRM_MODE_OBJECT_CONNECTOR,"CRTC_ID",crtc);
    ADD(crtc,DRM_MODE_OBJECT_CRTC,"MODE_ID",blob);ADD(crtc,DRM_MODE_OBJECT_CRTC,"ACTIVE",1);
    const char *names[]={"FB_ID","CRTC_ID","SRC_X","SRC_Y","SRC_W","SRC_H","CRTC_X","CRTC_Y","CRTC_W","CRTC_H"};
    uint64_t values[]={fb,crtc,0,0,1080u<<16,2400u<<16,0,0,1080,2400};
    for (unsigned i=0;i<10;++i) ADD(plane,DRM_MODE_OBJECT_PLANE,names[i],values[i]);
    for (unsigned i=0;i<5;i++) if (saved[i].value) goto cleanup;
    unsigned before=saved_count;
    if (nonsecure(fd,request,plane)) goto cleanup;
    if (saved_count>before) {
        translation_property=saved[before].property;
        if (saved[before].value!=saved[before].requested) goto cleanup;
    }
    uint32_t id;uint64_t old;
    int rot=property_lookup(fd,plane,DRM_MODE_OBJECT_PLANE,"rotation",&id,&old);
    if (rot < -1) goto cleanup;
    if (!rot) {
        ADD(plane,DRM_MODE_OBJECT_PLANE,"rotation",DRM_MODE_ROTATE_0);
        int policy=rotation_restore_policy(saved[saved_count-1].value,1,1);
        if (policy<0) goto cleanup;
        saved[saved_count-1].restore=policy;
    }
    result=0;
cleanup:
    drmModeAtomicFree(request);return result;
#undef ADD
}
static int evaluate(int fd,struct trial *t) {
    klog=(struct kernel_diag){.fd=klog.fd,.open_error=klog.open_error,.phase=-1,.budget_phase=-1};
    /* Test the logged binding first. Do not retry a known splash pipe. */
    static const unsigned order[]={BASELINE,MODE_ONLY,DORMANT_GEOMETRY,FULL_FORWARD,PLANE_DEFAULT,SMALL_RECT,RESTORE_BASELINE};
    for (unsigned n=0;n<STEP_COUNT;n++) {
        unsigned j=order[n];
        if (j!=BASELINE && j!=RESTORE_BASELINE && (t->steps[BASELINE] || t->conflict)) continue;
        t->steps[j]=run_step(fd,j);
        if (j==FULL_FORWARD && strstr(klog.text,"used in cont-splash")) {
            t->conflict=1;
        }
    }
    t->log_errno=klog.open_error ? klog.open_error:klog.seek_error ? klog.seek_error:klog.read_error;
    t->records=klog.records;t->matches=klog.stage_matches[FULL_FORWARD];t->limited=!!klog.limited;
    int rank=t->conflict ? 1:2;
    if (klog.text[0] && rank>summary_rank) {
        summary_rank=rank;summary_id=t->id;memcpy(summary,klog.text,sizeof summary);
    }
    return !t->steps[BASELINE] && !t->steps[MODE_ONLY] && !t->steps[FULL_FORWARD] &&
           !t->steps[RESTORE_BASELINE] && !t->conflict;
}

#ifdef APOLLO_KMS_SHORT_DISPLAY
#include "kms_display.h"
#endif
int main(int argc,char **argv) {
    if (argc==2 && !strcmp(argv[1],"--selftest")) {
        struct kernel_diag sample={0};
        const char message[]="3,10,20,-;[sde error]bad \"value\"\\\n";
        if (!log_message(&sample,message,sizeof(message)-1,FULL_FORWARD) || sample.phase!=FULL_FORWARD ||
            sample.stage_matches[FULL_FORWARD]!=1 ||
            strchr(sample.text,'"') || strchr(sample.text,'\\') || strchr(sample.text,'\n')) return 5;
        /* Actual fixed-source prefixes: pr_fmt "[drm:func:line] " on SDE_ERROR
         * and drm_err "[drm:func] *ERROR*"; pr_info noise must not match. */
        const char prefixed[]="3,11,20,-;[drm:sde_plane_sspp_atomic_check:2670] [sde error]plane58 invalid source\n";
        sample=(struct kernel_diag){0};
        if (!log_message(&sample,prefixed,sizeof(prefixed)-1,PLANE_DEFAULT) || sample.phase!=PLANE_DEFAULT ||
            sample.stage_matches[PLANE_DEFAULT]!=1 || !strstr(sample.text,"[sde error]plane58")) return 16;
        const char drm_error[]="3,12,20,-;[drm:sde_plane_atomic_check] *ERROR* mode:0 fb:1\n";
        sample=(struct kernel_diag){0};
        if (!log_message(&sample,drm_error,sizeof(drm_error)-1,FULL_FORWARD) ||
            sample.phase!=FULL_FORWARD || !strstr(sample.text,"*ERROR*")) return 17;
        const char info_noise[]="6,13,20,-;[drm:sde_plane_sspp_atomic_check:2645] info noise\n";
        sample=(struct kernel_diag){0};
        if (log_message(&sample,info_noise,sizeof(info_noise)-1,0)) return 18;
        char long_message[300];memset(long_message,'x',sizeof long_message);
        sample=(struct kernel_diag){0};
        const char prefix[]="3,0,0,-;[sde error]";
        memcpy(long_message,prefix,sizeof(prefix)-1);
        if (!log_message(&sample,long_message,sizeof long_message,SMALL_RECT) || !sample.text_cut || strlen(sample.text)!=KLOG_TEXT) return 6;
        if (log_message(&sample,"3,0,0,-;unrelated",18,0) || log_message(&sample,"missing separator",17,0)) return 7;
        int pair[2];
        if (pipe2(pair,O_CLOEXEC|O_NONBLOCK) || write(pair[1],message,sizeof(message)-1)!=(ssize_t)(sizeof(message)-1)) return 9;
        klog=(struct kernel_diag){.fd=pair[0],.phase=-1,.budget_phase=-1};
        kernel_log_collect(FULL_FORWARD);
        if (klog.records!=1 || klog.bytes!=sizeof(message)-1 || klog.phase!=FULL_FORWARD || klog.read_error ||
            klog.stage_records[FULL_FORWARD]!=1 || klog.stage_matches[FULL_FORWARD]!=1 || klog.reserve_hit) return 10;
        close(pair[0]);close(pair[1]);
        /* Reserve gate: at the non-forward record ceiling, early stages stop
         * while the full-forward phase still reads the pending record. */
        if (pipe2(pair,O_CLOEXEC|O_NONBLOCK) || write(pair[1],prefixed,sizeof(prefixed)-1)!=(ssize_t)(sizeof(prefixed)-1)) return 19;
        klog=(struct kernel_diag){.fd=pair[0],.phase=-1,.budget_phase=-1,.records=KLOG_RECORDS-KLOG_FORWARD_RESERVE_RECORDS};
        kernel_log_collect(PLANE_DEFAULT);
        if (klog.records!=KLOG_RECORDS-KLOG_FORWARD_RESERVE_RECORDS || !klog.reserve_hit || klog.budget_hit ||
            klog.budget_phase!=PLANE_DEFAULT || klog.stage_records[PLANE_DEFAULT]) return 20;
        klog.budget_phase=-1;
        kernel_log_collect(FULL_FORWARD);
        if (klog.records!=KLOG_RECORDS-KLOG_FORWARD_RESERVE_RECORDS+1 || klog.phase!=FULL_FORWARD ||
            klog.stage_records[FULL_FORWARD]!=1 || klog.stage_matches[FULL_FORWARD]!=1) return 21;
        klog=(struct kernel_diag){.fd=pair[0],.phase=-1,.budget_phase=-1};
        klog.records=KLOG_RECORDS;kernel_log_collect(0);
        if (!klog.budget_hit) return 11;
        klog=(struct kernel_diag){.fd=pair[0],.phase=-1,.budget_phase=-1};
        klog.bytes=KLOG_BYTES;kernel_log_collect(0);
        if (!klog.budget_hit) return 12;
        close(pair[0]);close(pair[1]);klog=(struct kernel_diag){.fd=-1,.phase=-1,.budget_phase=-1};
        saved_count=15;for (unsigned i=0;i<saved_count;++i) saved[i]=(struct saved){1,i+1,0,i+100,1};
        saved[14].restore=0;translation_property=saved[13].property;
        uint64_t value;
        if (step_value(BASELINE,14,&value) || step_value(MODE_ONLY,3,&value) ||
            step_value(DORMANT_GEOMETRY,3,&value) || step_value(DORMANT_GEOMETRY,4,&value) ||
            step_value(PLANE_DEFAULT,13,&value) || !step_value(FULL_FORWARD,13,&value) ||
            !step_value(SMALL_RECT,7,&value) || value!=(64u<<16) ||
            !step_value(SMALL_RECT,11,&value) || value!=64) return 8;
        unsigned char formats[sizeof(struct drm_format_modifier_blob)+4+sizeof(struct drm_format_modifier)]={0};
        struct drm_format_modifier_blob header={.version=1,.count_formats=1,.formats_offset=sizeof header,
            .count_modifiers=1,.modifiers_offset=sizeof header+4};
        struct drm_format_modifier modifier={.formats=1};uint32_t format=DRM_FORMAT_XRGB8888;
        memcpy(formats,&header,sizeof header);memcpy(formats+sizeof header,&format,4);
        memcpy(formats+sizeof header+4,&modifier,sizeof modifier);
        if (linear_blob(formats,sizeof formats)!=1 || linear_blob(formats,2)!=-2) return 13;
        modifier.formats=0;memcpy(formats+sizeof header+4,&modifier,sizeof modifier);
        if (linear_blob(formats,sizeof formats)!=0) return 14;
        header.formats_offset=UINT32_MAX;memcpy(formats,&header,sizeof header);
        if (linear_blob(formats,sizeof formats)!=-2) return 15;
        if (rotation_restore_policy(0,1,1)!=0 || rotation_restore_policy(0,0,1)!=-1 ||
            rotation_restore_policy(0,1,0)!=-1 || rotation_restore_policy(1,1,1)!=1 ||
            rotation_restore_policy(3,1,1)!=-1) return 4;
        uint32_t pitch=1080*4+64;unsigned char *p=malloc((size_t)pitch*2400);
        if (!p) return 1;
        memset(p,0xa5,(size_t)pitch*2400);fill(p,pitch);
        for (unsigned y=0;y<2400;++y) for (unsigned x=1080*4;x<pitch;++x) if (p[(size_t)y*pitch+x]!=0xa5) return 2;
        int ok=((uint32_t *)p)[0]==0xffffff && ((uint32_t *)p)[1079]==0;
        free(p);puts("{\"pitch_padding_preserved\":true,\"rotation_restore_policy\":true,\"diagnostic_policy\":true,"
            "\"klog_stage_counters\":true,\"klog_forward_reserve\":true,\"log_filter_verified\":true,"
            "\"linear_formats_status\":true,\"device_access\":false}");return ok ? 0:3;
    }
    int display=argc==2 && !strcmp(argv[1],"--display");
    if (display || !(argc==1 || (argc==2 && !strcmp(argv[1],"--test-only")))) return 64;
#ifdef APOLLO_KMS_SHORT_DISPLAY
    if (argc!=1 || getppid()!=1 || clock_gettime(CLOCK_MONOTONIC,&worker_start)) return 64;
#endif
#ifdef APOLLO_CYCLE
    alarm(25);
#else
    alarm(8);
#endif
    int fd=-1,passed=0;const char *failure="open";
    uint32_t fb=0,blob=0;void *map=MAP_FAILED;
    struct drm_mode_create_dumb dumb={.width=1080,.height=2400,.bpp=32};
    drmModeRes *resources=NULL;drmModeConnector *connector=NULL;drmModePlaneRes *planes=NULL;
    drmModeModeInfo mode={0};uint32_t crtc=0,plane=0;int crtc_index=-1;
    fd=open("/dev/dri/card0",O_RDWR|O_CLOEXEC|O_NOFOLLOW);if (fd<0) goto done;
    failure="atomic-capability";
    if (drmSetClientCap(fd,DRM_CLIENT_CAP_UNIVERSAL_PLANES,1) || drmSetClientCap(fd,DRM_CLIENT_CAP_ATOMIC,1)) goto done;
    resources=drmModeGetResources(fd);if (!resources || resources->count_crtcs>32) goto done;
    failure="DSI-1080x2400-60Hz";
    for (int i=0;i<resources->count_connectors && !connector;++i) {
        drmModeConnector *c=drmModeGetConnector(fd,resources->connectors[i]);
        if (c && c->connector_type==DRM_MODE_CONNECTOR_DSI && c->connection==DRM_MODE_CONNECTED)
            for (int j=0;j<c->count_modes;++j) if (c->modes[j].hdisplay==1080 && c->modes[j].vdisplay==2400 && c->modes[j].vrefresh==60) { connector=c;mode=c->modes[j];break; }
        if (c && c!=connector) drmModeFreeConnector(c);
    }
    if (!connector) goto done;
    failure="detached-connector-required";
    if (!inactive(fd,connector->connector_id,DRM_MODE_OBJECT_CONNECTOR,"CRTC_ID")) goto done;
    failure="inactive-CRTC-required";
    for (int e=0;e<connector->count_encoders && !crtc;++e) {
        drmModeEncoder *encoder=drmModeGetEncoder(fd,connector->encoders[e]);if (!encoder) continue;
        for (int pass=0;pass<2 && !crtc;++pass) for (int i=0;i<resources->count_crtcs;++i) if ((!pass ? resources->crtcs[i]==encoder->crtc_id : 1) && (encoder->possible_crtcs&(1u<<i)) &&
            inactive(fd,resources->crtcs[i],DRM_MODE_OBJECT_CRTC,"ACTIVE") && inactive(fd,resources->crtcs[i],DRM_MODE_OBJECT_CRTC,"MODE_ID")) { crtc=resources->crtcs[i];crtc_index=i;break; }
        drmModeFreeEncoder(encoder);
    }
    if (!crtc) goto done;
    failure="plane-enumeration";planes=drmModeGetPlaneResources(fd);
    if (!planes || enumerate(fd,planes,crtc,crtc_index)) goto done;
    failure="dumb-buffer";
    if (ioctl(fd,DRM_IOCTL_MODE_CREATE_DUMB,&dumb) || dumb.pitch<1080*4 || dumb.size<(uint64_t)dumb.pitch*2400 || dumb.size>64*1024*1024) goto done;
    uint32_t handles[4]={dumb.handle},pitches[4]={dumb.pitch},offsets[4]={0};
    if (drmModeAddFB2(fd,1080,2400,DRM_FORMAT_XRGB8888,handles,pitches,offsets,&fb,0)) goto done;
    struct drm_mode_map_dumb mapping={.handle=dumb.handle};if (ioctl(fd,DRM_IOCTL_MODE_MAP_DUMB,&mapping)) goto done;
    map=mmap(NULL,dumb.size,PROT_READ|PROT_WRITE,MAP_SHARED,fd,mapping.offset);if (map==MAP_FAILED) goto done;
#ifdef APOLLO_G3
    failure="gpu-init";
    if(dumb.pitch!=4352 || !gpu_init()) goto done;
    maps[0]=map;
    failure="gpu-first-frame";
    if(!gpu_frame(0,map)) goto done;
#else
    fill(map,dumb.pitch);
#endif
#ifdef APOLLO_CYCLE
    failure="alternate-buffer";
    if (!make_alternate(fd)) goto done;
#endif
    if (drmModeCreatePropertyBlob(fd,&mode,sizeof mode,&blob)) goto done;
    kernel_log_open();
    failure="no-passing-plane";
    for (unsigned i=0;i<count;i++) {
        struct trial *t=&trials[i];
        if (prepare(fd,connector->connector_id,crtc,t->id,fb,blob)) continue;
        int valid=evaluate(fd,t);
        if (t->steps[RESTORE_BASELINE] || !baseline_idle(fd,connector->connector_id,crtc,t->id)) {
            plane=0;failure="baseline-recheck";break;
        }
#ifdef APOLLO_KMS_SHORT_DISPLAY
        if (valid && approved_primary(t) && first_primary==58 && !unreadable &&
            connector->connector_id==29 && crtc==184 && dumb.pitch==4352) {
            plane=t->id;
            passed=show_once(fd);
            failure=passed ? "none":results[ACTIVE_OFF_CHECK]>=0 ? "display-or-restore":"preflight-or-commit";
            break;
        }
#else
        if (valid && !plane) plane=t->id;
#endif
    }
#ifdef APOLLO_KMS_SHORT_DISPLAY
done:
#ifdef APOLLO_G3
#ifdef APOLLO_G4
    printf("{\"g4\":true,\"commits\":%u,\"keys\":%u,\"motions\":%u,\"clicks\":%u,\"gpu_init_error\":%d,\"g4_init_error\":%d,\"g4_init_errno\":%d,\"g4_connect_error\":%d,",commits,keys,motions,clicks,gpu_init_error,g4_init_error,g4_init_errno,g4_connect_error);
#else
    printf("{");
#endif
    printf("\"g3\":true,\"vendor\":%u,\"gpu650\":%s,\"rendered\":%u,\"presented\":%u,\"elapsed_ms\":%u,\"max_gap_ms\":%u,\"flip_error\":%d,\"vk_error\":%d,\"vk_line\":%d,",
        props.vendorID,rendered?"true":"false",rendered,presented,elapsed_ms,max_gap_ms,flip_error,vk_error,vk_line);
#elif defined(APOLLO_CYCLE)
    printf("{\"holds_5s\":%u,\"flips\":[%d,%d,%d,%d],",holds,flips[0],flips[1],flips[2],flips[3]);
#else
    printf("{");
#endif
    printf("\"stage\":\"kms-colour-bars\",\"profile\":\"short-display\",\"passed\":%s,\"test_only_passed\":%s,\"display_changed\":%s,\"restored\":%s,\"active_seen\":%s,\"rotation_omitted\":%d,\"failure\":\"%s\",\"crtc_id\":%u,\"plane_id\":%u,\"events\":[",
        passed?"true":"false",prechecked?"true":"false",changed?"true":"false",restored?"true":"false",
        active_seen?"true":"false",rotation_preserved,failure,crtc,plane);
    for (unsigned i=0;i<EVENTS;i++) printf("%s%d",i?",":"",results[i]);
    printf("],\"log\":[%u,\"%s\"]}\n",summary_id,summary);fflush(stdout);
    if (results[ACTIVE_OFF_CHECK]>=0 && !restored) _Exit(1);
#else
    if (plane) { passed=1;failure="none"; }
done:
    printf("{\"stage\":\"kms-colour-bars\",\"passed\":%s,\"test_only_passed\":%s,\"display_changed\":false,\"restored\":false,\"failure\":\"%s\",\"crtc_id\":%u,\"plane_id\":%u,\"pitch\":%u,\"scan\":[%u,%u,%u,%u],\"planes\":[",passed?"true":"false",passed?"true":"false",failure,crtc,plane,dumb.pitch,first_primary,eligible,excluded,unreadable);
    for (unsigned i=0;i<count;i++) {
        struct trial *t=&trials[i];
        printf("%s[%u,%d,%d",i?",":"",t->id,t->type,t->format);
        for (unsigned j=0;j<STEP_COUNT;j++) printf(",%d",t->steps[j]);
        printf(",%u,%u,%d,%d,%d]",t->records,t->matches,t->limited,t->log_errno,t->conflict);
    }
    printf("],\"log\":[%u,\"%s\"]}\n",summary_id,summary);fflush(stdout);
#endif
    if (klog.fd>=0) close(klog.fd);
#ifdef APOLLO_CYCLE
    if (alt_fb) drmModeRmFB(fd,alt_fb);
#endif
    if (map!=MAP_FAILED) munmap(map,dumb.size);
    if (fb) drmModeRmFB(fd,fb);
    if (blob) drmModeDestroyPropertyBlob(fd,blob);
    if (fd>=0 && dumb.handle) { struct drm_mode_destroy_dumb d={.handle=dumb.handle};(void)ioctl(fd,DRM_IOCTL_MODE_DESTROY_DUMB,&d); }
    if (planes) drmModeFreePlaneResources(planes);
    if (connector) drmModeFreeConnector(connector);
    if (resources) drmModeFreeResources(resources);
    if (fd>=0) close(fd);
    return passed?0:1;
}
