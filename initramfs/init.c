/* SPDX-License-Identifier: MIT
 * Apollo DualBoot: minimal RAM-only PID 1, prepared offline, NOT device-tested.
 * No execution of programs, shells, modules, mount of block devices, or reboot.
 * This userspace cannot prevent writes by firmware or early kernel drivers.
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <net/if.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/time.h>
#include <unistd.h>

#define GADGET "/config/usb_gadget/apollo"
#define DEVICE_IP "192.0.2.2"
#define NETMASK "255.255.255.252"
static int gadget_bound;

static int put(const char *path, const char *value) {
    int fd = open(path, O_WRONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return -1;
    size_t length = strlen(value);
    ssize_t count = write(fd, value, length);
    int saved = errno;
    int closed = close(fd);
    errno = saved;
    return count == (ssize_t)length && closed == 0 ? 0 : -1;
}

static int read_line(const char *path, char *value, size_t length) {
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return -1;
    ssize_t count = read(fd, value, length - 1);
    close(fd);
    if (count <= 0 || (size_t)count == length - 1) return -1;
    value[count] = 0;
    value[strcspn(value, "\r\n")] = 0;
    return 0;
}

static void deny(const char *reason) __attribute__((noreturn));
static void deny(const char *reason) {
    if (gadget_bound) {
        if (put(GADGET "/UDC", "\n") < 0)
            dprintf(2, "Apollo: WARNING: UDC unbind failed\n");
        gadget_bound = 0;
    }
    dprintf(2, "Apollo: BLOCKED: %s; staying in RAM; no automatic reboot\n", reason);
    for (;;) sleep(30);
}

static void directory(const char *path) {
    if (mkdir(path, 0755) < 0 && errno != EEXIST) deny(path);
}

static int block_inventory_safe(void) {
    DIR *dir = opendir("/sys/class/block");
    if (!dir) return 0;
    int safe = 1;
    struct dirent *entry;
    for (;;) {
        errno = 0;
        entry = readdir(dir);
        if (!entry) { if (errno) safe = 0; break; }
        if (entry->d_name[0] == '.') continue;
        dprintf(2, "Apollo: disallowed block device: %s\n", entry->d_name);
        safe = 0;
    }
    closedir(dir);
    return safe;
}

static void write_attribute(const char *path, const char *value) {
    if (put(path, value) < 0) deny(path);
}

static int udc_matches(const char *expected) {
    DIR *dir = opendir("/sys/class/udc");
    if (!dir) return 0;
    unsigned count = 0;
    int match = 0;
    errno = 0;
    struct dirent *entry;
    while ((entry = readdir(dir))) {
        if (entry->d_name[0] == '.') continue;
        ++count;
        if (!strcmp(entry->d_name, expected)) match = 1;
    }
    if (errno) match = 0;
    closedir(dir);
    return count == 1 && match;
}

static void setup_ncm(char *interface) {
    char vid[16], pid[16], udc[128];
    /* These files are deliberately absent from the offline review archive. */
    if (access("/etc/apollo/enable-ncm", F_OK) != 0) deny("NCM runtime gate absent");
    if (read_line("/etc/apollo/usb-vid", vid, sizeof vid) < 0 ||
        read_line("/etc/apollo/usb-pid", pid, sizeof pid) < 0 ||
        read_line("/etc/apollo/udc", udc, sizeof udc) < 0) deny("USB identity not reviewed");
    char *end;
    unsigned long vendor = strtoul(vid, &end, 16);
    if (*end || !vendor || vendor > 65535) deny("invalid USB VID");
    unsigned long product = strtoul(pid, &end, 16);
    if (*end || !product || product > 65535) deny("invalid USB PID");
    for (const char *p = udc; *p; ++p)
        if (!((*p >= 'a' && *p <= 'z') || (*p >= 'A' && *p <= 'Z') ||
              (*p >= '0' && *p <= '9') || *p == '.' || *p == '_' || *p == '-')) deny("invalid UDC name");
    if (!*udc || !udc_matches(udc)) deny("UDC is not the single reviewed controller");
    if (mount("configfs", "/config", "configfs", MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL) < 0)
        deny("configfs unavailable");
    directory(GADGET);
    write_attribute(GADGET "/idVendor", vid);
    write_attribute(GADGET "/idProduct", pid);
    write_attribute(GADGET "/bcdUSB", "0x0200");
    write_attribute(GADGET "/bcdDevice", "0x0001");
    directory(GADGET "/strings/0x409");
    write_attribute(GADGET "/strings/0x409/serialnumber", "apollo-ram-review");
    write_attribute(GADGET "/strings/0x409/manufacturer", "Apollo DualBoot");
    write_attribute(GADGET "/strings/0x409/product", "Apollo RAM NCM experiment");
    directory(GADGET "/configs/c.1");
    write_attribute(GADGET "/configs/c.1/MaxPower", "100");
    directory(GADGET "/configs/c.1/strings/0x409");
    write_attribute(GADGET "/configs/c.1/strings/0x409/configuration", "NCM only");
    directory(GADGET "/functions/ncm.usb0");
    write_attribute(GADGET "/functions/ncm.usb0/dev_addr", "02:41:50:4f:4c:02");
    write_attribute(GADGET "/functions/ncm.usb0/host_addr", "02:41:50:4f:4c:01");
    write_attribute(GADGET "/functions/ncm.usb0/ifname", "apncm%d");
    if (symlink(GADGET "/functions/ncm.usb0", GADGET "/configs/c.1/ncm.usb0") < 0)
        deny("NCM configuration link failed");
    if (!block_inventory_safe()) deny("block inventory changed before USB bind");
    write_attribute(GADGET "/UDC", udc);
    gadget_bound = 1;
    /* The reviewed 4.19 driver assigns %d when netdev registers at UDC bind. */
    if (read_line(GADGET "/functions/ncm.usb0/ifname", interface, IFNAMSIZ) < 0 ||
        strcmp(interface, "apncm0")) deny("unexpected NCM interface");
}

static void interface_ioctl(int sock, const char *interface, unsigned long request, const char *address) {
    struct ifreq ifr = {0};
    memcpy(ifr.ifr_name, interface, strlen(interface) + 1);
    struct sockaddr_in *sin = (struct sockaddr_in *)&ifr.ifr_addr;
    sin->sin_family = AF_INET;
    if (inet_pton(AF_INET, address, &sin->sin_addr) != 1 || ioctl(sock, request, &ifr) < 0)
        deny("NCM IPv4 configuration failed");
}

static int setup_network(const char *interface) {
    int sock = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (sock < 0) deny("IPv4 socket unavailable");
    interface_ioctl(sock, interface, SIOCSIFADDR, DEVICE_IP);
    interface_ioctl(sock, interface, SIOCSIFNETMASK, NETMASK);
    struct ifreq ifr = {0};
    memcpy(ifr.ifr_name, interface, strlen(interface) + 1);
    if (ioctl(sock, SIOCGIFFLAGS, &ifr) < 0) deny("NCM interface flags unavailable");
    ifr.ifr_flags |= IFF_UP;
    if (ioctl(sock, SIOCSIFFLAGS, &ifr) < 0) deny("NCM interface cannot be enabled");
    if (setsockopt(sock, SOL_SOCKET, SO_BINDTODEVICE, interface, strlen(interface) + 1) < 0)
        deny("cannot restrict status socket to NCM");
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_port = htons(8080)};
    if (inet_pton(AF_INET, DEVICE_IP, &addr.sin_addr) != 1 ||
        bind(sock, (struct sockaddr *)&addr, sizeof addr) < 0 || listen(sock, 1) < 0)
        deny("NCM status listener failed");
    return sock;
}

static void serve_status(int sock) {
    const char body[] = "{\"project\":\"Apollo DualBoot\",\"root\":\"RAM\",\"shell\":false,\"device_validated\":false}\n";
    const char bad[] = "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n";
    for (;;) {
        if (!block_inventory_safe()) deny("late block device appeared");
        struct pollfd pollfd = {.fd = sock, .events = POLLIN};
        int ready = poll(&pollfd, 1, 1000);
        if (ready < 0 && errno == EINTR) continue;
        if (ready < 0) deny("status polling failed");
        if (!ready) continue;
        int client = accept4(sock, NULL, NULL, SOCK_CLOEXEC);
        if (client < 0) continue;
        struct timeval timeout = {.tv_sec = 1};
        if (setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof timeout) < 0 ||
            setsockopt(client, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof timeout) < 0) {
            close(client);
            continue;
        }
        char request[512] = {0}, header[256];
        ssize_t length = recv(client, request, sizeof request - 1, 0);
        if (length >= 22 && !strncmp(request, "GET /status HTTP/1.1\r\n", 22)) {
            int count = snprintf(header, sizeof header,
                "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %zu\r\nConnection: close\r\n\r\n", sizeof body - 1);
            (void)send(client, header, (size_t)count, MSG_NOSIGNAL);
            (void)send(client, body, sizeof body - 1, MSG_NOSIGNAL);
        } else (void)send(client, bad, sizeof bad - 1, MSG_NOSIGNAL);
        close(client);
    }
}

int main(void) {
    if (getpid() != 1) {
        dprintf(2, "Apollo init must only run as PID 1; refusing any setup\n");
        return 64;
    }
    umask(077);
    signal(SIGPIPE, SIG_IGN);
    directory("/dev");
    if (mount("tmpfs", "/dev", "tmpfs", MS_NOSUID | MS_NOEXEC, "mode=0755,size=1m") < 0)
        deny("RAM dev mount failed");
    if (mknod("/dev/console", S_IFCHR | 0600, makedev(5, 1)) < 0 ||
        mknod("/dev/null", S_IFCHR | 0666, makedev(1, 3)) < 0 ||
        mknod("/dev/zero", S_IFCHR | 0666, makedev(1, 5)) < 0 ||
        mknod("/dev/urandom", S_IFCHR | 0600, makedev(1, 9)) < 0) deny("RAM character devices failed");
    int console = open("/dev/console", O_RDWR | O_CLOEXEC);
    if (console >= 0) {
        for (int i = 0; i < 3; ++i) if (dup2(console, i) < 0) deny("console setup failed");
        if (console > 2) close(console);
    }
    dprintf(2, "Apollo: offline review init; device execution is not validated\n");
    directory("/proc"); directory("/sys"); directory("/config");
    if (mount("proc", "/proc", "proc", MS_RDONLY | MS_NODEV | MS_NOSUID | MS_NOEXEC, NULL) < 0 ||
        mount("sysfs", "/sys", "sysfs", MS_RDONLY | MS_NODEV | MS_NOSUID | MS_NOEXEC, NULL) < 0)
        deny("read-only proc/sys unavailable");
    if (!block_inventory_safe()) deny("persistent block devices exist");
    char interface[IFNAMSIZ];
    setup_ncm(interface);
    int sock = setup_network(interface);
    serve_status(sock);
    deny("unreachable PID 1 return");
}
