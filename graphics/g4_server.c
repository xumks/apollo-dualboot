/* SPDX-License-Identifier: MIT. No public Wayland socket. */
#define _GNU_SOURCE
#include <wayland-server.h>
#include <sys/socket.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <string.h>
#include <net/if.h>
#include <arpa/inet.h>
#include <time.h>
#include <stdint.h>
extern int g4_connect(int),g4_flush(void);
extern int g4_connect_error;
extern unsigned keys,clicks,motions;
int g4_init_error,g4_init_errno;
static struct wl_display *server;
static struct wl_resource *windows[2],*pending[2],*kbd,*ptr;
static unsigned created;
unsigned commits;
static uint32_t *texture;
static int input=-1;
int g4_pump(void){
    if(wl_event_loop_dispatch(wl_display_get_event_loop(server),0)<0) return 0;
    wl_display_flush_clients(server);
    return 1;
}
static void attach(struct wl_client *c,struct wl_resource *s,struct wl_resource *b,int32_t x,int32_t y){
    (void)c;if(!x && !y) pending[s==windows[1]]=b;
}
static void commit(struct wl_client *c,struct wl_resource *s){
    (void)c;
    int i=s==windows[1];
    if(!pending[i] || commits!=(unsigned)i) return;
    struct wl_shm_buffer *b=wl_shm_buffer_get(pending[i]);
    if(!b || wl_shm_buffer_get_width(b)!=640 || wl_shm_buffer_get_height(b)!=800 ||
       wl_shm_buffer_get_stride(b)!=2560 || wl_shm_buffer_get_format(b)!=WL_SHM_FORMAT_XRGB8888) return;
    wl_shm_buffer_begin_access(b);
    memcpy(texture+i*640*800,wl_shm_buffer_get_data(b),640*800*4);
    wl_shm_buffer_end_access(b);
    wl_buffer_send_release(pending[i]);pending[i]=NULL;commits++;
}
static void surface(struct wl_client *c,struct wl_resource *parent,uint32_t id){
    (void)parent;
    static const struct wl_surface_interface ops={.attach=attach,.commit=commit};
    if(created>=2) return;
    struct wl_resource *r=wl_resource_create(c,&wl_surface_interface,1,id);
    if(!r)return;
    windows[created++]=r;
    wl_resource_set_implementation(r,&ops,NULL,NULL);
}
static void keyboard(struct wl_client *c,struct wl_resource *seat,uint32_t id){
    (void)seat;kbd=wl_resource_create(c,&wl_keyboard_interface,1,id);
}
static void pointer(struct wl_client *c,struct wl_resource *seat,uint32_t id){
    (void)seat;ptr=wl_resource_create(c,&wl_pointer_interface,1,id);
}
static void bind_global(struct wl_client *c,void *data,uint32_t version,uint32_t id){
    (void)version;
    static const struct wl_compositor_interface comp={.create_surface=surface};
    static const struct wl_seat_interface seat={.get_keyboard=keyboard,.get_pointer=pointer};
    int is_seat=data!=NULL;
    struct wl_resource *r=wl_resource_create(c,is_seat?&wl_seat_interface:&wl_compositor_interface,1,id);
    if(!r)return;
    wl_resource_set_implementation(r,is_seat?(const void*)&seat:(const void*)&comp,NULL,NULL);
    if(is_seat)wl_seat_send_capabilities(r,WL_SEAT_CAPABILITY_KEYBOARD|WL_SEAT_CAPABILITY_POINTER);
}
static int event(const unsigned char b[8],unsigned t){
    if(b[0]!='G'||b[1]!='4'||b[2]>5||b[3]!=0) return 0;
    unsigned x=b[4]*256u+b[5],y=b[6]*256u+b[7];
    if(x>=640||y>=800)return 0;
    if(b[2]>=1 && b[2]<=4){
        static const unsigned code[]={0,103,108,105,106};
        for(int down=1;down>=0;--down)
            wl_keyboard_send_key(kbd,wl_display_next_serial(server),t,code[b[2]],down);
    }else{
        wl_pointer_send_motion(ptr,t,wl_fixed_from_int(x),wl_fixed_from_int(y));
        if(b[2]==5)for(int down=1;down>=0;--down)
            wl_pointer_send_button(ptr,wl_display_next_serial(server),t,272,down);
    }
    return 1;
}
/* g4_init_error: 0 success; 1..20 distinct server/client/input branches.
 * g4_init_errno preserves errno for the failing syscall when applicable. */
int g4_init(uint32_t *dest,int simulate){
    int pair[2];texture=dest;
    g4_init_error=0;g4_init_errno=0;g4_connect_error=0;
    server=wl_display_create();
    if(!server){g4_init_error=1;return 0;}
    if(wl_display_init_shm(server)<0){g4_init_error=2;return 0;}
    if(!wl_global_create(server,&wl_compositor_interface,1,NULL,bind_global)){g4_init_error=3;return 0;}
    if(!wl_global_create(server,&wl_seat_interface,1,server,bind_global)){g4_init_error=4;return 0;}
    if(socketpair(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0,pair)){g4_init_errno=errno;g4_init_error=5;return 0;}
    if(!wl_client_create(server,pair[0])){g4_init_error=6;return 0;}
    if(!g4_connect(pair[1])){g4_init_error=7;return 0;}
    if(commits!=2){g4_init_error=8;return 0;}
    if(!kbd){g4_init_error=9;return 0;}
    if(!ptr){g4_init_error=10;return 0;}
    struct wl_array a;wl_array_init(&a);
    int fd=open("/dev/null",O_RDONLY|O_CLOEXEC);
    if(fd<0){g4_init_errno=errno;g4_init_error=11;return 0;}
    wl_keyboard_send_keymap(kbd,WL_KEYBOARD_KEYMAP_FORMAT_NO_KEYMAP,fd,0);close(fd);
    wl_keyboard_send_enter(kbd,wl_display_next_serial(server),windows[1],&a);
    wl_pointer_send_enter(ptr,wl_display_next_serial(server),windows[1],0,0);
    if(!g4_flush()){g4_init_error=12;return 0;}
    if(simulate){
        unsigned char b[8]={'G','4',0,0,0,30,0,55};
        for(int i=0;i<6;i++){b[2]=i;if(!event(b,0)){g4_init_error=13;return 0;}}
        b[2]=6;if(event(b,0)){g4_init_error=14;return 0;}
        if(!g4_flush() || keys!=4 || motions!=2 || clicks!=1){g4_init_error=15;return 0;}
        return 1;
    }
    struct sockaddr_in6 addr={.sin6_family=AF_INET6,.sin6_port=htons(8081)};
    errno=0;
    addr.sin6_scope_id=if_nametoindex("apncm0");
    if(!addr.sin6_scope_id){g4_init_errno=errno;g4_init_error=16;return 0;}
    errno=0;
    if(inet_pton(AF_INET6,"fe80::a11:0:0:2",&addr.sin6_addr)!=1){g4_init_errno=errno;g4_init_error=17;return 0;}
    input=socket(AF_INET6,SOCK_DGRAM|SOCK_NONBLOCK|SOCK_CLOEXEC,0);
    if(input<0){g4_init_errno=errno;g4_init_error=18;return 0;}
    if(setsockopt(input,SOL_SOCKET,SO_BINDTODEVICE,"apncm0",7)){g4_init_errno=errno;g4_init_error=19;return 0;}
    /* The NCM link-local address can still be tentative (DAD) when the worker
     * starts. Wait up to 2 s in 50 ms steps only while bind reports
     * EADDRNOTAVAIL; any other error or timeout keeps the 20/errno diagnostics. */
    int saved_errno=0;
    for(unsigned attempt=0;;attempt++){
        if(!bind(input,(struct sockaddr*)&addr,sizeof addr))return 1;
        saved_errno=errno;
        if(saved_errno!=EADDRNOTAVAIL || attempt>=40)break;
        const struct timespec pause={.tv_sec=0,.tv_nsec=50000000L};
        (void)nanosleep(&pause,NULL);
    }
    g4_init_errno=saved_errno;g4_init_error=20;
    return 0;
}
int g4_events(unsigned frame){
    if(input<0)return 1;
    for(int n=0;n<16;n++){
        unsigned char b[9];
        ssize_t len=recv(input,b,sizeof b,0);
        if(len<0)break;
        if(len==8)event(b,frame*50);
    }
    return g4_flush();
}
