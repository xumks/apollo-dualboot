/* SPDX-License-Identifier: MIT. Host-only offscreen shader validation. */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#define G3_HOST_TEST
#include "g3_gpu.h"
int main(void){
    unsigned char *dst=malloc(FRAME_BYTES);
    if(!dst) return 1;
    if(!gpu_init() || gpu_init_error){
        fprintf(stderr,"gpu init diagnostic code=%d vk_line=%d vk_error=%d\n",gpu_init_error,vk_line,vk_error);
        return 1;
    }
    memset(dst,0xa5,FRAME_BYTES);
    for(unsigned f=0;f<240;f++){
        if(!gpu_frame(f,dst)) {fprintf(stderr,"frame %u line %d error %d",f,vk_line,vk_error);return 2;}
        for(unsigned y=0;y<2400;y++)
            if(dst[y*4352+4320]!=0xa5 || dst[y*4352+4351]!=0xa5) return 3;
    }
    return rendered!=240;
}
