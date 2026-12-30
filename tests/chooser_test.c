#include "../initramfs/chooser.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
int main(void){
    struct chooser s={.ready=1};
    assert(!choose(&s,30,POWER_KEY,1));
    assert(!choose(&s,800,POWER_KEY,1));
    assert(!choose(&s,1000,VOL_DOWN,1));
    assert(!choose(&s,1200,POWER_KEY,2));
    size_t n=4352*2400;
    uint32_t *p=malloc(n);assert(p);memset(p,0x55,n);
    assert(!draw_menu(&s,p,4352,n-1));
    assert(draw_menu(&s,p,4352,n));
    for(int i=0;i<2400;i++) assert(p[i*1088+1080]==0x55555555);
    assert(p[1200*1088+99]==0x65e5ca);free(p);
    assert(choose(&s,1400,POWER_KEY,1)==OMARCHY);
    s=(struct chooser){.ready=1};choose(&s,1500,VOL_DOWN,1);
    assert(choose(&s,8000,POWER_KEY,1)==LINEAGE);
    s=(struct chooser){0};assert(choose(&s,900,VOL_DOWN,1)==LINEAGE);
    s=(struct chooser){.ready=1};choose(&s,900,VOL_DOWN,1);
    assert(choose(&s,850,POWER_KEY,1)==LINEAGE);
}
