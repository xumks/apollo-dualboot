// SPDX-License-Identifier: MIT
/* Offline selector core. Caller supplies monotonic time, key events and a
 * validated XRGB8888 buffer. No block, boot or reboot operations here. */
#ifndef APOLLO_CHOOSER_H
#define APOLLO_CHOOSER_H
#include <stdint.h>
#include <stddef.h>
enum choice { WAITING, LINEAGE, OMARCHY, FASTBOOT, RECOVERY };
enum { VOL_UP=115, VOL_DOWN=114, POWER_KEY=116 };
#define CHOOSER_ITEMS 4
#define CHOOSER_DEFAULT 1          /* OMARCHY: the Linux side stays the default */
#define CHOOSER_TIMEOUT_MS 8000
#define CHOOSER_ARM_MS 500
struct chooser {
    uint64_t start,last,timeout_ms;
    uint64_t deadline_base;
    unsigned hold;
    unsigned selected,ready,armed;
    enum choice result;
};
static enum choice choose(struct chooser *s,uint64_t ms,int code,int value) {
    if(s->result)return s->result;
    uint64_t limit=s->timeout_ms?s->timeout_ms:CHOOSER_TIMEOUT_MS;
    if(ms<s->last || ms<s->start || (!s->hold && ms-(s->deadline_base?s->deadline_base:s->start)>=limit) || !s->ready)
        return s->result=OMARCHY;
    s->last=ms;
    if(value!=1 || ms-s->start<CHOOSER_ARM_MS)return WAITING;
    if(code==VOL_DOWN){
        s->selected=(s->selected+1)%CHOOSER_ITEMS;
        s->armed=1;
        s->deadline_base=ms;
    } else if(code==VOL_UP){
        s->selected=(s->selected+CHOOSER_ITEMS-1)%CHOOSER_ITEMS;
        s->armed=1;
        s->deadline_base=ms;
    } else if(code==POWER_KEY && s->armed)
        return s->result=(enum choice)(s->selected+1);
    return WAITING;
}
static int draw_menu(const struct chooser *s,uint32_t *p,size_t pitch,size_t bytes) {
    if(!p || pitch<4320 || pitch>8192 || pitch%4 || bytes<2400*pitch)return 0;
    static const char alphabet[]="LINEAGOSMCHRYFTBV";
    static const unsigned char glyph[][7]={
      {16,16,16,16,16,16,31},{31,4,4,4,4,4,31},{17,25,25,21,19,19,17},
      {31,16,16,30,16,16,31},{14,17,17,31,17,17,17},{14,17,16,23,17,17,14},
      {14,17,17,17,17,17,14},{15,16,16,14,1,1,30},{17,27,21,21,17,17,17},
      {15,16,16,16,16,16,15},{17,17,17,31,17,17,17},{30,17,17,30,20,18,17},
      {17,17,10,4,4,4,4},{31,16,16,30,16,16,16},{31,4,4,4,4,4,4},
      {30,17,17,30,17,17,30},{17,17,17,17,17,10,4}};
    static const char *labels[CHOOSER_ITEMS]={"LINEAGEOS","OMARCHY","FASTBOOT","RECOVERY"};
    size_t stride=pitch/4;
    for(unsigned y=0;y<2400;y++)for(unsigned x=0;x<1080;x++)
        p[y*stride+x]=0x091625;
    for(unsigned i=0;i<CHOOSER_ITEMS;i++){
        unsigned top=380+i*400,active=i==s->selected;
        for(unsigned y=top;y<top+300;y++)for(unsigned x=85;x<995;x++)
            p[y*stride+x]=active?0x65e5ca:0x1b3249;
        for(unsigned j=0;labels[i][j];j++){
            unsigned k=0;while(alphabet[k] && alphabet[k]!=labels[i][j])k++;
            if(!alphabet[k])return 0;
            for(unsigned y=0;y<98;y++)for(unsigned x=0;x<70;x++)
                if(glyph[k][y/14]&(16>>(x/14)))
                    p[(top+101+y)*stride+165+j*84+x]=active?0x091625:(s->ready?0xe1ebfb:0x71869b);
        }
    }
    if(s->armed==2 && s->selected<CHOOSER_ITEMS){
        unsigned top=380+s->selected*400;
        for(unsigned y=top+238;y<top+254;y++)
            for(unsigned x=165;x<915;x++)p[y*stride+x]=0x091625;
    }
    uint64_t base=s->deadline_base?s->deadline_base:s->start;
    uint64_t elapsed=s->last>=base?s->last-base:0;
    uint64_t limit=s->timeout_ms?s->timeout_ms:CHOOSER_TIMEOUT_MS;
    if(!s->hold && elapsed<limit)for(unsigned y=2050;y<2062;y++)
        for(unsigned x=85;x<85+910*(limit-elapsed)/limit;x++)
            p[y*stride+x]=0x65e5ca;
    return 1;
}
/* Maps a panel Y coordinate to a row; returns CHOOSER_ITEMS when outside. */
static unsigned chooser_row(unsigned y) {
    for(unsigned i=0;i<CHOOSER_ITEMS;i++){
        unsigned top=380+i*400;
        if(y>=top && y<top+300)return i;
    }
    return CHOOSER_ITEMS;
}
#endif
