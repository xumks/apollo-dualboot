// SPDX-License-Identifier: MIT
#pragma once
#include <linux/input.h>
#include "../initramfs/chooser.h"
struct touch_state {
    struct input_absinfo xaxis,yaxis;
    int slot,tracking,invalid,x,y,row,have_x,have_y;
    int64_t down_ms;
    int pending_row;
    int64_t pending_ms;
};
static void touch_setup(struct touch_state *t,struct input_absinfo x,struct input_absinfo y) {
    *t=(struct touch_state){.xaxis=x,.yaxis=y,.row=-1,.pending_row=-1};
}
static int panel_pos(int raw,struct input_absinfo a,int size) {
    if(a.maximum<=a.minimum || raw<a.minimum || raw>a.maximum)return -1;
    return (int)(((int64_t)raw-a.minimum)*size/((int64_t)a.maximum-a.minimum+1));
}
/* A tap is accepted once the panel has been quiet for 200 ms, or as soon as the
 * next contact starts (a double tap is two quick contacts, so waiting for
 * silence would swallow the first one).  Contacts shorter than 50 ms are the
 * controller's ghosts and are dropped. */
static int touch_take(struct touch_state *t,int64_t now) {
    if(t->pending_row<0)return -1;
    if(!t->tracking && now-t->pending_ms<200)return -1;
    int row=t->pending_row;
    t->pending_row=-1;
    return row;
}
static int touch_event(struct touch_state *t,const struct input_event *e,int armed,int64_t now) {
    if(e->type==EV_SYN && e->code==SYN_DROPPED){
        touch_setup(t,t->xaxis,t->yaxis);return -1;
    }
    if(e->type==EV_ABS){
        if(e->code==ABS_MT_SLOT)t->slot=e->value;
        if(t->slot){ if(t->tracking)t->invalid=1;return -1; }
        if(e->code==ABS_MT_TRACKING_ID){
            if(e->value>=0){
                t->invalid=!armed || t->tracking;
                t->tracking=1;t->row=-1;
                t->down_ms=now;
            }else if(t->tracking){
                t->tracking=0;
                int64_t held=now-t->down_ms;
                if(held<50 || held>1200)t->invalid=1;
                if(!t->invalid && armed && t->row>=0){
                    t->pending_row=t->row;
                    t->pending_ms=now;
                }
            }
        }
        // Type B can omit an axis that hasn't changed since the last tap.
        if(e->code==ABS_MT_POSITION_X){t->x=panel_pos(e->value,t->xaxis,1080);t->have_x=1;}
        if(e->code==ABS_MT_POSITION_Y){t->y=panel_pos(e->value,t->yaxis,2400);t->have_y=1;}
    }
    if(e->type==EV_SYN && e->code==SYN_REPORT && t->tracking){
        int row=(int)chooser_row((unsigned)t->y);
        if(!t->have_x || !t->have_y || t->x<85 || t->x>=995 ||
           row>=CHOOSER_ITEMS || (t->row>=0 && t->row!=row))t->invalid=1;
        t->row=row;
    }
    return -1;
}
