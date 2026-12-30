/* SPDX-License-Identifier: MIT
 * Included in a separate PID1 profile. No graphics ioctl runs in this parent.
 */
#define GRAPHICS_STAGES 3
#ifndef APOLLO_GRAPHICS_STAGE_LIMIT
#define APOLLO_GRAPHICS_STAGE_LIMIT 2
#endif
_Static_assert(APOLLO_GRAPHICS_STAGE_LIMIT==2 || APOLLO_GRAPHICS_STAGE_LIMIT==3,"Fixed graphics stage limit");
#define GRAPHICS_OUTPUT 1024
static const char *graphics_names[]={"drm-query","kgsl-query","vulkan-offscreen"};
static struct graphics_result {
    char output[GRAPHICS_OUTPUT+1];
    size_t used;
    int done,exit_code,timed_out,overflow;
} graphics_results[GRAPHICS_STAGES];
static pid_t graphics_pid;
static int graphics_pipe=-1,graphics_stage,graphics_enabled,graphics_stopped;
static double graphics_started;

static void graphics_stop(void) {
    graphics_stopped=1;
    if (graphics_pid>0) {
        (void)kill(-graphics_pid,SIGKILL);
        (void)kill(graphics_pid,SIGKILL);
        (void)waitpid(graphics_pid,NULL,WNOHANG);
    }
    if (graphics_pipe>=0) { close(graphics_pipe);graphics_pipe=-1; }
}

static int graphics_node(const char *sysdev,const char *node) {
    char text[40],tail;unsigned maj,min;
    if (read_line(sysdev,text,sizeof text) || sscanf(text,"%u:%u%c",&maj,&min,&tail)!=2 ||
        !maj || maj>4095 || min>1048575) return -1;
    if (!strcmp(node,"/dev/dri/card0") && (maj!=226 || min!=0)) return -1;
    /* /dev is the existing RAM tmpfs; never expose arbitrary sysfs nodes. */
    if (!mknod(node,S_IFCHR|0600,makedev(maj,min))) return 0;
    struct stat existing;
    return errno==EEXIST && !lstat(node,&existing) && S_ISCHR(existing.st_mode) &&
        existing.st_rdev==makedev(maj,min) ? 0:-1;
}

static void graphics_init(void) {
#ifdef APOLLO_HOST_TEST
    (void)graphics_node;
    graphics_enabled=0; /* Native protocol tests cannot create nodes or exec. */
#else
    directory("/dev/dri");directory("/run");
    if (mount("tmpfs","/run","tmpfs",MS_NODEV|MS_NOSUID|MS_NOEXEC,"mode=0700,size=4m")) { graphics_stopped=1;return; }
    directory("/run/graphics");directory("/run/graphics/cache");directory("/run/graphics/tmp");
    (void)graphics_node("/sys/class/drm/card0/dev","/dev/dri/card0");
    (void)graphics_node("/sys/class/kgsl/kgsl-3d0/dev","/dev/kgsl-3d0");
    graphics_enabled=1;
#endif
}

static void graphics_start(void) {
    if (!graphics_enabled || graphics_stopped || graphics_stage>=APOLLO_GRAPHICS_STAGE_LIMIT || graphics_pid>0) return;
    if (validation_deadline-monotonic_now()<45) { graphics_stopped=1;return; }
#ifdef APOLLO_HOST_TEST
    return; /* Test harness injects its own harmless pipe-writing children. */
#else
    /* Keep GPU and display failures independent; missing nodes are reported by
     * the corresponding fixed query, not used to suppress all other stages. */
    if (graphics_stage==0) (void)graphics_node("/sys/class/drm/card0/dev","/dev/dri/card0");
    else (void)graphics_node("/sys/class/kgsl/kgsl-3d0/dev","/dev/kgsl-3d0");
    int pair[2];
    if (pipe2(pair,O_CLOEXEC)) { graphics_stopped=1;return; }
    int flags=fcntl(pair[0],F_GETFL);
    if (flags<0 || fcntl(pair[0],F_SETFL,flags|O_NONBLOCK)) { close(pair[0]);close(pair[1]);graphics_stopped=1;return; }
    graphics_pid=fork();
    if (graphics_pid<0) { close(pair[0]);close(pair[1]);graphics_pid=0;graphics_stopped=1;return; }
    if (!graphics_pid) {
        (void)setpgid(0,0);
        close(pair[0]);
        if (dup2(pair[1],STDOUT_FILENO)<0) _exit(120);
        close(pair[1]);
        int null=open("/dev/null",O_RDWR|O_CLOEXEC);
        if (null<0 || dup2(null,STDIN_FILENO)<0 || dup2(null,STDERR_FILENO)<0) _exit(121);
        if (null>2) close(null);
        struct rlimit core={0,0},files={64,64},size={0,0},memory={512*1024*1024,512*1024*1024};
        if (setrlimit(RLIMIT_CORE,&core) || setrlimit(RLIMIT_FSIZE,&size) ||
            setrlimit(RLIMIT_NOFILE,&files) || setrlimit(RLIMIT_AS,&memory)) _exit(122);
        alarm(8);
        char *environment[]={"LD_LIBRARY_PATH=/opt/graphics/lib",
            "VK_DRIVER_FILES=/opt/graphics/freedreno_icd.aarch64.json",
            "VK_LOADER_LAYERS_DISABLE=*",
            "MESA_SHADER_CACHE_DISABLE=true","HOME=/run/graphics","XDG_CACHE_HOME=/run/graphics/cache",
            "TMPDIR=/run/graphics/tmp",NULL};
        char *drm[]={"/opt/graphics/bin/graphics-query","--drm-query",NULL};
        char *kgsl[]={"/opt/graphics/bin/graphics-query","--kgsl-query",NULL};
        char *vulkan[]={"/opt/graphics/bin/vulkan-offscreen",NULL};
        char **arguments=graphics_stage==0 ? drm : graphics_stage==1 ? kgsl:vulkan;
        execve(arguments[0],arguments,environment);
        int exec_error=errno;
        dprintf(STDOUT_FILENO,"{\"stage\":\"worker-exec\",\"exec_errno\":%d}\n",exec_error);
        _exit(127);
    }
    (void)setpgid(graphics_pid,graphics_pid);
    close(pair[1]);graphics_pipe=pair[0];graphics_started=monotonic_now();
#endif
}

static void graphics_drain(void) {
    if (graphics_pipe<0 || graphics_stage>=GRAPHICS_STAGES) return;
    struct graphics_result *result=&graphics_results[graphics_stage];
    /* Bound work per tick as well as total retained bytes. */
    for (int i=0;i<8;++i) {
        char data[256];ssize_t count=read(graphics_pipe,data,sizeof data);
        if (count<0 && errno==EINTR) continue;
        if (count<=0) break;
        size_t room=GRAPHICS_OUTPUT-result->used;
        size_t kept=(size_t)count<room ? (size_t)count:room;
        memcpy(result->output+result->used,data,kept);result->used+=kept;
        result->output[result->used]=0;
        if (kept!=(size_t)count) result->overflow=1;
    }
}

static void graphics_tick(void) {
    if (graphics_pid>0) {
        graphics_drain();
        struct graphics_result *result=&graphics_results[graphics_stage];
        if (!result->timed_out && monotonic_now()-graphics_started>=8) {
            result->timed_out=1;(void)kill(-graphics_pid,SIGKILL);(void)kill(graphics_pid,SIGKILL);
        }
        int status;pid_t ended=waitpid(graphics_pid,&status,WNOHANG);
        if (ended==graphics_pid) {
            graphics_drain();
            result->exit_code=WIFEXITED(status) ? WEXITSTATUS(status):128+(WIFSIGNALED(status) ? WTERMSIG(status):0);
            result->done=1;
            close(graphics_pipe);graphics_pipe=-1;graphics_pid=0;++graphics_stage;
        }
        /* An uninterruptible worker is never waited on synchronously. */
    }
    graphics_start();
}

static int graphics_body(char *buffer,size_t capacity) {
    int n=snprintf(buffer,capacity,"{\"profile\":\"temporary-graphics-validation\",\"enabled\":%s,"
        "\"planned_stages\":%d,\"state\":\"%s\",\"results\":[",graphics_enabled ? "true":"false",APOLLO_GRAPHICS_STAGE_LIMIT,
        graphics_stage>=APOLLO_GRAPHICS_STAGE_LIMIT ? "complete":graphics_stopped ? "stopped":graphics_pid>0 ? "running":"pending");
    if (n<0 || (size_t)n>=capacity) return -1;
    size_t used=(size_t)n;
    for (int i=0;i<GRAPHICS_STAGES;++i) {
        struct graphics_result *r=&graphics_results[i];
        n=snprintf(buffer+used,capacity-used,"%s{\"name\":\"%s\",\"done\":%s,\"exit_code\":%d,"
            "\"timed_out\":%s,\"truncated\":%s,\"stdout\":\"",i ? ",":"",graphics_names[i],
            r->done ? "true":"false",r->exit_code,r->timed_out ? "true":"false",r->overflow ? "true":"false");
        if (n<0 || (size_t)n>=capacity-used) return -1;
        used+=(size_t)n;
        for (size_t j=0;j<r->used;++j) {
            unsigned char c=(unsigned char)r->output[j];
            if (used+3>=capacity) return -1;
            if (c=='"' || c=='\\') buffer[used++]='\\';
            buffer[used++]=c>=32 && c<127 ? (char)c:' ';
        }
        if (used+4>=capacity) return -1;
        memcpy(buffer+used,"\"}",2);used+=2;
    }
    if (used+4>=capacity) return -1;
    memcpy(buffer+used,"]}\n",4);return (int)(used+3);
}
