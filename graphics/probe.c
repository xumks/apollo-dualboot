/* SPDX-License-Identifier: MIT
 * Fixed-path graphics diagnostics. No modeset, GPU submission or disk access.
 * Run only as an isolated worker in the future RAM validation profile.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>
#ifndef __user
#define __user
#endif
#include <drm/drm.h>
#include <drm/drm_mode.h>
#include <linux/msm_kgsl.h>

_Static_assert(sizeof(void *)==8,"64-bit ABI required");
_Static_assert(sizeof(struct kgsl_devinfo)==40,"Unexpected KGSL device-info ABI");
_Static_assert(sizeof(struct kgsl_device_getproperty)==24,"Unexpected KGSL property ABI");

static int checked_device(const char *path,const char *sysdev) {
    unsigned maj,min;
    FILE *f=fopen(sysdev,"re");
    if (!f) return -1;
    int fields=fscanf(f,"%u:%u",&maj,&min);fclose(f);
    if (fields!=2 || !maj || maj>4095 || min>1048575) { errno=EINVAL;return -1; }
    int fd=open(path,O_RDWR|O_CLOEXEC|O_NOFOLLOW);
    if (fd<0) return -1;
    struct stat s;
    if (fstat(fd,&s) || !S_ISCHR(s.st_mode) || major(s.st_rdev)!=maj || minor(s.st_rdev)!=min) {
        close(fd);errno=ENODEV;return -1;
    }
    return fd;
}

static int drm_probe(void) {
    int fd=checked_device("/dev/dri/card0","/sys/class/drm/card0/dev");
    if (fd<0) { printf("{\"stage\":\"drm-query\",\"open_errno\":%d}\n",errno);return 1; }
    struct drm_version version={0};
    uint32_t connectors[16]={0},crtcs[16]={0},encoders[16]={0},fbs[16]={0};
    struct drm_mode_card_res resources={.connector_id_ptr=(uintptr_t)connectors,.count_connectors=16,
        .crtc_id_ptr=(uintptr_t)crtcs,.count_crtcs=16,.encoder_id_ptr=(uintptr_t)encoders,
        .count_encoders=16,.fb_id_ptr=(uintptr_t)fbs,.count_fbs=16};
    if (ioctl(fd,DRM_IOCTL_VERSION,&version) || ioctl(fd,DRM_IOCTL_MODE_GETRESOURCES,&resources)) {
        int error=errno;close(fd);printf("{\"stage\":\"drm-query\",\"ioctl_errno\":%d}\n",error);return 1;
    }
    printf("{\"stage\":\"drm-query\",\"modeset_performed\":false,\"gpu_submission\":false,"
           "\"driver_version\":[%d,%d,%d],\"crtc_count\":%u,\"connector_count\":%u,\"connectors\":[",
           version.version_major,version.version_minor,version.version_patchlevel,resources.count_crtcs,resources.count_connectors);
    unsigned count=resources.count_connectors<16 ? resources.count_connectors:16;
    int failed=0;
    for (unsigned i=0;i<count;++i) {
        /* A nonzero mode capacity avoids requesting a forced connector probe. */
        struct drm_mode_modeinfo modes[16]={0};
        struct drm_mode_get_connector connector={.connector_id=connectors[i],.count_modes=16,
            .modes_ptr=(uintptr_t)modes};
        if (i) putchar(',');
        if (ioctl(fd,DRM_IOCTL_MODE_GETCONNECTOR,&connector)) {
            printf("{\"id\":%u,\"errno\":%d}",connectors[i],errno);failed=1;continue;
        }
        printf("{\"id\":%u,\"type\":%u,\"connection\":%u,\"mode_count\":%u,\"modes\":[",
               connector.connector_id,connector.connector_type,connector.connection,connector.count_modes);
        unsigned n=connector.count_modes<16 ? connector.count_modes:16;
        for (unsigned j=0;j<n;++j) {
            if (j) putchar(',');
            printf("{\"width\":%u,\"height\":%u,\"vrefresh\":%u,\"clock_khz\":%u}",
                   modes[j].hdisplay,modes[j].vdisplay,modes[j].vrefresh,modes[j].clock);
        }
        printf("]}");
    }
    printf("]}\n");close(fd);return failed;
}

static int kgsl_probe(void) {
    int fd=checked_device("/dev/kgsl-3d0","/sys/class/kgsl/kgsl-3d0/dev");
    if (fd<0) { printf("{\"stage\":\"kgsl-query\",\"open_errno\":%d}\n",errno);return 1; }
    struct kgsl_devinfo info={0};
    struct kgsl_device_getproperty property={.type=KGSL_PROP_DEVICE_INFO,.value=&info,.sizebytes=sizeof info};
    if (ioctl(fd,IOCTL_KGSL_DEVICE_GETPROPERTY,&property)) {
        int error=errno;close(fd);printf("{\"stage\":\"kgsl-query\",\"ioctl_errno\":%d}\n",error);return 1;
    }
    unsigned gpu=((info.chip_id>>24)&255)*100+((info.chip_id>>16)&255)*10+((info.chip_id>>8)&255);
    printf("{\"stage\":\"kgsl-query\",\"gpu_id_from_chip\":%u,\"chip_id\":%u,"
           "\"gmem_bytes\":%zu,\"gpu_submission\":false,\"hardware_acceleration_proven\":false}\n",
           gpu,info.chip_id,info.gmem_sizebytes);
    close(fd);return gpu==650 ? 0:1;
}

int main(int argc,char **argv) {
    if (argc==2 && !strcmp(argv[1],"--selftest")) {
        printf("{\"selftest\":true,\"kgsl_info_bytes\":%zu,\"kgsl_property_bytes\":%zu,"
               "\"drm_connector_bytes\":%zu,\"device_access\":false}\n",
               sizeof(struct kgsl_devinfo),sizeof(struct kgsl_device_getproperty),sizeof(struct drm_mode_get_connector));
        return 0;
    }
#ifdef APOLLO_HOST_SELFTEST_ONLY
    (void)drm_probe;(void)kgsl_probe;
    return 64; /* Native host test build can never open a graphics device. */
#else
    alarm(8); /* Parent PID1 must still own the independent 180-second timer. */
    if (argc==2 && !strcmp(argv[1],"--drm-query")) return drm_probe();
    if (argc==2 && !strcmp(argv[1],"--kgsl-query")) return kgsl_probe();
    fputs("Fixed modes: --selftest, --drm-query, --kgsl-query\n",stderr);return 64;
#endif
}
