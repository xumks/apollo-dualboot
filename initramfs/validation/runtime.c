/* SPDX-License-Identifier: MIT
 * Appended to the pinned review helper prefix, never to the old review image.
 * Fixed HTTP status/return endpoints; no command execution or disk mounts.
 */
static double validation_deadline;

static double monotonic_now(void) {
    struct timespec value;
    if (clock_gettime(CLOCK_MONOTONIC,&value)<0) return 0;
    return (double)value.tv_sec + value.tv_nsec/1000000000.0;
}

static void return_to_stock(void) {
    if (gadget_bound) {
        (void)put(GADGET "/UDC","\n");
        gadget_bound=0;
    }
#ifdef APOLLO_HOST_TEST
    _exit(98); /* A host test can never invoke reboot. */
#else
    dprintf(2,"Apollo validation: returning through the existing boot chain\n");
    (void)reboot(RB_AUTOBOOT);
    dprintf(2,"Apollo validation: reboot failed; use physical Power key\n");
#endif
}

static void check_deadline(void) {
    double now=monotonic_now();
    if (validation_deadline>0 && now>=validation_deadline) {
        validation_deadline=now+30;
        return_to_stock();
    }
}

static void validation_pause(void) {
    check_deadline();
    struct timespec pause={.tv_sec=1};
    (void)nanosleep(&pause,NULL);
    check_deadline();
}

static int setup_ipv6(const char *interface) {
    int sock=socket(AF_INET6,SOCK_STREAM|SOCK_CLOEXEC,0);
    if (sock<0) deny("IPv6 socket unavailable");
    struct ifreq ifr={0};
    memcpy(ifr.ifr_name,interface,strlen(interface)+1);
    if (ioctl(sock,SIOCGIFFLAGS,&ifr)<0) deny("interface flags unavailable");
    ifr.ifr_flags|=IFF_UP;
    if (ioctl(sock,SIOCSIFFLAGS,&ifr)<0) deny("NCM interface cannot be enabled");
    struct in6_ifreq request={0};
    request.ifr6_ifindex=(int)if_nametoindex(interface);
    request.ifr6_prefixlen=64;
    if (!request.ifr6_ifindex || inet_pton(AF_INET6,"fe80::a11:0:0:2",&request.ifr6_addr)!=1)
        deny("invalid NCM IPv6 configuration");
    if (ioctl(sock,SIOCSIFADDR,&request)<0 && errno!=EEXIST) deny("NCM link-local address failed");
    int one=1;
    if (setsockopt(sock,IPPROTO_IPV6,IPV6_V6ONLY,&one,sizeof one)<0 ||
        setsockopt(sock,SOL_SOCKET,SO_BINDTODEVICE,interface,strlen(interface)+1)<0)
        deny("NCM socket restriction failed");
    struct sockaddr_in6 address={.sin6_family=AF_INET6,.sin6_port=htons(8080)};
    if (bind(sock,(struct sockaddr *)&address,sizeof address)<0 || listen(sock,2)<0)
        deny("NCM listener unavailable");
    return sock;
}

static void safe_text(char *text) {
    for (char *p=text;*p;++p)
        if (!((*p>='a' && *p<='z') || (*p>='A' && *p<='Z') ||
              (*p>='0' && *p<='9') || *p=='.' || *p=='-' || *p=='_')) *p='_';
}

static int status_body(char *buffer,size_t capacity) {
    struct utsname system;
    char release[128]="unavailable",boot_id[80]="unavailable",state[64]="unavailable";
    if (uname(&system)==0) snprintf(release,sizeof release,"%.127s",system.release);
    (void)read_line("/proc/sys/kernel/random/boot_id",boot_id,sizeof boot_id);
    (void)read_line("/sys/class/udc/a600000.dwc3/state",state,sizeof state);
    safe_text(release);safe_text(boot_id);safe_text(state);
    int remaining=validation_deadline>0 ? (int)(validation_deadline-monotonic_now()) : 0;
    if (remaining<0) remaining=0;
    return snprintf(buffer,capacity,
        "{\"project\":\"Apollo DualBoot\",\"profile\":\"temporary-ncm-validation\","
        "\"root\":\"RAM\",\"block_devices\":0,\"shell\":false,\"kernel\":\"%s\","
        "\"boot_id\":\"%s\",\"udc_state\":\"%s\",\"return_in_seconds\":%d}\n",
        release,boot_id,state,remaining);
}

static int send_all(int client,const char *data,size_t length) {
    while (length) {
        check_deadline();
        ssize_t count=send(client,data,length,MSG_NOSIGNAL);
        if (count<0 && errno==EINTR) continue;
        if (count<=0) return -1;
        data+=count;length-=(size_t)count;
    }
    return 0;
}

static int handle_request(int client) {
    struct timeval timeout={.tv_sec=1};
    if (setsockopt(client,SOL_SOCKET,SO_RCVTIMEO,&timeout,sizeof timeout)<0 ||
        setsockopt(client,SOL_SOCKET,SO_SNDTIMEO,&timeout,sizeof timeout)<0) return 0;
    char request[512]={0},body[1024],header[256];
    size_t used=0;
    /* Consume all headers: closing with unread TCP data can reset the stream. */
    while (used<sizeof request-1 && !strstr(request,"\r\n\r\n")) {
        check_deadline();
        ssize_t count=recv(client,request+used,sizeof request-1-used,0);
        if (count<0 && errno==EINTR) continue;
        if (count<=0) break;
        used+=(size_t)count;
    }
    if (!strstr(request,"\r\n\r\n")) return 0;
    int wants_status=used>=22 && (!strncmp(request,"GET /status HTTP/1.1\r\n",22) ||
                                  !strncmp(request,"GET /status HTTP/1.0\r\n",22));
    int wants_return=used>=23 && !strncmp(request,"POST /return HTTP/1.1\r\n",23);
    int count;
    if (wants_status) count=status_body(body,sizeof body);
    else if (wants_return) count=snprintf(body,sizeof body,"{\"return_requested\":true}\n");
    else count=snprintf(body,sizeof body,"{\"error\":\"fixed-endpoints-only\"}\n");
    if (count<0 || (size_t)count>=sizeof body) return 0;
    int head=snprintf(header,sizeof header,
        "HTTP/1.1 %s\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: close\r\n\r\n",
        wants_status || wants_return ? "200 OK":"404 Not Found",count);
    if (head<=0 || (size_t)head>=sizeof header || send_all(client,header,(size_t)head)<0 ||
        send_all(client,body,(size_t)count)<0) return 0;
    /* Send FIN while USB is still bound. The host reads the full response and
     * EOF, then closes its socket. Bound waiting also permits uncooperative
     * clients without delaying the independent PID1 deadline indefinitely. */
    (void)shutdown(client,SHUT_WR);
    if (wants_return) {
        char discard[128];
        double until=monotonic_now()+1;
        while (monotonic_now()<until) {
            check_deadline();
            ssize_t received=recv(client,discard,sizeof discard,0);
            if (received<=0) break;
        }
        struct timespec grace={.tv_nsec=200000000};
        (void)nanosleep(&grace,NULL);
    }
    return wants_return;
}

static void serve_validation(int sock) {
    for (;;) {
        check_deadline();
        if (!block_inventory_safe()) deny("unexpected block device");
        struct pollfd event={.fd=sock,.events=POLLIN};
        int ready=poll(&event,1,500);
        if (ready<0 && errno==EINTR) continue;
        if (ready<0) deny("status polling failed");
        if (!ready) continue;
        int client=accept4(sock,NULL,NULL,SOCK_CLOEXEC);
        if (client<0) continue;
        int leave=handle_request(client);
        close(client);
        if (leave) return_to_stock();
    }
}

int main(void) {
    if (getpid()!=1) {
        dprintf(2,"Apollo validation refuses setup outside PID 1\n");
        return 64;
    }
    validation_deadline=monotonic_now()+180;
    umask(077);signal(SIGPIPE,SIG_IGN);
    directory("/dev");
    if (mount("tmpfs","/dev","tmpfs",MS_NOSUID|MS_NOEXEC,"mode=0755,size=1m")<0) deny("RAM dev failed");
    if (mknod("/dev/console",S_IFCHR|0600,makedev(5,1))<0 ||
        mknod("/dev/null",S_IFCHR|0600,makedev(1,3))<0 ||
        mknod("/dev/zero",S_IFCHR|0600,makedev(1,5))<0 ||
        mknod("/dev/urandom",S_IFCHR|0600,makedev(1,9))<0) deny("character nodes failed");
    int console=open("/dev/console",O_RDWR|O_CLOEXEC);
    if (console>=0) {
        for (int i=0;i<3;++i) if (dup2(console,i)<0) deny("console setup failed");
        if (console>2) close(console);
    }
    dprintf(2,"Apollo temporary validation: automatic return attempt in 180 seconds\n");
    directory("/proc");directory("/sys");directory("/config");
    if (mount("proc","/proc","proc",MS_RDONLY|MS_NODEV|MS_NOSUID|MS_NOEXEC,NULL)<0 ||
        mount("sysfs","/sys","sysfs",MS_RDONLY|MS_NODEV|MS_NOSUID|MS_NOEXEC,NULL)<0)
        deny("read-only inspection filesystems failed");
    if (!block_inventory_safe()) deny("block inventory is not empty");
    char interface[IFNAMSIZ];
    setup_ncm(interface);
    serve_validation(setup_ipv6(interface));
    deny("unexpected PID1 return");
}
