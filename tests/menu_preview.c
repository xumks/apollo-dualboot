#include <stdio.h>
#include "../initramfs/chooser.h"
static uint32_t pixels[2400][1080];
int main(void){
    struct chooser s={.ready=1,.selected=1,.timeout_ms=20000,.last=4000};
    if(!draw_menu(&s,*pixels,sizeof pixels[0],sizeof pixels))return 1;
    return fwrite(pixels,1,sizeof pixels,stdout)!=sizeof pixels;
}
