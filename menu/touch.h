// SPDX-License-Identifier: MIT
#pragma once
#include <linux/input.h>
#include "../initramfs/chooser.h"
struct touch_state {
    struct input_absinfo xaxis,yaxis;
    int slot,tracking,invalid,x,y,row,have_x,have_y;
};
static void touch_setup(struct touch_state *t,struct input_absinfo x,struct input_absinfo y) {
    *t=(struct touch_state){.xaxis=x,.yaxis=y,.row=-1};
}
static int panel_pos(int raw,struct input_absinfo a,int size) {
    if(a.maximum<=a.minimum || raw<a.minimum || raw>a.maximum)return -1;
    return (int)(((int64_t)raw-a.minimum)*size/((int64_t)a.maximum-a.minimum+1));
}
static int touch_event(struct touch_state *t,const struct input_event *e,int armed) {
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
            }else if(t->tracking){
                t->tracking=0;
                return !t->invalid && armed?t->row:-1;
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
