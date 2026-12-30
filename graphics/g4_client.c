/* SPDX-License-Identifier: MIT. Fixed local client, two wl_shm surfaces. */
#define _GNU_SOURCE
#include <wayland-client.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include <string.h>
#include <poll.h>
#include <stdint.h>
extern int g4_pump(void);
int g4_connect_error;
static struct wl_display *client;
static struct wl_compositor *compositor;
static struct wl_shm *shm;
static struct wl_seat *seat;
static struct wl_surface *surfaces[2];
static struct wl_buffer *buffers[2];
unsigned keys,motions,clicks,cx=320,cy=400,marker_x=320,marker_y=300;
static void keymap(void *d,struct wl_keyboard *k,uint32_t fmt,int fd,uint32_t size){
    (void)d;(void)k;(void)fmt;(void)size;close(fd);
}
static void enter(void *d,struct wl_keyboard *k,uint32_t s,struct wl_surface *w,struct wl_array *a){
    (void)d;(void)k;(void)s;(void)w;(void)a;
}
static void key(void *d,struct wl_keyboard *k,uint32_t s,uint32_t t,uint32_t code,uint32_t state){
    (void)d;(void)k;(void)s;(void)t;
    if(!state) return;
    switch(code){
    case 103:marker_y=(marker_y+760)%800;break;
    case 108:marker_y=(marker_y+40)%800;break;
    case 105:marker_x=(marker_x+600)%640;break;
    case 106:marker_x=(marker_x+40)%640;break;
    default:return;
    }
    keys++;
}
static void ptr_enter(void *d,struct wl_pointer *p,uint32_t s,struct wl_surface *w,wl_fixed_t x,wl_fixed_t y){
    (void)d;(void)p;(void)s;(void)w;(void)x;(void)y;
}
static void motion(void *d,struct wl_pointer *p,uint32_t t,wl_fixed_t x,wl_fixed_t y){
    (void)d;(void)p;(void)t;
    cx=wl_fixed_to_int(x);cy=wl_fixed_to_int(y);motions++;
}
static void button(void *d,struct wl_pointer *p,uint32_t s,uint32_t t,uint32_t b,uint32_t state){
    (void)d;(void)p;(void)s;(void)t;
    if(b==272 && state) clicks++;
}
static void caps(void *d,struct wl_seat *s,uint32_t cap){
    (void)d;(void)s;(void)cap;
}
static void global(void *d,struct wl_registry *r,uint32_t id,const char *name,uint32_t version){
    (void)d;(void)version;
    if(!strcmp(name,"wl_compositor")) compositor=wl_registry_bind(r,id,&wl_compositor_interface,1);
    if(!strcmp(name,"wl_shm")) shm=wl_registry_bind(r,id,&wl_shm_interface,1);
    if(!strcmp(name,"wl_seat")){
        static const struct wl_seat_listener l={.capabilities=caps};
        seat=wl_registry_bind(r,id,&wl_seat_interface,1);
        wl_seat_add_listener(seat,&l,NULL);
    }
}
int g4_flush(void){
    if(wl_display_flush(client)<0 || !g4_pump()) return 0;
    struct pollfd p={wl_display_get_fd(client),POLLIN,0};
    for(int i=0;i<4 && poll(&p,1,0)>0;i++)
        if(wl_display_dispatch(client)<0) return 0;
    return !wl_display_get_error(client);
}
static void paint(uint32_t *p,int n){
    for(int y=0;y<800;y++) for(int x=0;x<640;x++){
        uint32_t c=n?0x682acf:0x065f72;
        if(y<96) c=n?0xa883ff:0x31e5cd;
        if(y>=120 && y<752 && x>=40 && x<600 && y%100<36 && x<580-(y/100%3)*80)
            c=n?0x8250df:0x0c8191;
        int dx=x%48-24,dy=y-48;
        if(x<144 && dx*dx+dy*dy<110)c=0xffffff;
        p[y*640+x]=c;
    }
}
int g4_connect(int fd){
    static const struct wl_registry_listener reg={.global=global};
    static const struct wl_keyboard_listener kl={.keymap=keymap,.enter=enter,.key=key};
    static const struct wl_pointer_listener pl={.enter=ptr_enter,.motion=motion,.button=button};
    g4_connect_error=0;
    client=wl_display_connect_to_fd(fd);
    if(!client){g4_connect_error=1;return 0;}
    wl_registry_add_listener(wl_display_get_registry(client),&reg,NULL);
    if(!g4_flush()){g4_connect_error=2;return 0;}
    if(!compositor || !shm || !seat){g4_connect_error=3;return 0;}
    if(!g4_flush()){g4_connect_error=4;return 0;}
    const int bytes=640*800*4;
    int mem=60;
    struct stat st;
    if(fstat(mem,&st) || !S_ISREG(st.st_mode) || st.st_size!=2*bytes){g4_connect_error=5;return 0;}
    void *data=mmap(NULL,2*bytes,PROT_READ|PROT_WRITE,MAP_SHARED,mem,0);
    if(data==MAP_FAILED){g4_connect_error=6;return 0;}
    struct wl_shm_pool *pool=wl_shm_create_pool(shm,mem,2*bytes);
    for(int i=0;i<2;i++){
        paint((uint32_t*)data+i*640*800,i);
        buffers[i]=wl_shm_pool_create_buffer(pool,i*bytes,640,800,2560,WL_SHM_FORMAT_XRGB8888);
        surfaces[i]=wl_compositor_create_surface(compositor);
        wl_surface_attach(surfaces[i],buffers[i],0,0);
        wl_surface_commit(surfaces[i]);
    }
    close(mem);
    wl_keyboard_add_listener(wl_seat_get_keyboard(seat),&kl,NULL);
    wl_pointer_add_listener(wl_seat_get_pointer(seat),&pl,NULL);
    if(!g4_flush()){g4_connect_error=7;return 0;}
    return 1;
}
