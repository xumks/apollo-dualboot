// SPDX-License-Identifier: MIT
/* Offline selector core. Caller supplies monotonic time, key events and a
 * validated XRGB8888 buffer. No block, boot or reboot operations here. */
#ifndef APOLLO_CHOOSER_H
#define APOLLO_CHOOSER_H
#include <stdint.h>
#include <stddef.h>
enum choice { WAITING, LINEAGE, OMARCHY };
enum { VOL_UP=115, VOL_DOWN=114, POWER_KEY=116 };
struct chooser {
    uint64_t start,last;
    unsigned selected,ready,armed;
    enum choice result;
};
static enum choice choose(struct chooser *s,uint64_t ms,int code,int value) {
    if(s->result)return s->result;
    if(ms<s->last || ms<s->start || ms-s->start>=8000 || !s->ready)
        return s->result=LINEAGE;
    s->last=ms;
    if(value!=1 || ms-s->start<500)return WAITING;
    if(code==VOL_DOWN || code==VOL_UP){
        s->selected=(code==VOL_DOWN);
        s->armed=1;
    } else if(code==POWER_KEY && s->armed)
        return s->result=s->selected?OMARCHY:LINEAGE;
    return WAITING;
}
static int draw_menu(const struct chooser *s,uint32_t *p,size_t pitch,size_t bytes) {
    if(!p || pitch<4320 || pitch>8192 || pitch%4 || bytes<2400*pitch)return 0;
    static const char alphabet[]="LINEAGOSMCHRY";
    static const unsigned char glyph[][7]={
      {16,16,16,16,16,16,31},{31,4,4,4,4,4,31},{17,25,25,21,19,19,17},
      {31,16,16,30,16,16,31},{14,17,17,31,17,17,17},{14,17,16,23,17,17,14},
      {14,17,17,17,17,17,14},{15,16,16,14,1,1,30},{17,27,21,21,17,17,17},
      {15,16,16,16,16,16,15},{17,17,17,31,17,17,17},{30,17,17,30,20,18,17},
      {17,17,10,4,4,4,4}};
    const char *labels[]={"LINEAGEOS","OMARCHY"};
    size_t stride=pitch/4;
    for(unsigned y=0;y<2400;y++)for(unsigned x=0;x<1080;x++)
        p[y*stride+x]=0x091625;
    for(unsigned i=0;i<2;i++){
        unsigned top=800+i*390,active=i==(s->ready?s->selected:0);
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
    uint64_t elapsed=s->last-s->start;
    if(elapsed<8000)for(unsigned y=1600;y<1612;y++)
        for(unsigned x=85;x<85+910*(8000-elapsed)/8000;x++)p[y*stride+x]=0x65e5ca;
    return 1;
}
#endif
