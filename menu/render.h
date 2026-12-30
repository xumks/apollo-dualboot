// SPDX-License-Identifier: MIT
#pragma once
struct mask {int w,h; const unsigned char *data;};
#include "art.h"
struct canvas {uint32_t *p; size_t stride;};
static inline unsigned blend_ui(unsigned a,unsigned b,unsigned t){
    unsigned rb=((a&0xff00ff)*(256-t)+(b&0xff00ff)*t)>>8;
    unsigned g=((a&0xff00)*(256-t)+(b&0xff00)*t)>>8;
    return (rb&0xff00ff)|(g&0xff00);
}
static void stamp(struct canvas c,const struct mask *m,int x,int y,unsigned color){
    if(x<0||y<0||x+m->w>1080||y+m->h>2400)return;
    for(int j=0;j<m->h;j++)for(int i=0;i<m->w;i++){
        int n=j*m->w+i;
        unsigned a=(m->data[n/2]>>(n%2?0:4))&15;
        uint32_t *p=c.p+(y+j)*c.stride+x+i;
        if(a)*p=a==15?color:blend_ui(*p,color,a*17);
    }
}
static void box_ui(struct canvas c,int x,int y,int w,int h,int r,unsigned left,unsigned right){
    for(int j=0;j<h;j++){
        int dy=j<r?r-j-1:j>=h-r?j-h+r:0;
        int inset=0;
        while((r-inset)*(r-inset)+dy*dy>r*r)inset++;
        for(int i=inset;i<w-inset;i++)
            c.p[(y+j)*c.stride+x+i]=left==right?left:blend_ui(left,right,i*256/w);
    }
}
#define UI_BG 0x0a111e
#define UI_MINT 0x69eed2
static void draw_clock(const struct chooser *s,uint64_t ms,struct canvas c){
    static const struct mask *digits[]={&digit0,&digit1,&digit2,&digit3,&digit4,&digit5,&digit6,&digit7,&digit8,&digit9};
    if(s->hold)return;
    uint64_t base=s->deadline_base?s->deadline_base:s->start;
    uint64_t limit=s->timeout_ms?s->timeout_ms:CHOOSER_TIMEOUT_MS;
    uint64_t elapsed=ms>=base?ms-base:0;
    uint64_t left=elapsed<limit?limit-elapsed:0;
    unsigned sec=(left+999)/1000;
    box_ui(c,875,1970,120,60,0,UI_BG,UI_BG);
    if(sec>=10)stamp(c,digits[sec/10%10],922,1986,UI_MINT);
    stamp(c,digits[sec%10],948,1986,UI_MINT);
    stamp(c,&seconds,976,1994,UI_MINT);
    box_ui(c,85,2050,910,12,6,0x263449,0x263449);
    int w=910*left/limit;
    if(w>=12)box_ui(c,85,2050,w,12,6,0x36b6c7,UI_MINT);
}
static int draw_menu(const struct chooser *s,uint32_t *p,size_t pitch,size_t bytes){
    if(!p||pitch<4320||pitch>8192||pitch%4||bytes<2400*pitch)return 0;
    struct canvas c={p,pitch/4};
    static const struct mask *titles[]={&title0,&title1,&title2,&title3};
    static const struct mask *subs[]={&sub0,&sub1,&sub2,&sub3};
    static const struct mask *icons[]={&icon0,&icon1,&icon2,&icon3};
    static const unsigned accents[]={0x68e3d0,UI_MINT,0x86baff,0xffbe83};
    for(int y=0;y<2400;y++){
        unsigned bg=y<700?blend_ui(UI_BG,0x12333e,(700-y)*256/700):UI_BG;
        for(int x=0;x<1080;x++)p[y*c.stride+x]=bg;
    }
    stamp(c,&icon5,83,99,UI_MINT);
    stamp(c,&brand,164,130-brand.h/2,UI_MINT);
    stamp(c,&heading,85,202,0xf3f8ff);
    for(unsigned i=0;i<4;i++){
        int top=380+400*i,on=i==s->selected,armed=on&&s->armed==2;
        unsigned ink=on?0x062b36:0xf2f6ff;
        unsigned tile=on?0x0b3a42:blend_ui(0x152235,accents[i],27);
        box_ui(c,85,top,910,300,48,on?0x95ffe4:0x2b3b51,on?0x95ffe4:0x2b3b51);
        box_ui(c,88,top+3,904,294,45,on?0x7af3cd:0x172537,on?0x59dce0:0x131f31);
        box_ui(c,137,top+69,162,162,44,tile,tile);
        stamp(c,icons[i],164,top+96,on?UI_MINT:accents[i]);
        stamp(c,titles[i],348,top+114-titles[i]->h/2,ink);
        const struct mask *sub=armed?&confirm:subs[i];
        stamp(c,sub,349,top+198-sub->h/2,on?0x154951:0xa9bdd3);
        stamp(c,armed?&icon6:&icon4,867,top+112,on?ink:0x8398b2);
    }
    if(!s->hold)stamp(c,&timer,85,1998-timer.h/2,0xcbd9ea);
    draw_clock(s,s->last,c);
    stamp(c,&tap_tip,540-tap_tip.w/2,2164,0xd5e3f4);
    stamp(c,&hint,540-hint.w/2,2228,0x90a7c1);
    return 1;
}
