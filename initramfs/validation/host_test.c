/* SPDX-License-Identifier: MIT; native host tests, no mount or real reboot. */
#define APOLLO_HOST_TEST 1
#define main apollo_validation_entry
#include "validation-init.c"
#undef main
#include <sys/wait.h>

static int exercise(const char *request,const char *expected,int expect_return,int fragmented) {
    int pair[2];
    if (socketpair(AF_UNIX,SOCK_STREAM,0,pair)) return 1;
    pid_t child=fork();
    if (child<0) return 2;
    if (!child) {
        close(pair[0]);
        int value=handle_request(pair[1]);
        close(pair[1]);
        _exit(value==expect_return ? 0:3);
    }
    close(pair[1]);
    if (fragmented) {
        size_t prefix=fragmented==2 ? (size_t)(strstr(request,"\r\n")+2-request):4;
        if (write(pair[0],request,prefix)!=(ssize_t)prefix) return 4;
        usleep(20000);
        request+=prefix;
    }
    size_t length=strlen(request);
    if (write(pair[0],request,length)!=(ssize_t)length) return 5;
    char response[4096]={0};size_t used=0;
    for (;;) {
        ssize_t count=read(pair[0],response+used,sizeof response-1-used);
        if (count<=0) break;
        used+=(size_t)count;
    }
    close(pair[0]);
    int status;
    if (waitpid(child,&status,0)!=child || !WIFEXITED(status) || WEXITSTATUS(status)) return 6;
    if (!strstr(response,expected)) return 7;
    char *body=strstr(response,"\r\n\r\n"),*field=strstr(response,"Content-Length: ");
    if (!body || !field || (size_t)strtoul(field+16,NULL,10)!=strlen(body+4)) return 8;
    return 0;
}

int main(void) {
    if (apollo_validation_entry()!=64) return 10;
    if (exercise("GET /status HTTP/1.1\r\nHost: test\r\n\r\n","temporary-ncm-validation",0,0)) return 11;
    if (exercise("GET /status HTTP/1.1\r\n\r\n","200 OK",0,1)) return 12;
    if (exercise("GET /../../etc/passwd HTTP/1.1\r\n\r\n","404 Not Found",0,0)) return 13;
    if (exercise("POST /return HTTP/1.1\r\nContent-Length: 0\r\n\r\n","return_requested",1,0)) return 14;
    if (exercise("POST /return HTTP/1.1\r\nHost: test\r\nContent-Length: 0\r\n\r\n","return_requested",1,2)) return 15;
    puts("Native host checks passed: PID1 guard, status, fragmented request and headers, path rejection, return flag, lengths, graceful EOF");
    return 0;
}
