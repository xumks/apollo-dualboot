/* SPDX-License-Identifier: MIT; harmless pipe children only, no exec or devices. */
#define APOLLO_HOST_TEST 1
#define main apollo_graphics_entry
#include "graphics-init.c"
#undef main

static int child_case(int mode) {
    int pair[2];if (pipe2(pair,O_CLOEXEC|O_NONBLOCK)) return 1;
    graphics_pid=fork();
    if (graphics_pid<0) return 2;
    if (!graphics_pid) {
        (void)setpgid(0,0);close(pair[0]);
        if (mode==1) for (;;) pause();
        if (mode==2) {
            char oversized[2304];memset(oversized,'x',sizeof oversized);
            if (write(pair[1],oversized,sizeof oversized)!=(ssize_t)sizeof oversized) _exit(4);
            close(pair[1]);_exit(0);
        }
        static const char text[]="{\"quoted\":\"a\\\"b\"}\n";
        if (write(pair[1],text,sizeof text-1)!=(ssize_t)(sizeof text-1)) _exit(3);
        close(pair[1]);_exit(0);
    }
    (void)setpgid(graphics_pid,graphics_pid);close(pair[1]);graphics_pipe=pair[0];
    graphics_started=monotonic_now()-(mode==1 ? 9:0);
    for (int i=0;i<200 && graphics_pid>0;++i) { graphics_tick();usleep(1000); }
    return graphics_pid>0 ? 4:0;
}

int main(void) {
    graphics_init();
    if (graphics_enabled || graphics_stage) return 10;
    if (child_case(0) || !graphics_results[0].done || graphics_results[0].exit_code) return 11;
    if (child_case(1) || !graphics_results[1].done || !graphics_results[1].timed_out) return 12;
    if (graphics_results[1].exit_code!=128+SIGKILL) return 13;
    if (child_case(2) || !graphics_results[2].overflow || graphics_results[2].used!=GRAPHICS_OUTPUT) return 16;
    validation_deadline=monotonic_now()+180;
    double saved=validation_deadline;graphics_tick();
    if (validation_deadline!=saved) return 17;
    pid_t deadline_child=fork();
    if (deadline_child<0) return 18;
    if (!deadline_child) { validation_deadline=monotonic_now()-1;check_deadline();_exit(19); }
    int deadline_status;
    if (waitpid(deadline_child,&deadline_status,0)!=deadline_child || !WIFEXITED(deadline_status) || WEXITSTATUS(deadline_status)!=98) return 20;
    struct graphics_result *last=&graphics_results[2];
    last->used=GRAPHICS_OUTPUT;memset(last->output,'"',last->used);last->output[last->used]=0;
    char body[8192];int size=graphics_body(body,sizeof body);
    if (size<=0 || size!=(int)strlen(body)) return 14;
    if (graphics_body(body,32)!=-1) return 15;
    size=graphics_body(body,sizeof body);fwrite(body,1,(size_t)size,stdout);
    return 0;
}
