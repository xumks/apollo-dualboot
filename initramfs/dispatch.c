// SPDX-License-Identifier: MIT
#define _GNU_SOURCE
#include <sys/mount.h>
#include <sys/wait.h>
#include <sys/syscall.h>
#include <linux/reboot.h>
#include <unistd.h>
#include <signal.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#define APOLLO_NO_RENDER
#include "chooser.h"

static void restart(const char *target) {
    syscall(SYS_reboot,LINUX_REBOOT_MAGIC1,LINUX_REBOOT_MAGIC2,
            LINUX_REBOOT_CMD_RESTART2,target);
}
static int select_os(void) {
    for(int i=0;i<80;i++){
        if(!access("/dev/dri/card0",F_OK) && !access("/dev/input/event4",F_OK))break;
        usleep(100000);
    }
    usleep(700000);
    pid_t child=fork();
    if(child==0){
        setenv("APOLLO_MENU_TIMEOUT","20000",1);
#ifdef APOLLO_LINEAGE_TRIAL
        execl("/early/ld-linux-aarch64.so.1","ld.so","--library-path","/early","/early/menu","--choose-lineage",(char*)0);
#else
        execl("/early/ld-linux-aarch64.so.1","ld.so","--library-path","/early","/early/menu",(char*)0);
#endif
        _exit(127);
    }
    if(child<0)return OMARCHY;
    int status;
    for(int i=0;i<400;i++){
        pid_t r=waitpid(child,&status,WNOHANG);
        if(r==child)return WIFEXITED(status)?WEXITSTATUS(status)-40:OMARCHY;
        if(r<0 && errno!=EINTR)return OMARCHY;
        usleep(100000);
    }
    kill(child,SIGKILL);
    while(waitpid(child,&status,0)<0 && errno==EINTR){}
    return OMARCHY;
}
int main(void) {
    if(getpid()!=1)return 64;
    int action=OMARCHY;
    if(!mount("devtmpfs","/dev","devtmpfs",MS_NOSUID,"mode=0755")){
        action=select_os();
        umount2("/dev",MNT_DETACH);
    }
    if(action==FASTBOOT)restart("bootloader");
    if(action==RECOVERY)restart("recovery");
    if(action==LINEAGE)execl("/init","/init",(char*)0);
    execl("/early/omarchy","/init",(char*)0);
    restart("bootloader");
    for(;;)pause();
}
