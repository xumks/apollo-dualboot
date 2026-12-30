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
#ifndef APOLLO_NO_RENDER
#include "../menu/render.h"
#endif
/* Maps a panel Y coordinate to a row; returns CHOOSER_ITEMS when outside. */
static unsigned chooser_row(unsigned y) {
    for(unsigned i=0;i<CHOOSER_ITEMS;i++){
        unsigned top=380+i*400;
        if(y>=top && y<top+300)return i;
    }
    return CHOOSER_ITEMS;
}
#endif
