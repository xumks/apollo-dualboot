// SPDX-License-Identifier: MIT
/* Apollo boot menu: draws a four-entry selector on the DSI panel with DRM/KMS,
 * reads the physical volume/power keys and the touchscreen, and acts on the
 * choice.  Omarchy simply exits so that graphical.target continues into the
 * Hyprland session.  LineageOS is booted by writing the untouched Android boot
 * image back to the boot partition, because this 4.19 vendor kernel cannot
 * kexec a device-tree system.  Fastboot and recovery are selected through the
 * Android misc partition, which is what `reboot bootloader`/`reboot recovery`
 * use as well.  Nothing outside boot and misc is touched. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include <xf86drm.h>
#include <xf86drmMode.h>

#include "../initramfs/chooser.h"

#define PAYLOAD_DIR "/boot/android"
#define BOOT_PARTITION "/dev/disk/by-partlabel/boot"
#define MISC_PARTITION "/dev/disk/by-partlabel/misc"
#define MAX_INPUTS 16
#ifdef APOLLO_EARLY
#define MENU_LOG "/dev/kmsg"
#elif defined(APOLLO_MENU_TEST)
#define MENU_LOG "/run/apollo-menu-test.log"
#else
#define MENU_LOG "/boot/apollo-menu.log"
#endif

static int log_fd = -1;

static void log_line(const char *text) {
    if (log_fd < 0) log_fd = open(MENU_LOG, O_WRONLY | O_CREAT | O_APPEND, 0644);
    if (log_fd < 0) return;
    dprintf(log_fd, "%s\n", text);
    fsync(log_fd);
}

static void log_fmt(const char *format, ...) {
    char message[256];
    va_list args;
    va_start(args, format);
    vsnprintf(message, sizeof(message), format, args);
    va_end(args);
    log_line(message);
}

static uint64_t now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)ts.tv_nsec / 1000000u;
}

static int read_file(const char *path, char *buffer, size_t size) {
    int fd = open(path, O_RDONLY);
    if (fd < 0) return -1;
    ssize_t got = read(fd, buffer, size - 1);
    close(fd);
    if (got <= 0) return -1;
    buffer[got] = 0;
    return 0;
}

/* One DRM connector, one CRTC and one 1080x2400 XRGB8888 dumb buffer. */
struct display {
    int fd, crtc, connector, fb;
    uint32_t *pixels;
    size_t pitch, bytes;
};

static int display_open(struct display *d, char *why, size_t why_size) {
    drmModeRes *res = NULL;
    drmModeConnector *conn = NULL;
    drmModeEncoder *enc = NULL;
    drmModeModeInfo mode;
    struct drm_mode_create_dumb create = {0};
    struct drm_mode_map_dumb map = {0};
    int found = 0;

    memset(d, 0, sizeof(*d));
    d->fd = open("/dev/dri/card0", O_RDWR | O_CLOEXEC);
    if (d->fd < 0) { snprintf(why, why_size, "open card0: %s", strerror(errno)); return -1; }
    res = drmModeGetResources(d->fd);
    if (!res) { snprintf(why, why_size, "no resources: %s", strerror(errno)); return -1; }

    for (int i = 0; i < res->count_connectors && !found; i++) {
        conn = drmModeGetConnector(d->fd, res->connectors[i]);
        if (!conn) continue;
        if (conn->connection != DRM_MODE_CONNECTED || conn->count_modes == 0 ||
            conn->connector_type != DRM_MODE_CONNECTOR_DSI) {
            drmModeFreeConnector(conn);
            conn = NULL;
            continue;
        }
        for (int m = 0; m < conn->count_modes; m++) {
            if (conn->modes[m].hdisplay == 1080 && conn->modes[m].vdisplay == 2400) {
                mode = conn->modes[m];
                found = 1;
                break;
            }
        }
        if (!found) {
            for (int m = 0; m < conn->count_modes; m++) {
                if (conn->modes[m].type & DRM_MODE_TYPE_PREFERRED) {
                    mode = conn->modes[m];
                    found = 1;
                    break;
                }
            }
        }
        if (!found) { drmModeFreeConnector(conn); conn = NULL; }
    }
    if (!found) { snprintf(why, why_size, "no connected DSI mode"); return -1; }

    d->connector = conn->connector_id;
    if (conn->encoder_id) enc = drmModeGetEncoder(d->fd, conn->encoder_id);
    if (enc) { d->crtc = enc->crtc_id; drmModeFreeEncoder(enc); }
    if (!d->crtc && res->count_crtcs>0) d->crtc = res->crtcs[0];
    if (!d->crtc || mode.hdisplay!=1080 || mode.vdisplay!=2400) {
        snprintf(why,why_size,"incompatible CRTC or display dimensions");return -1;
    }
    drmModeFreeConnector(conn);
    drmModeFreeResources(res);

    create.width = mode.hdisplay;
    create.height = mode.vdisplay;
    create.bpp = 32;
    if (drmIoctl(d->fd, DRM_IOCTL_MODE_CREATE_DUMB, &create) < 0) {
        snprintf(why, why_size, "create dumb: %s", strerror(errno));
        return -1;
    }
    if (drmModeAddFB(d->fd, mode.hdisplay, mode.vdisplay, 24, 32, create.pitch,
                     create.handle, (uint32_t *)&d->fb) != 0) {
        snprintf(why, why_size, "add fb: %s", strerror(errno));
        return -1;
    }
    map.handle = create.handle;
    if (drmIoctl(d->fd, DRM_IOCTL_MODE_MAP_DUMB, &map) < 0) {
        snprintf(why, why_size, "map dumb: %s", strerror(errno));
        return -1;
    }
    d->pitch = create.pitch;
    d->bytes = create.size;
    d->pixels = mmap(NULL, d->bytes, PROT_READ | PROT_WRITE, MAP_SHARED, d->fd, map.offset);
    if (d->pixels == MAP_FAILED) {
        snprintf(why, why_size, "mmap: %s", strerror(errno));
        d->pixels = NULL;
        return -1;
    }
    if (drmModeSetCrtc(d->fd, d->crtc, d->fb, 0, 0, (uint32_t *)&d->connector, 1, &mode) != 0) {
        snprintf(why, why_size, "setcrtc: %s", strerror(errno));
        return -1;
    }
    return 0;
}

static void display_close(struct display *d) {
    if (d->pixels && d->pixels != MAP_FAILED) munmap(d->pixels, d->bytes);
    if (d->fd >= 0) {
        drmModeSetCrtc(d->fd, d->crtc, 0, 0, 0, NULL, 0, NULL);
        close(d->fd);
    }
}

static int bit_set(const unsigned long *mask, int bit) {
    return !!(mask[bit / (8 * sizeof(long))] & (1ul << (bit % (8 * sizeof(long)))));
}

struct inputs {
    int fds[MAX_INPUTS];
    int touch[MAX_INPUTS];
    int count;
    int keys;
    int touches;
};

static int open_inputs(struct inputs *in) {
    char path[64];
    in->count = 0;
    in->keys = 0;
    in->touches = 0;
    for (int i = 0; i < 32 && in->count < MAX_INPUTS; i++) {
        snprintf(path, sizeof(path), "/dev/input/event%d", i);
        int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
        if (fd < 0) continue;
        unsigned long keys[8] = {0};
        unsigned long abs[8] = {0};
        int is_touch = 0;
        ioctl(fd, EVIOCGBIT(EV_KEY, sizeof(keys)), keys);
        ioctl(fd, EVIOCGBIT(EV_ABS, sizeof(abs)), abs);
        is_touch = bit_set(abs, ABS_MT_POSITION_X) && bit_set(abs, ABS_MT_POSITION_Y) && bit_set(abs, ABS_MT_TRACKING_ID);
        if (!bit_set(keys, KEY_VOLUMEDOWN) && !bit_set(keys, KEY_VOLUMEUP) && !bit_set(keys, KEY_POWER) && !is_touch) {
            close(fd);
            continue;
        }
        char name[96]={0};
        if(ioctl(fd,EVIOCGNAME(sizeof name),name)<0 || !strcmp(name,"uinput-goodix")){
            close(fd);continue;
        }
        if (ioctl(fd, EVIOCGRAB, 1)<0) { close(fd); continue; }
        log_line(name);
        in->touch[in->count] = is_touch;
        if (is_touch) in->touches++; else in->keys++;
        in->fds[in->count++] = fd;
    }
    return in->count;
}

static void inputs_close(struct inputs *in) {
    for (long i = 0; i < in->count; i++) {
        ioctl(in->fds[i], EVIOCGRAB, 0);
        close(in->fds[i]);
    }
    in->count = 0;
}

#include "touch.h"
#include "render.h"

#ifdef APOLLO_EARLY
static int run_choice(enum choice action) { _exit(40+action); }
#elif defined(APOLLO_MENU_TEST)
static int run_choice(enum choice action) {
    log_fmt("test: confirmed %ld",action);
    return 0;
}
#else
static int flash_boot_image(char *why, size_t why_size) {
    char buffer[1 << 20];
    char verify[1 << 20];
    int in = open(PAYLOAD_DIR "/boot.img", O_RDONLY);
    if (in < 0) { snprintf(why, why_size, "open payload: %s", strerror(errno)); return -1; }
    int out = open(BOOT_PARTITION, O_RDWR | O_SYNC);
    if (out < 0) {
        close(in);
        snprintf(why, why_size, "open boot: %s", strerror(errno));
        return -1;
    }
    ssize_t got;
    while ((got = read(in, buffer, sizeof(buffer))) > 0) {
        ssize_t wrote = 0;
        while (wrote < got) {
            ssize_t n = write(out, buffer + wrote, got - wrote);
            if (n <= 0) {
                snprintf(why, why_size, "write boot: %s", strerror(errno));
                close(in); close(out);
                return -1;
            }
            wrote += n;
        }
    }
    fsync(out);
    /* Read the partition back and compare, so a truncated write is detected
     * before the phone is rebooted into it. */
    lseek(in, 0, SEEK_SET);
    lseek(out, 0, SEEK_SET);
    while ((got = read(in, buffer, sizeof(buffer))) > 0) {
        ssize_t done = 0;
        while (done < got) {
            ssize_t n = read(out, verify + done, got - done);
            if (n <= 0) {
                snprintf(why, why_size, "read back: %s", strerror(errno));
                close(in); close(out);
                return -1;
            }
            done += n;
        }
        if (memcmp(buffer, verify, got)) {
            snprintf(why, why_size, "boot partition mismatch");
            close(in); close(out);
            return -1;
        }
    }
    close(in);
    close(out);
    return 0;
}

/* Android keeps its boot instructions in the first block of the misc
 * partition; this is what `reboot bootloader` and `reboot recovery` write. */
static int write_misc(const char *command) {
    unsigned char sector[2048];
    int fd = open(MISC_PARTITION, O_RDWR | O_SYNC);
    if (fd < 0) return -1;
    if (pread(fd, sector, sizeof(sector), 0) != (ssize_t)sizeof(sector))
        memset(sector, 0, sizeof(sector));
    memset(sector, 0, 32);
    strncpy((char *)sector, command, 31);
    int ok = pwrite(fd, sector, sizeof(sector), 0) == (ssize_t)sizeof(sector);
    fsync(fd);
    close(fd);
    return ok ? 0 : -1;
}

static void reboot_now(void) {
    sync();
    reboot(RB_AUTOBOOT);
    for (;;) pause();
}

static int run_choice(enum choice action) {
    char why[128] = {0};

    switch (action) {
    case LINEAGE:
        if (flash_boot_image(why, sizeof(why)) < 0) {
            log_line("lineage: boot image write failed");
            log_line(why);
            return -1;
        }
        log_line("lineage: boot image written and verified, rebooting");
        reboot_now();
        return 0;
    case FASTBOOT:
        if (write_misc("boot-fastboot") < 0) {
            log_line("fastboot: misc write failed");
            return -1;
        }
        log_line("fastboot: rebooting into the bootloader");
        reboot_now();
        return 0;
    case RECOVERY:
        if (write_misc("boot-recovery") < 0) {
            log_line("recovery: misc write failed");
            return -1;
        }
        log_line("recovery: rebooting into recovery");
        reboot_now();
        return 0;
    case OMARCHY:
    default:
        log_line("omarchy: continuing to the desktop");
        return 0;
    }
}

#endif

struct queued { struct input_event ev; int source; };
static int before(const struct input_event *a,const struct input_event *b){
    return a->time.tv_sec<b->time.tv_sec ||
        (a->time.tv_sec==b->time.tv_sec && a->time.tv_usec<b->time.tv_usec);
}

int main(int argc, char **argv) {
    struct display d;
    struct chooser state;
    struct inputs inputs;
    struct touch_state touch[MAX_INPUTS];
    char why[256] = {0};
    unsigned long timeout_ms = CHOOSER_TIMEOUT_MS;
    int forced = 0; /* enum choice when set from argv or the kernel command line */

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--choose-lineage")) forced = LINEAGE;
        else if (!strcmp(argv[i], "--choose-omarchy")) forced = OMARCHY;
        else if (!strcmp(argv[i], "--choose-fastboot")) forced = FASTBOOT;
        else if (!strcmp(argv[i], "--choose-recovery")) forced = RECOVERY;
    }
    /* APOLLO_MENU_TIMEOUT is in milliseconds; 0 waits for a key or a tap and is
     * only used while validating the menu, never in the flashed image. */
    {
        const char *env = getenv("APOLLO_MENU_TIMEOUT");
        if (env && *env) {
            char *end;
            unsigned long n=strtoul(env,&end,10);
            if (!*end && (n==0 || (n>=1000 && n<=45000))) timeout_ms=n;
        }
    }
    /* apollo.menu=... overrides the choice so every path can be exercised
     * without touching the physical keys. */
    {
        char cmdline[2048] = {0};
        if (!getenv("APOLLO_MENU_IGNORE_CMDLINE") &&
            read_file("/proc/cmdline", cmdline, sizeof(cmdline)) == 0) {
            if (strstr(cmdline, "apollo.menu=lineage")) forced = LINEAGE;
            else if (strstr(cmdline, "apollo.menu=omarchy")) forced = OMARCHY;
            else if (strstr(cmdline, "apollo.menu=fastboot")) forced = FASTBOOT;
            else if (strstr(cmdline, "apollo.menu=recovery")) forced = RECOVERY;
            else if (strstr(cmdline, "apollo.menu=hold")) timeout_ms = 0;
            else if (strstr(cmdline, "apollo.menu=none")) {
                log_line("menu: disabled by kernel command line");
                return 0;
            }
        }
    }

    log_line("menu: start");
    if (display_open(&d, why, sizeof(why)) < 0) {
        char message[320];
        snprintf(message, sizeof(message), "menu: display failed: %s", why);
        log_line(message);
        /* A forced choice needs no panel: it is used from scripts and while the
         * desktop already owns the CRTC. */
        if (forced) {
            log_fmt("menu: headless forced %ld", (long)forced);
            return run_choice((enum choice)forced) == 0 ? 0 : 1;
        }
        return 1; /* never block the boot because the panel was busy */
    }

    memset(&state, 0, sizeof(state));
    state.start = now_ms();
    state.timeout_ms=timeout_ms;
    state.hold=timeout_ms==0;
#ifdef APOLLO_MENU_TEST
    state.hold=1;
#endif
    state.last = state.start;
    state.ready = 1;
    state.selected = CHOOSER_DEFAULT;
    state.armed = 1;
    if (!draw_menu(&state,d.pixels,d.pitch,d.bytes)) { display_close(&d);return 1; }

    /* APOLLO_MENU_CAPTURE dumps the drawn frame for offline inspection. */
    {
        const char *capture = getenv("APOLLO_MENU_CAPTURE");
        if (capture && *capture) {
            int out = open(capture, O_WRONLY | O_CREAT | O_TRUNC, 0644);
            if (out >= 0) {
                ssize_t written = write(out, d.pixels, d.bytes);
                close(out);
                char message[160];
                snprintf(message, sizeof(message), "menu: captured %zd bytes to %s", written, capture);
                log_line(message);
            }
            display_close(&d);
            return 0;
        }
    }

    /* udev is still probing input devices when this unit starts, so a single
       pass can miss the power key or the touchscreen; wait until both kinds are
       there instead of running with a partial set. */
    for (int attempt = 0; attempt < 40; attempt++) {
        open_inputs(&inputs);
        if ((inputs.keys >= 2 && inputs.touches >= 1) || attempt == 39) break;
        inputs_close(&inputs);
        usleep(100000);
    }
    if (inputs.count == 0) log_line("menu: no input devices");
    else log_fmt("menu: inputs=%ld keys=%d touch=%d", inputs.count, inputs.keys, inputs.touches);
    for (int i = 0; i < inputs.count; i++) {
        memset(&touch[i], 0, sizeof(touch[i]));
        if (inputs.touch[i]) {
            struct input_absinfo x,y;
            if (ioctl(inputs.fds[i],EVIOCGABS(ABS_MT_POSITION_X),&x) ||
                ioctl(inputs.fds[i],EVIOCGABS(ABS_MT_POSITION_Y),&y)) inputs.touch[i]=0;
            else touch_setup(&touch[i],x,y);
        }
    }

    while (1) {
        struct pollfd pfd[MAX_INPUTS];
        for (int i = 0; i < inputs.count; i++) {
            pfd[i].fd = inputs.fds[i];
            pfd[i].events = POLLIN;
            pfd[i].revents = 0;
        }
        int ready = poll(pfd, inputs.count, 100);
        uint64_t ms = now_ms();
        unsigned previous=state.selected;

        if (forced) {
            if (forced == OMARCHY) log_line("menu: forced omarchy");
            display_close(&d);
            return run_choice((enum choice)forced) == 0 ? 0 : 1;
        }
        if (ready<0 && errno!=EINTR) { log_line("menu: input failed"); break; }
        choose(&state,ms,0,0);
        if(ready>0 && !state.result){
            struct queued q[256];
            unsigned count=0;
            for(int i=0;i<inputs.count;i++){
                struct input_event ev;
                if(pfd[i].revents&(POLLERR|POLLHUP|POLLNVAL)){
                    close(inputs.fds[i]);inputs.fds[i]=-1;continue;
                }
                // Drain all descriptors, including any that became ready since poll.
                if(inputs.fds[i]<0)continue;
                while(count<256 && read(inputs.fds[i],&ev,sizeof ev)==sizeof ev){
                    unsigned j=count++;
                    while(j && before(&ev,&q[j-1].ev)){ q[j]=q[j-1];j--; }
                    q[j]=(struct queued){ev,i};
                }
            }
            for(unsigned n=0;n<count && !state.result;n++){
                int i=q[n].source;
                struct input_event ev=q[n].ev;
                if(!inputs.touch[i] && ev.type==EV_KEY && ev.value==1 &&
                   (ev.code==VOL_UP || ev.code==VOL_DOWN || ev.code==POWER_KEY)){
                    choose(&state,ms,ev.code,ev.value);
                    log_fmt("menu: key %ld",ev.code);
                }else if(inputs.touch[i]){
                    touch_event(&touch[i],&ev,ms-state.start>=1500,(int64_t)ms);
                }
            }
            for(int i=0;i<inputs.count && !state.result;i++){
                if(!inputs.touch[i] || inputs.fds[i]<0)continue;
                int row=touch_take(&touch[i],(int64_t)ms);
                if(row<0)continue;
                log_fmt("menu: tap on %ld (fd %d)",row,i);
                if(state.selected==(unsigned)row && state.armed==2)
                    choose(&state,ms,POWER_KEY,1);
                else {
                    state.selected=(unsigned)row;
                    state.armed=2;
                    state.deadline_base=ms;
                }
            }
        }
#ifdef APOLLO_MENU_TEST
        if(ms-state.start>=35000)break;
        if(state.result){
            run_choice(state.result);
            state.result=WAITING;
            state.armed=1;
            state.deadline_base=ms;
        }
#endif
        if(previous!=state.selected) log_fmt("menu: highlight %ld",state.selected);
        if(previous!=state.selected || state.deadline_base==ms)
            draw_menu(&state,d.pixels,d.pitch,d.bytes);
        else if(!state.hold && !state.result)
            draw_clock(&state,ms,(struct canvas){d.pixels,d.pitch/4});
        if (state.result) {
            display_close(&d);
            return run_choice(state.result) == 0 ? 0 : 1;
        }
    }
    display_close(&d);
#ifdef APOLLO_MENU_TEST
    return 0;
#else
    return 1;
#endif
}
