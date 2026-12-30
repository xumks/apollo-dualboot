#include "../initramfs/chooser.h"
#include "../menu/touch.h"
#include <assert.h>
static int event(struct touch_state *t,int type,int code,int value){
    struct input_event e={.type=type,.code=code,.value=value};
    return touch_event(t,&e,1);
}
static int tap(struct touch_state *t,int x,int y,int end){
    event(t,EV_ABS,ABS_MT_TRACKING_ID,22);
    event(t,EV_ABS,ABS_MT_POSITION_X,x);
    event(t,EV_ABS,ABS_MT_POSITION_Y,y);
    event(t,EV_SYN,SYN_REPORT,0);
    event(t,EV_ABS,ABS_MT_POSITION_Y,end);
    event(t,EV_SYN,SYN_REPORT,0);
    return event(t,EV_ABS,ABS_MT_TRACKING_ID,-1);
}
#include <stdlib.h>
#include <string.h>
int main(void){
    struct chooser s={.ready=1,.selected=CHOOSER_DEFAULT};
    assert(!choose(&s,30,POWER_KEY,1));
    assert(!choose(&s,800,POWER_KEY,1));
    assert(!choose(&s,1000,VOL_DOWN,1));
    assert(s.selected==2);
    assert(!choose(&s,1200,POWER_KEY,2));
    size_t n=4352*2400;
    uint32_t *p=malloc(n);assert(p);memset(p,0x55,n);
    assert(!draw_menu(&s,p,4352,n-1));
    assert(draw_menu(&s,p,4352,n));
    for(int i=0;i<2400;i++) assert(p[i*1088+1080]==0x55555555);
    assert(p[1000*1088+99]==0x1b3249);
    assert(p[1380*1088+99]==0x65e5ca);
    assert(chooser_row(400)==0 && chooser_row(790)==1 && chooser_row(1190)==2 &&
           chooser_row(1590)==3 && chooser_row(2100)==CHOOSER_ITEMS);
    free(p);
    assert(choose(&s,1400,POWER_KEY,1)==FASTBOOT);
    s=(struct chooser){.ready=1,.selected=CHOOSER_DEFAULT};
    choose(&s,1500,VOL_UP,1);
    assert(s.selected==0);
    assert(choose(&s,2000,POWER_KEY,1)==LINEAGE);
    s=(struct chooser){.ready=1,.selected=CHOOSER_DEFAULT};
    choose(&s,1500,VOL_DOWN,1);
    choose(&s,1600,VOL_DOWN,1);
    assert(s.selected==3);
    assert(choose(&s,2000,POWER_KEY,1)==RECOVERY);
    s=(struct chooser){.ready=1,.selected=CHOOSER_DEFAULT};
    assert(choose(&s,8000,POWER_KEY,1)==OMARCHY);
    s=(struct chooser){0};
    assert(choose(&s,900,VOL_DOWN,1)==OMARCHY);
    s=(struct chooser){.ready=1,.selected=CHOOSER_DEFAULT};
    choose(&s,900,VOL_DOWN,1);
    assert(choose(&s,850,POWER_KEY,1)==OMARCHY);
    s=(struct chooser){.ready=1,.selected=3,.armed=1};
    assert(choose(&s,900,VOL_DOWN,1)==WAITING && s.selected==0);
    s=(struct chooser){.ready=1,.timeout_ms=13000};
    assert(!choose(&s,9000,0,0));
    assert(!choose(&s,12900,VOL_DOWN,1));
    assert(!choose(&s,13001,0,0));
    assert(choose(&s,25900,0,0)==OMARCHY);
    s=(struct chooser){.ready=1,.hold=1};
    assert(!choose(&s,40000,0,0));
    assert(!choose(&s,41000,VOL_DOWN,1));
    assert(choose(&s,41000,POWER_KEY,1)==OMARCHY);
    struct touch_state t;
    touch_setup(&t,(struct input_absinfo){.maximum=1079},(struct input_absinfo){.maximum=2399});
    for(int i=0;i<4;i++)assert(tap(&t,540,530+400*i,530+400*i)==i);
    assert(tap(&t,84,530,530)<0);
    assert(tap(&t,995,930,930)<0);
    assert(tap(&t,540,720,720)<0);
    assert(tap(&t,540,530,930)<0);
    assert(tap(&t,540,530,2400)<0);
    event(&t,EV_ABS,ABS_MT_TRACKING_ID,24);
    event(&t,EV_SYN,SYN_DROPPED,0);
    assert(event(&t,EV_ABS,ABS_MT_TRACKING_ID,-1)<0);
}
