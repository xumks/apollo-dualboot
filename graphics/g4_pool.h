/* SPDX-License-Identifier: MIT. Child only, before applying RLIMIT_FSIZE=0. */
#include <sys/syscall.h>
#include <unistd.h>
#include <fcntl.h>
static int prepare_pool(void){
    int m=syscall(SYS_memfd_create,"apollo-g4",0);
    if(m<0 || ftruncate(m,4096000) || (m!=60 && dup2(m,60)!=60))return 0;
    if(m!=60)close(m);
    return 1;
}
