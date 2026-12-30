#include <stdint.h>
#include <stdio.h>
#include <sys/resource.h>
#include "g4_pool.h"
extern int g4_init(uint32_t*,int);
extern int g4_init_error,g4_init_errno,g4_connect_error;
static uint32_t data[2*640*800];
int main(int argc,char **argv){
    struct rlimit zero={0,0};
    if(!prepare_pool() || (argc==1 && setrlimit(RLIMIT_FSIZE,&zero)))return 4;
    if(!g4_init(data,1) || g4_init_error || g4_connect_error){
        fprintf(stderr,"g4 init diagnostic code=%d connect=%d errno=%d\n",g4_init_error,g4_connect_error,g4_init_errno);
        return 1;
    }
    if(data[0]!=0x31e5cd || data[640*800]!=0xa883ff)return 1;
    if(argc==2){
        FILE *file=fopen(argv[1],"wb");
        if(!file || fwrite(data,1,sizeof data,file)!=sizeof data || fclose(file)) return 2;
    }
    puts("G4 socketpair, wl_shm, seat passed");
}
