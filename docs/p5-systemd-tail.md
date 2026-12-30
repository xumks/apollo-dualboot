# Apollo P5 启动日志与兼容性试验

设备为 apollo，保留原始 LineageOS、Recovery 和 dtbo，沿用已经存在的 linux 分区。测试通过 Fastboot 在内存加载镜像。Linux 根分区会读写挂载、重放 ext4 日志、更新已有探针，未执行分区调整。诊断进程在 180 秒后 sync 并重启，无法保证系统服务干净关机，也无法在内核全局挂死时救援。此镜像不适合刷入。

## 证据

旧采集器取到的末条内核日志时间为 3030 微秒。新采集器先定位到内核日志末尾，然后跟踪 PID 1 和新消息。历史结论“systemd 没有执行”已被实机证据推翻。P6 镜像的 /usr/lib/systemd/system/default.target 指向 graphical.target。

| 轮次 | 启动镜像 SHA-256 前缀 | 观察 |
| --- | --- | --- |
| 1 | 5c40afee92ae | PID 1 已变为 /usr/lib/systemd/systemd，持续 do_wait |
| 2 | 52c7c98edd96 | 预挂载 proc、sysfs 和 devtmpfs 成功。systemd 无法判断三个挂载点，随后主动冻结 |
| 3 | f1eeac83a2b8 | statx 补丁消除上述错误，进入控制器初始化，固定 systemd-executor 返回 EINVAL，管理器创建失败 |
| 4 | b08b8afeed11 | faccessat2 正反权限自测通过，首次到达 graphical.target。创建执行器遇到 E2BIG，NCM 未上线 |
| 5 | a61db7a04e6f | 明确报告不支持 CLONE_INTO_CGROUP，持久根系统上 NCM 和专用 SSH 服务正常，systemd 仍处于 degraded |
| 6 | 5b95b6dd918e | 新挂载接口回移植和 sysfs 修复生效，27 个失败单元降为 0，`systemctl is-system-running` 为 running |

五次均已从 Linux 诊断记录确认看门狗触发，回到 LineageOS 后 boot、recovery、dtbo 和五项 vbmeta 的 SHA-256 均与原备份一致。记录见[运行摘要及失败单元](p5-observability.json)。这些散列未覆盖 Android 用户数据和 Linux 根分区。

## 第五轮实测和阻塞项

通过项目密钥从 USB 链路本地地址登录，核对内核 4.19.325-cip136-st20-perf-omarchy、读写根 /dev/apollo-root、apncm0、multi-user.target、graphical.target、apollo-usb-gadget.service 和 apollo-sshd.service。普通 sshd.service 失败，专用服务成功。可见 /dev/dri/card0、renderD128 和 /dev/kgsl-3d0。未启动图形会话。

共有 27 个失败单元，包含 dbus-broker、journald、networkd 及关联套接字。journald 等报告 CREDENTIALS 阶段挂载失败（ENOSYS），[上游实现](https://github.com/systemd/systemd/blob/v261/src/shared/mount-util.c)依赖 fsopen 等新挂载接口。udevd 的 ConditionPathIsReadWrite=/sys 未满足，实际 sysfs 为只读。不能据此把所有单元失败归结为一个原因。当前不宜关闭凭据隔离、忽略失败或替换 Android 引导。应首先解决挂载接口兼容性，复核 sysfs 写入范围，验证设备管理和 D-Bus，完成干净关机测试。

第五轮的 [ARM64 补丁](../kernel/p5-spawn.patch)仅将带有 CLONE_INTO_CGROUP 的 88 字节请求在旧接口报告 E2BIG 时明确拒绝为 EOPNOTSUPP，交由 [systemd 的兼容分支](https://github.com/systemd/systemd/blob/v261/src/basic/process-util.c)处理。本机未实现该原子操作。诊断脚本和内核仅临时生效。

### 第五轮离线构建

在已配置工具链和原项目缓存的 WSL 运行 `python3 kernel/build_p5_statx.py --spawn`。随后在项目目录运行以下命令，clang 使用 Android NDK 28.2.13676358 的 Windows 版本。

```powershell
python scripts/prepare_persistent_initramfs.py --clang $clang --kernel-config artifacts/kernel-persistent/final.config --define APOLLO_STAGE_LOG --define APOLLO_P5_ACCESS --define APOLLO_P5_LINK --output-name persistent-p5-spawn
python boot/build_persistent.py --output-name persistent-boot-tail5 --p5-tail --p5-spawn
python -m unittest discover -s tests
```

## 第六轮：挂载接口兼容、udev、D-Bus 和失败单元

### 根因

- systemd 261 的 `fsmount_credentials_fs()` 在 root 场景没有 ENOSYS 回退：内核缺少 `fsopen/fsconfig/fsmount/move_mount`，任何带 `ImportCredential=` 的单元都会在 CREDENTIALS 阶段失败，这正是 27 个失败单元的主因。
- initramfs 早期把 sysfs 以只读挂载。sysfs 全系统只有一个 superblock，只读标志会延续到交接后的 `/sys`，于是 udevd 的 `ConditionPathIsReadWrite=/sys` 永不满足，systemd-sysctl 等写入内核参数的单元也失败。
- 本机 sys_call_table 由 `asm-generic/unistd.h` 生成，但 4.19 的 fs_context 已存在（含 shmem/ramfs 的 `init_fs_context`），只缺系统调用层和 mount-fd 生命周期。
- 网络、时间同步和用户数据库单元使用 `ProtectProc=invisible`。systemd 261 以 `hidepid=invisible` 挂载 procfs，4.19 只接受 `hidepid=%u`，命名空间初始化以 226 退出。

### 修改

- [内核补丁生成脚本](../kernel/build_p5_mountapi.py) 先应用已验证的 [p5-spawn.patch](../kernel/p5-spawn.patch)，再生成 [p5-mountapi.patch](../kernel/p5-mountapi.patch)：新增 428-432 号 `open_tree/move_mount/fsopen/fsconfig/fsmount`，回移植 mount-fd 的匿名挂载命名空间、`FMODE_NEED_UNMOUNT`、`fsmount` 后重配置（tmpfs 只读凭据卷），并让 procfs 接受 `hidepid=invisible` 和 `hidepid=noaccess`。
- [persistent.c](../initramfs/persistent.c) 的临时 `/proc`、`/sys` 改为读写挂载，只保留 nosuid/nodev/noexec。
- 根系统中 `sshd.service` 与专用 `apollo-sshd.service` 争用 22 端口，已 mask 前者。

### 实测

使用 `persistent-boot-mountapi-diag`（SHA-256 前缀 5b95b6dd918e）经 Fastboot 内存启动，NCM 正常，USB 链路本地地址可登录。结果：

- `systemctl is-system-running`：running；`systemctl --failed`：0 个。
- journald、udevd、dbus-broker、logind、networkd、timesyncd、userdbd 均为 active。
- `/sys`、`/proc` 为 rw；`/proc/self/mountinfo` 可见 `ramfs` 凭据卷，证明新挂载接口路径实际生效。
- `systemd-run -p ProtectProc=invisible` 退出码 0。
- `/dev/dri/card0`、`renderD128`、`/dev/input/event0-5` 均存在。根系统仅 165 个包，尚未安装 mesa/Wayland/Hyprland。

设备仍在 LineageOS 与 linux 分区双状态，未执行任何分区写入或刷入。下一阶段：离线或经 NAT 安装 Omarchy/Hyprland 图形栈并验证会话，然后设计并验证开机双系统菜单，最后才讨论刷入。

## 第七轮：udev 的 utimensat EINVAL

### 根因

回读第六轮那一次启动的探针（`mountapi-3`）后发现：`systemctl --failed` 为 0 并不代表设备管理正常。内核日志里 systemd-udevd 连续报 `Failed to touch /run/udev/queue: Invalid argument`，另有 `video32/video33: Failed to process device, ignoring: Invalid argument`。

- systemd 261 的 `touch()` 先用 `O_PATH` 打开目标，再调用 `futimens_opath()`，即 `utimensat(fd, "", ts, AT_EMPTY_PATH)`。`AT_EMPTY_PATH` 对 utimensat 的支持是 Linux 5.8 才加入的。
- 本树 `fs/utimes.c` 的 `do_utimes()` 只接受 `AT_SYMLINK_NOFOLLOW`，其他标志一律 `-EINVAL`，于是 udev 的队列标记、事件队列和规则处理全部以 EINVAL 失败。
- 同一棵树的 `do_fchownat()` 早已支持 `AT_EMPTY_PATH`，因此只有 utimensat 这一处缺口。

### 修改

[内核补丁生成脚本](../kernel/build_p5_mountapi.py) 增加对 `fs/utimes.c` 的编辑（原始 SHA-256 `fea198d8…`）：按 5.8 行为在标志位中允许 `AT_EMPTY_PATH`，并在路径查找时置 `LOOKUP_EMPTY`；`filename == NULL` 的分支继续拒绝该标志。改动并入 [p5-mountapi.patch](../kernel/p5-mountapi.patch)，其 SHA-256 前缀为 `57655832`。

### 实测

`persistent-boot-mountapi-diag2` 的 root 镜像（SHA-256 前缀 `5cef75ef`，内核前缀 `9af9f43a`）经 Fastboot 内存启动，180 秒看门狗自动回到 LineageOS，未写任何分区。

- `systemctl is-system-running`：running；`systemctl --failed`：0 个；udevd、journald、dbus-broker、logind、networkd、timesyncd、userdbd 均 active。
- `touch /run/udev/queue` 退出码 0；`journalctl -b` 中 `Failed to touch /run/udev/queue` 与 `Failed to process device` 计数均为 0，上一轮同一位置有 32 行。
- `udevadm settle` 为 0，`udevadm trigger --subsystem-match=drm` 后再 settle 仍为 0；`/run/udev/data` 有 1110 项，`/dev/dri/card0` 与 `renderD128` 分属 video、render 组。
- 需要说明：手工执行 `touch /run/udev/queue` 会留下一个 0 字节标记文件，udev 不会主动删除它，第一次 `udevadm settle` 因此超时；删除该标记后立刻返回 0，属测试自身干扰。
- 启动探针（`mountapi-4`）显示 systemd 从 T3 到 T140 一直停在 `do_epoll_wait`，八项备份散列与原始一致。

设备已回到 Android。下一阶段仍是图形栈与开机菜单，刷入继续暂停。

## 实验实现

- [内核补丁生成脚本](../kernel/build_p5_statx.py)核对原始源文件 SHA-256，复用已审计配置，单独保存实验镜像，并在 finally 中恢复缓存源文件。使用同一 WSL 构建缓存时不要并行编译。
- [statx 补丁](../kernel/p5-statx.patch)在持有 path 引用时检查真实挂载根，将挂载 ID 写至 ABI 偏移 0x90，并编译期断言结构大小和字段偏移。没有实现唯一挂载 ID。
- [组合补丁](../kernel/p5-access.patch)还在 ARM64 439 号调用位置接入 faccessat2。保留原路径访问检查，增加空路径、符号链接及有效身份标志。仅供临时验证，未完成通用系统调用兼容性测试。
- [诊断 init](../initramfs/persistent.c)在进入 systemd 前用执行器和 os-release 测试允许及拒绝两种结果。临时绑定修订版 NCM 服务脚本，避免重复创建 configfs 已有父目录。只在本次内存启动中生效。
- [回读脚本](../scripts/read_p5_probes.py)检查设备、分区、ext4 UUID 和八项备份散列，二进制保存固定块。原始记录位于本机 artifacts/p5-evidence，避免公开设备私有信息。

内核 4.19 低于 [systemd 261 的最低支持版本](https://github.com/systemd/systemd/blob/v261/README#L54)。排查依据包括 [挂载点判断](https://github.com/systemd/systemd/blob/v261/src/basic/mountpoint-util.c)、[执行器查找](https://github.com/systemd/systemd/blob/v261/src/basic/path-util.c) 和 [access_fd](https://github.com/systemd/systemd/blob/v261/src/basic/fs-util.c)。

## 桌面和菜单

当前根镜像没有 Wayland 会话。[Arch Linux ARM 的 Hyprland 包](https://archlinuxarm.org/packages/aarch64/hyprland)可供后续评估。G4 通过的是自制 Wayland 合成器，未验证 Hyprland 使用的图形栈、会话管理或完整 Omarchy。

[菜单原型](../initramfs/chooser.h)只实现 XRGB8888 绘制和选择逻辑。音量上选 LineageOS，音量下选 Omarchy，电源键确认。忽略前 500 毫秒和长按重复，8 秒超时或 Linux 未就绪时选择 LineageOS。[离线测试](../tests/chooser_test.c)覆盖按键、回退及行间填充。未接入真机启动链，现有内核未启用 KEXEC，未验证任一实际交接。

## 第八轮：图形栈实机安装与 Wayland 桌面

### 通道：NCM + SSH 反向转发

设备侧只有 IPv6 链路本地地址，主机不在管理员权限下，无法启用 ICS。改为在主机启动一个只监听 `127.0.0.1:3128` 的 HTTP/CONNECT 代理，再用 `ssh -N -R 3128:127.0.0.1:3128` 把该端口映射到设备回环；设备内 `http_proxy`/`https_proxy` 指向 `127.0.0.1:3128` 即可访问外网。注意 `ssh -6` 会把端口转发目标也强制解析为 IPv6，`127.0.0.1` 会得到 "unknown host"，因此隧道连接不能带 `-6`。

pacman 7 在这套内核上还需要两处调整：Landlock 需要 5.13，`[options]` 里加 `DisableSandboxFilesystem`/`DisableSandboxSyscalls` 并注释 `DownloadUser`；密钥环用 `pacman-key --init` 与 `pacman-key --populate archlinuxarm` 建立。

### 启动链路的两处修复

1. **NCM gadget 的 configfs 竞态**。生产镜像（无诊断 defconfig）第一次启动时 `usb-gadget` 脚本在 `mkdir $G/strings/0x409` 处以 ENOENT 失败，结果是 systemd 已经 running、根分区已挂载，但整机没有任何带外通道，只能长按电源。回读 `/apollo/gadget.bin` 得到该 trace。[NCM 服务脚本](../scripts/build-rootfs-image.sh) 因此改为 `mkdir -p`、整段绑定最多重试 4 次、每步记录 errno，并直接写入固定链路本地地址 `fe80::a11:0:0:2/64`；[initramfs](../initramfs/persistent.c) 的 `APOLLO_P5_ACCESS` 不再要求同时开启 `APOLLO_STAGE_LOG`，由 initramfs 把该脚本 bind 覆盖到根分区同名文件，磁盘上的旧副本不会再决定通道死活。
2. **OpenSSH 10.6 的 ML-DSA 主机密钥**。受控升级后 sshd 每个连接都被重置，journal 里是 `parse_hostkeys: parse pubkey: unexpected internal error`：新版 `ssh-keygen -A` 会生成 `ssh_host_mldsa44_ed25519_key`，而 `sshd-session` 解析它失败。处理方式是删除该密钥、在 `sshd_config.d/10-apollo.conf` 固定 `HostKey` 白名单，并把单元里的 `ssh-keygen -A` 换成只生成 ed25519/ecdsa/rsa 的 `/usr/local/lib/apollo/sshd-keys`。

### 受控升级的实际结果

`sed` 插入 `IgnorePkg` 前用 `grep -q IgnorePkg` 判断，命中了配置文件里的注释行，忽略列表实际没有写入，因此 `pacman -Syu` 升级了全部 98 个包：systemd 261.2→263、openssh 10.4→10.6、openssl 3.6→4.1、glibc 2.43。实测 systemd 263 在这套 4.19 内核上仍为 `running`、失败单元 0 个，持久启动未受影响；但这属于计划外变更，后续若要复现应显式固定 `IgnorePkg`。

### 已经跑通的图形路径

- Mesa 26.3.3 的 GBM/DRM/EGL 可用，`MESA_LOADER_DRIVER_OVERRIDE=kms_swrast` 走 llvmpipe 软件渲染；`glmark2-es2-drm` 在 1080×2400 全省上下 29–66 FPS（`use-vbo`、`texture`、`shading`、`effect2d` 场景）。
- seatd 原先以 226/NAMESPACE 退出（`ProtectProc=invisible` 在 4.19 上不成立），加了 drop-in 关闭该命名空间项后 `active`，`/run/seatd.sock` 就绪。
- wlroots 合成器能驱动真实面板：`cage -d` 日志为 `connector DSI-1: Modesetting with 1080x2400 @ 55.762 Hz`；页面截图已归档在 `artifacts/p5-evidence/desktop-cage/cage-foot-dsi1.png`（foot 终端满屏，1080×2400）。

### Hyprland 的阻塞点

Hyprland 0.57.2（Aquamarine 0.16.0）已安装并能进入事件循环，但 Aquamarine 组装的 atomic 请求全部被这套 SDE 驱动以 EINVAL 拒绝（`atomic drm request: failed to commit: Invalid argument, flags: ATOMIC_ALLOW_MODESET ATOMIC_TEST_ONLY`），显示器尺寸最终为 0，`Monitor::CMonitorResources::initFB` 里的 `Render::IFramebuffer::alloc` 断言 `w>0 && h>0` 失败并 SIGABRT。已经排除的因素：

- **连接器不是问题**。Aquamarine 日志里 `Connecting connector DSI-1, CRTC ID 129` 与 `Dumb modes: 4` 都正常，它确实接管了真实面板；`Virtual-1` 只是 writeback 连接器，禁用后崩溃点不变。
- **启动画面占用的 CRTC 也不是唯一原因**。用 libdrm 的 `drmModeSetCrtc(fd, 129, 0, …)` 把启动画面关闭、encoder 28 的 crtc 归零后，提交仍然 EINVAL；Auto 选择的 CRTC 由 129 变为空闲后结果不变。
- **提交参数开关无效**。`AQ_NO_MODIFIERS=1`、`AQ_NO_KMS_REQUIREMENT=1`、`AQ_NO_ATOMIC=1`（legacy 路径）分别与组合尝试，都在同一处断言退出。
- 对照实验说明差异在 Aquamarine：同一内核、同一面板、同一 llvmpipe/kms_swrast 下，wlroots 的 `cage -d` 能成功 `Modesetting DSI-1 with 1080x2400 @ 55.762 Hz` 并出画面（截图见上）。

因此下一步只有一条路：在设备上构建 Aquamarine 并从源码给 atomic 请求加插桩（列出每个 property 的 id/value 与内核返回位置），定位是哪一个属性或平面组合被 SDE 拒绝，再决定是补丁还是退回 wlroots 会话。设备侧可用 `systemd-run --uid=1001` 托管会话，`/usr/bin/Hyprland`、`hyprctl`、`grim`、`modetest`、python3+libdrm(ctypes) 都已就位；Hyprland 0.57 已改为 Lua 配置（`~/.config/hypr/hyprland.lua`），旧 `hyprland.conf` 不再被读取。

### 插桩构建与真正的根因

按上面的路子装好 `base-devel`、`cmake`、`hyprwayland-scanner` 后，把 Aquamarine 0.16.0 源码放到 `/root/aq`，在 `CDRMAtomicRequest::add()` 里记录每个属性、在 `commit()` 失败时把属性名与值 dump 到 `/tmp/apollo-aq-dump.log`。dump 直接给出了答案：

- 被拒请求里同时包含 **connector 49 / CRTC 184 / plane 80**（`CRTC_W 4096`、`CRTC_H 2160`、`MODE_ID` 指向 4096×2160），以及 DSI-1 的 `CRTC 129`。也就是说 Aquamarine 把 SDE 的 writeback 连接器当成普通输出在配置。
- 该连接器在 msm 驱动里注册的类型是 **`DRM_MODE_CONNECTOR_VIRTUAL`**（名字 `Virtual-1`），不是上游常见的 `WRITEBACK`，所以只过滤 `WRITEBACK` 不够。
- 内核侧 `link-status` 之类属性都正常，唯独这条 writeback 管线无法 modeset，整条 atomic 请求因此 EINVAL；Hyprland 的显示器尺寸停在 0，才会在 `IFramebuffer::alloc` 断言。

改法是在 `CDRMBackend::scanConnectors()` 里跳过 `VIRTUAL`/`WRITEBACK` 类型连接器，重新编译后把新库装到 `/usr/lib/libaquamarine.so.0.16.0`（原库备份为 `.orig`）。结果：

- `apollo-hypr.service` 保持 `active`，dump 文件里**被拒请求为 0**；
- `hyprctl monitors` 输出 `Monitor DSI-1 … 1080x2400@55.76200 at 0x0`，`physical size 70x154`；
- `grim -o DSI-1` 成功抓图，画面是 Hyprland 桌面加一个 foot 终端窗口，见 `artifacts/p5-evidence/desktop-cage/hyprland-dsi1-foot.png` 与 `hyprland-dsi1-empty.png`。

剩余问题换成了性能而非兼容性：llvmpipe 在 1080×2400 上渲染太慢，Hyprland 自带的渲染看门狗会弹出 emergency 覆盖层（截图顶部红条）。下一步可以降分辨率/刷新率、调大看门狗阈值，或评估 Turnip（`kgsl_dri.so` 已在 Mesa 里，但要走 Vulkan 才能用上 GPU）。

设备侧新增文件：`/etc/pacman.conf`（沙箱与忽略项）、`/etc/ssh/sshd_config.d/10-apollo.conf`、`/etc/systemd/system/apollo-sshd.service`、`/usr/local/lib/apollo/sshd-keys`、`/etc/systemd/system/seatd.service.d/apollo.conf`；软件包 mesa、mesa-demos、glmark2、seatd、cage、foot、grim、hyprland、xdg-desktop-portal-hyprland、curl、git 等。全部改动只在 linux 分区与运行期，未刷写 boot/recovery/dtbo，未改分区表。125 项 Python 测试通过。

下一步二选一：继续为 Aquamarine 打补丁让 Hyprland 认到 DSI-1，或先用 wlroots 会话（sway/cage）承载 Omarchy 风格配置并在文档中标注差异；两条路都需要先完成开机菜单与 KEXEC 验证，才谈刷入。

## 第九轮：桌面稳定化、KEXEC 与开机双系统菜单

### 顶部红条的真正来源

上一轮把顶部红条归因于“渲染看门狗”。本轮逐项验证后确认：红条是 **配置错误覆盖层**，因为 `hyprland.lua` 里 `hl.monitor({ output = "Virtual-1", mode = "disable" })` 用了不存在的字段值，Hyprland 报 `hl.monitor: error applying field 'mode'` 并在顶部画出 “Your config has errors”。正确写法是 `disabled = true`。修掉后 `reserved` 由 `0 29 0 0` 变为 `0 0 0 0`，截图不再有红条。

同一轮还确认了两件与性能无关的事：

- 1080×2400 下 llvmpipe 并不慢：`glmark2-es2-drm` 各场景 62–66 FPS，终端与状态栏渲染流畅。
- `MESA_LOADER_DRIVER_OVERRIDE=kgsl` 无效，EGL 仍回退到 llvmpipe；Mesa 26.3.3 在这套 4.19 msm 内核上没有可用的硬件 GL 路径，Turnip 需要 Vulkan，暂不启用。

### 持久会话与桌面

`apollo-hypr.service` 从 `systemd-run` 临时单元改为持久系统单元：`User=apollo`、`XDG_RUNTIME_DIR=/run/user/1001`、`LIBSEAT_BACKEND=seatd`、`MESA_LOADER_DRIVER_OVERRIDE=kms_swrast`、`AQ_NO_MODIFIERS=1`、`LANG=C.UTF-8`，`ExecStartPre` 先创建运行时目录再用 `/usr/local/lib/apollo/drm_disable_crtc.py 129` 释放启动画面占用的 CRTC。连续两次 `systemctl restart` 均为 `active`，`hyprctl monitors` 稳定输出 `1080x2400@55.76200`，`scale=2`。

桌面层补了 waybar、hyprpaper、mako（Omarchy 风格的最小组合）：状态栏显示工作区、时钟、电量、网络与 CPU，壁纸 `wall0.png`，`SUPER+Q/C/V/F/M` 与工作区 1–5 绑定。截图见 `artifacts/p5-evidence/desktop-hypr/`。mako 在当前会话里未常驻，属已知小问题，不影响会话。

### KEXEC

> 本节结论已被第十轮推翻：当时 Fastboot 内存启动、boot 分区仍是 Android，`kexec -e` 之后的“回到 LineageOS”实际是看门狗复位后从 boot 分区正常启动 Android。刷入菜单镜像后才暴露 kexec 挂死。

内核片段加入 `CONFIG_KEXEC=y`（`kernel/configs/persistent-fragment.config`），并把 `prepare_persistent.py` 的 `FORBIDDEN_ENABLED` 清空、`ALLOWED_CHANGES` 增加 `CONFIG_KEXEC`、`DERIVED_CHANGES` 增加 `CONFIG_KEXEC_CORE`/`CONFIG_CRASH_CORE`；`scripts/persistent_ramfs.py` 的 `FORBIDDEN` 同步清空。

首次编译暴露了 vendor 树里的历史冲突：`arch/arm64/mm/proc.S` 定义两参数 `cpu_soft_restart()`（`proc-fns.h` 声明），而 `arch/arm64/kernel/cpu-reset.h` 提供四参数同名 static inline，`machine_kexec.c` 按四参数调用。KEXEC 关闭时两者都不参与编译，所以从未暴露。处理方式是把 inline 重命名为 `apollo_cpu_soft_restart()` 并改调用点，vendor 的两参数符号保持原样；改动并入 [p5-mountapi.patch](../kernel/p5-mountapi.patch)。

新内核 `67331223…`（`CONFIG_KEXEC=y`）经 Fastboot 内存启动后：

- `kexec -l /boot/android/kernel --initrd=… --dtb=… --command-line=…` 返回 0（`/proc/kcore` 缺失只导致 VA_BITS 警告）。
- `kexec -e` 后整机进入 LineageOS，`sys.boot_completed=1`、内核变为 `4.19.325-cip136-st20-perf-g6b34d2476532`。
- 载荷来自已验证备份 `backups/20261228T032658Z/boot.img`：[提取脚本](../scripts/prepare_kexec_payload.py) 写出 53,467,160 字节原始 ARM64 Image、1,317,517 字节 ramdisk 与原始 cmdline；DTB 用运行中的 `/sys/firmware/fdt`（单棵树，备份里的 boot.img dtb 段是 3 棵的 bundle，不能直接喂给 kexec）。

### 开机菜单

[apollo-menu.c](../menu/apollo-menu.c) 复用 [chooser.h](../initramfs/chooser.h) 的绘制与选择逻辑，通过 libdrm 申请 1080×2400 XRGB8888 dumb buffer 并 `drmModeSetCrtc` 上屏，evdev 读取并 `EVIOCGRAB` 抓取带音量键的输入设备，8 秒超时默认 LineageOS：选中 LineageOS 就 `kexec -l` + `kexec -e`，选中 Omarchy 直接退出让 `graphical.target` 继续启动 Hyprland；kexec 失败时记录到 `/boot/apollo-menu.log` 并退回 Omarchy，避免刷入后陷入重启循环。

`apollo-menu.service` 使用 `ConditionKernelCommandLine=apollo.mode=root`，只在持久根模式出现，rescue 镜像不受影响；`/etc/apollo/menu.env` 保存 `APOLLO_MENU_TIMEOUT=8000`。

验证结果：

- **绘制**：`APOLLO_MENU_CAPTURE` 抓到的整帧与面板一致（`artifacts/p5-evidence/menu/menu-first-frame.png`），LINEAGEOS 高亮、OMARCHY 次行、底部进度条，颜色为深蓝底 + 薄荷绿。
- **按键**：在 `/dev/uinput` 建虚拟键盘（必须先建、后启动选择器，否则 logind 会收到电源键），音量下 + 电源得到 `menu: omarchy selected` 并正常退出；音量上 + 电源得到 `menu: lineage selected` 并 kexec 回 LineageOS。
- **开机默认路径**：菜单服务在真实启动中运行，日志为 `menu: start` → `menu: inputs=2` → `menu: lineage selected` → `lineage: image loaded, executing`，随后整机进入 Android。
- **回归**：全程未写任何分区，`scripts/read_p5_probes.py p6-menu-verified` 输出 “All eight protected hashes match”（boot、recovery、dtbo 与五项 vbmeta）。

### 事故与防护

虚拟按键测试第一次执行时先启动选择器、后建虚拟键盘，选择器没有抓到这个设备，systemd-logind 收到 `KEY_POWER` 直接关机，设备一度无 adb/NCM 响应，长按电源后回到 Android，未造成分区改动。此后加入两点：测试脚本先建虚拟设备再启动选择器；`/etc/systemd/logind.conf.d/apollo.conf` 设 `HandlePowerKey=ignore`（电源键交给菜单与桌面，而不是 logind）。

### 固化

[build-rootfs-image.sh](../scripts/build-rootfs-image.sh) 新增 `desktop and boot menu layer` 段：pacman 沙箱与 DownloadUser、sshd 主机密钥白名单、seatd drop-in、logind 电源键、CRTC 释放脚本、`apollo-hypr.service`、Hyprland/waybar/hyprpaper/mako 配置、`apollo-menu.service` 与 `menu.env`，并支持 `--menu-binary` 与 `--android-boot` 两个 provision 输入（后者在第十轮由 kexec 载荷改为原厂 boot 镜像）。选择器在设备上用 [menu/build.sh](../menu/build.sh) 编译（依赖设备上的 libdrm）。

设备侧新增：`/usr/local/bin/apollo-menu`、`/etc/systemd/system/apollo-menu.service`、`/etc/apollo/menu.env`、`/etc/systemd/logind.conf.d/apollo.conf`、`/boot/android/boot.img`、`/boot/menu-boot.img`，以及 Android 侧的 `/data/apollo/{omarchy-boot.img,to-omarchy.sh}`。软件包新增 kexec-tools、waybar、hyprpaper、mako。

下一步只剩刷入本身：`boot` 分区刷入菜单镜像，`recovery`/`dtbo`/`vbmeta*` 不动，原 `boot` 备份可随时回刷。该步骤需要单独确认，尚未执行。

## 第十轮：刷入、kexec 失效与四选项菜单

### 刷入后 kexec 暴露真实状态

`fastboot flash boot` 写入菜单镜像后，第一次冷启动停在菜单，超时选择 LineageOS 后黑屏、无 adb、无 SSH。长按电源回到菜单，再次超时又重复。`/boot/apollo-menu.log` 里连续出现十次 `menu: start` → `lineage selected` → `image loaded, executing`，说明每次都在 `kexec -e` 后整机复位，从 boot 分区重新进入 Linux，形成循环。

由此确认第九轮“kexec 成功”的判断错误：那时 boot 分区还是 Android，任何复位都会回到 Android，与 kexec 成功无法区分。

进一步实验：

- **同内核自检**。把本内核的 `Image` 与 initramfs 放到 `/boot`，`kexec -l` 时在命令行加 `apollo.kexectest=1` 作为标记，`kexec -e` 后重新登录检查 `/proc/cmdline`。标记不存在，说明控制流没有进入新内核，复位来自 `machine_kexec()` 之后或硬件看门狗。
- **根因方向**。这棵树是 4.19，`arch/arm64/kernel/relocate_kernel.S` 在跳转前把 `x0` 清零，`machine_kexec.c` 也没有 `kimage->arch.dtb`；arm64 早期 kexec 只为 ACPI 服务器设计，设备树系统拿不到 DTB。按 5.4 的做法补了“扫描 FDT 段、经 `x19` 保存 DTB、跳转前写入 `x0`”仍然黑屏复位（补丁在 [p5-mountapi.patch](../kernel/p5-mountapi.patch)），说明还有别的 vendor 相关差异。没有串口、没有 pstore 落地、msm_watchdog 会在挂死约 30 秒后复位，继续深挖的代价与收益不成比例。

### 改为镜像交换

菜单不再依赖 kexec，改成“写 boot 分区 + 重启”，完全走官方引导路径：

| 选项 | 行为 |
| --- | --- |
| LINEAGEOS | 把 `/boot/android/boot.img`（原厂 boot 分区完整 128 MiB 备份）写回 `boot` 分区，逐块读回比对，成功后重启 |
| OMARCHY | 直接退出，`graphical.target` 继续启动 Hyprland |
| FASTBOOT | 向 misc 分区写 `boot-fastboot` 并重启 |
| RECOVERY | 向 misc 分区写 `boot-recovery` 并重启 |

细节与实测：

- misc 命令只有 `boot-fastboot` 生效；`bootonce-bootloader` 被这套 ABL 忽略（写入成功、重启仍进 Linux）。`boot-recovery` 生效，重启后进入 LineageOS Recovery。
- 写 boot 分区用 `O_RDWR|O_SYNC`，写完整块设备后 `fsync`，再逐块读回 `memcmp`。第一次实现用 `O_WRONLY` 打开导致读回 `EBADF`，写本身是完整的（分区散列与 `3a4f3bd7…` 的原厂值一致）。
- 默认项改为 OMARCHY，8 秒超时也落到 OMARCHY。镜像交换下“默认 LineageOS”意味着每次开机都重写 boot、菜单随即消失，不可接受。
- 从 Android 回到菜单由 `/data/apollo/to-omarchy.sh` 完成：把 `/data/apollo/omarchy-boot.img` 写回 boot 分区并重启。该镜像放在 data 分区，因为 Android 读不到 ext4 的 linux 分区。菜单镜像同时保留在 linux 分区 `/boot/menu-boot.img` 便于回滚。
- 每次切换会重写 boot 分区（约 56 MiB），这是无 kexec 方案的固有代价；LineageOS 做 OTA 后需要重新把新的 boot 备份放到 `/boot/android/boot.img`。

### 菜单交互

[chooser.h](../initramfs/chooser.h) 扩到四项：音量下/上加一循环移动，电源键确认，触摸屏点按对应行即选中并确认（协议 B，单指，按 `ABS_MT_POSITION_Y` 的量程换算到面板 2400 像素）。默认高亮 OMARCHY，8 秒进度条走完即选 OMARCHY。`menu/apollo-menu.c` 负责 DRM 绘制、evdev 抓取（同时抓音量键设备与触摸屏）、动作执行与 `/boot/apollo-menu.log` 记录。

### 验证矩阵

| 场景 | 证据 |
| --- | --- |
| 四行菜单绘制 | `artifacts/p5-evidence/menu/menu-four-choices.png`（LINEAGEOS / OMARCHY / FASTBOOT / RECOVERY，OMARCHY 高亮） |
| 音量键选择 | 虚拟键盘 1 次音量下 + 电源，日志 `fastboot: rebooting into the bootloader` |
| 触摸选择 | 虚拟多点触控点按第 2/3 行，日志 `menu: tap on 2`、`menu: tap on 3` |
| FASTBOOT | 点按后 `fastboot devices` 出现 `a704b5e6` |
| RECOVERY | 点按后进入 LineageOS Recovery 界面（adb 显示未授权设备） |
| LINEAGEOS | 写回原厂 boot 后重启，LineageOS 正常启动，`sys.boot_completed=1` |
| OMARCHY | 超时与按键两条路径都进入 Hyprland，`systemctl is-active apollo-hypr` 为 active |
| 从 Android 回到菜单 | 运行 `/data/apollo/to-omarchy.sh` 后重启，菜单出现并超时进入 Omarchy |

回归：`tests/chooser_test.c` 覆盖四选项移动、确认、超时、时钟回退与行命中；125 个 Python 测试通过。

### 当前设备状态

`boot` 分区为菜单镜像（`b30d784c…`），`recovery`、`dtbo`、`vbmeta*` 未改动，Linux 根分区为持久系统。回退方式：`fastboot flash boot backups/20261228T032658Z/boot.img`（或在 Linux 内 `dd` 同一文件到 `/dev/disk/by-partlabel/boot`），随后设备恢复为纯 LineageOS。

## 第十一轮：OTA/Magisk 后的菜单恢复与镜像备份

### 现场问题

第十二轮刷入后，设备上又出现了 LineageOS 的 OTA 与 Magisk 31.1。两者的共同点是都会重写 `boot` 分区，而菜单镜像只存在于 ext4 的 `/boot/menu-boot.img` 和 `/data/apollo/omarchy-boot.img`，于是菜单消失。旧脚本 `to-omarchy.sh` 只把菜单镜像写回 `boot`，不会保存被覆盖的 LineageOS 镜像，结果菜单虽然回来了，`LINEAGEOS` 项写回的仍是 12 月 28 日的旧 boot：

- 备份 `backups/20261228T032658Z/boot.img` 的 kernel 53,467,160 / ramdisk 1,317,517；
- 现场 `boot` 分区里的镜像 kernel 53,497,880 / ramdisk 3,432,410（OTA 后的内核 + Magisk 加大的 ramdisk），两者不是同一份。

因此这一轮要解决的不只是“把菜单写回去”，而是“写回菜单的同时，把当前这份 LineageOS boot 变成菜单链式启动的目标”。

### 备份

`backups/20261231T-dual-boot/`（被 `.gitignore` 排除，只留在本地）保存了刷入前的现场：

| 文件 | 大小 | sha256 |
| --- | --- | --- |
| `boot-menu.img` | 134,217,728 | `43bf257c…da55fbf`（菜单恢复并实际启动成功后抓取的整分区转储；镜像本体 55,832,576 字节 / `b30d784c…`，尾部是旧镜像残留） |
| `boot-lineage-original.img` | 134,217,728 | `3a4f3bd7…1f0fceb`（12 月 28 日的原厂 boot） |
| `recovery.img` | 134,217,728 | `4c764efb…dcb9359` |
| `dtbo.img` | 33,554,432 | `d9e1db27…7914843a1` |
| `manifest.json` | – | 镜像角色、分区表、当时的 LineageOS/Magisk 版本 |

`recovery` 与 `dtbo` 只做只读转储，没有任何写入。

### 机制：Android 挂载 ext4 反向同步

`/data` 是 FBE，Linux 侧读不到；但反方向可行：LineageOS 内核带 ext4，`mount -t ext4 -o rw /dev/block/by-name/linux /mnt/apollo` 实测成功。于是恢复工具在 Android 里一次完成两件事：

1. 把 `boot` 分区当前的镜像（OTA 后的、Magisk 修补过的、都算）转储到 `/data/adb/apollo/lineage-boot.img`，哈希自校验；
2. 挂载 linux 分区，把它写到 `<linux>/boot/android/boot.img`——这正是菜单 `LINEAGEOS` 项会写回 `boot` 的镜像；
3. 再把菜单镜像写入 `boot`，`cmp -n` 只比较镜像长度内的字节（分区尾部本来就有旧镜像残留），不一致就把步骤 1 的镜像写回去并报错；
4. 重启。

### 三个工具

- [tools/android/apollo-boot-menu.sh](../tools/android/apollo-boot-menu.sh)：Android 端一键恢复。`--status` 只读报告；`--stash-only` 只保存当前 boot；`--no-reboot` 写完不重启；`--menu/--expect/--force` 覆盖镜像与期望哈希。默认菜单哈希固定在脚本里（`b30d784c…`），不匹配就拒绝写入。
- [tools/apollo-menu-install.sh](../tools/apollo-menu-install.sh)：Linux 端安装器，写 `/boot/menu-boot.img` 并用 `cmp -n` 读回验证，成功后更新同名 `.sha256` 旁注文件。用于重编内核或 initramfs 之后。
- [tools/restore-menu-fastboot.sh](../tools/restore-menu-fastboot.sh)：fastboot 急救，默认取 `backups/*/boot-menu.img` 里最新的一个，校验 `.sha256` 后只 `flash boot` 再重启。WSL 下会自动改用 `fastboot.exe`。

`to-omarchy.sh` 保留为兼容包装，内部转调新工具；`build-rootfs-image.sh` 会把两个 Android 脚本放进 `/boot/android/`，方便新装系统时复制到 `/data`。

### 校验

| 场景 | 证据 |
| --- | --- |
| 模拟 OTA/Magisk 改写 boot | 在分区 100 MiB 偏移处写一个字节，boot 哈希从 `3a4f3bd7…` 变成 `26e419ed…`，Android 仍能正常启动 |
| 一键恢复 | 工具输出 `menu image b30d784c…` → `stashing current boot` → `lineage image updated in /boot/android/boot.img` → `menu installed and verified` → 重启后菜单出现，日志 `menu: inputs=3 keys=2 touch=1` / `omarchy: continuing to the desktop` |
| 链式启动的是新镜像 | 恢复后 `/boot/android/boot.img` 的哈希等于被 stash 的 `26e419ed…`；从菜单选 `LINEAGEOS` 后设备进入 LineageOS（adb 在线），证明写回的就是新 boot |
| 幂等 | `boot` 已是菜单镜像时工具报 `menu already installed in the boot partition; nothing to restore` 并退出 |
| Linux 端安装器 | 真实分区上写入 + `cmp -n` 读回通过，`.sha256` 旁注更新 |
| fastboot 端 | 哈希校验、镜像选择与设备检测路径验证；当次设备不在 fastboot，`flash boot` 分支沿用此前已验证的同一条 fastboot 流程 |

### 顺带修掉的两个菜单隐患

1. **输入枚举竞争**：开机时 udev 尚未就绪，菜单只看到 3 个设备（缺 `qpnp_pon` 电源键或触摸），日志在 `inputs=4` 与 `inputs=3` 之间抖动。现改为等待 `keys>=2 && touches>=1`，最多 4 秒。
2. **幽灵触摸**：面板刚被编程时控制器会吐出一两次短接触，旧逻辑下日志出现 `menu: tap on 1`（两次就会把高亮停在那一行，若落在第一行就是 LINEAGEOS）。现在要求触摸在菜单启动 1.5 秒后才有效、按压 80–1200 ms、且抬起后 200 ms 内没有新接触才确认；修复后同一启动路径的日志里不再出现 `tap on`。

### 新版界面与触摸确认

第十二轮之后菜单换成了 Anthen's Menu（`menu/make_art.py` 生成 `art.h`，`render.h` 负责绘制）：顶部 APOLLO / DUAL BOOT，四张卡片 LineageOS、Omarchy、Fastboot、Recovery，底部是 `Auto-start Omarchy` 倒计时条与 `Tap twice to open` / `Volume to select / Power to confirm` 提示，`/etc/apollo/menu.env` 改为 `APOLLO_MENU_TIMEOUT=16000`。

触摸确认的第一个版本有个真 bug：抬起后要等 200 ms 静默才认这一拍，而双击的第二下（间隔通常 <200 ms）会把待确认的一拍取消掉，于是双击永远只等于“按一下”——只能移动高亮，确认必须按电源键。现在改为：待确认的一拍在“面板静默 200 ms”或“下一次接触开始”时立刻提交，短于 50 ms 的接触仍按幽灵触摸丢弃。修复后日志出现连续两行 `menu: tap on 1 (fd 2)` 并直接 `omarchy: continuing to the desktop`，LineageOS 侧同样可以用双击切过去。

### 维护流程

- **OTA 或 Magisk 修补之后**：`su -c 'sh /data/adb/apollo/apollo-boot-menu.sh'`，设备重启回菜单，`LINEAGEOS` 项自动指向新 boot。
- **只更新内核/initramfs**（运行 Omarchy 时）：`apollo-menu-install --image /boot/menu-boot.img`。
- **菜单彻底丢失且进不了系统**：`tools/restore-menu-fastboot.sh`。
- **回退成纯 LineageOS**：`fastboot flash boot backups/20261228T032658Z/boot.img`。

## 第十二轮：手机化界面（Omamobile shell）

### 为什么换

第九轮之后的桌面是 Hyprland + waybar + foot：能跑，但形态是桌面——顶上一条状态栏，下面一个终端窗口，应用要靠键位或命令行启动。设备是手机，要求是“像安卓那样有图标”。自己写一个 GTK 图标启动器试过一版（`desktop/apollo-home.c`，图标网格 + 底部 home 胶囊），能点开应用，但抽屉、状态栏、手势、屏键都要自己补，等于重做一个手机壳。最终改为移植 [Omamobile](https://github.com/derekross/omarchy-mobile) 的 `omamobile-shell`：那是 Omarchy 的手机壳，本身就是主屏图标网格 + 应用抽屉 + 手势条 + 状态栏 + squeekboard 屏键。

`apollo-home.c` 因此删除，它的图标网格已被 shell 自带的主屏取代。

### 两个仓库和安装

```sh
# /etc/pacman.conf 追加
[omamobile]
Server = https://pkgs.omamobile.org/stable/$arch
[omarchy]
Server = https://pkgs.omarchy.org/stable/$arch
```

密钥环 `omarchy-keyring`、`omamobile-keyring` 从各自仓库的 `…/aarch64/<name>.db` 里读 `%FILENAME%` 取得，`pacman -U` 装入后 `pacman-key --populate omarchy omamobile`。仓库目录不允许列目录，所以脚本按这个办法取文件名，而不写死版本号。

一次 `pacman -S --assume-installed … omamobile-shell` 拉入 167 个包、230 MiB，含 `omarchy 4.5.0-3`、`omamobile-omarchy 0.1.68`（42 个上游补丁全部 applied）、`quickshell`、`qt6-declarative`、`squeekboard`、`wtype`、`uwsm`、`omamobile-apps/settings/owl-widgets`。

跳过依赖的原因（`--assume-installed`）：

| 跳过 | 原因 |
| --- | --- |
| `sddm` | 会话由 systemd 单元直接拉起，本机没有显示管理器，也不该有 |
| `networkmanager` | 本机网络是 networkd + USB NCM，没有无线驱动 |
| `xdg-desktop-portal-gnome` | 用 Hyprland 自己的 portal |
| `omarchy-themes-intros/backgrounds`、`omarchy-security-functions` | 桌面专用主题/安全助手，手机壳不用 |

这些包只在对应功能被触发时才需要，桌面与主屏不涉及。

### 三处必须改的地方

1. **`uwsm-app` shim**。omamobile 通过 `uwsm-app` 启动每个应用，让它在会话的 `app-graphical.slice` 下得到独立 scope。本机会话不是 uwsm 拉起的（没有登录管理器，Hyprland 由 systemd 单元直接启动），`app.slice` 不存在，点图标只得到 `Unit app.slice failed to load properly`，应用永远起不来。`/usr/local/bin/uwsm-app` 改成丢弃选项后直接 `exec`，与 shell 在没装 uwsm-app 时的回退行为一致。
2. **Qt 后端**。面板没有 GPU 驱动，走 llvmpipe；`/usr/lib/omamobile/shell-env.d/10-apollo.conf` 里设 `QT_QUICK_BACKEND=software`，否则 Qt Quick 的 OpenGL 路径会卡住。
3. **会话单元**。`apollo-hypr.service` 增加 `Environment=OMARCHY_PATH=/usr/share/omarchy`（用户配置靠它找发行版默认值）、`Requires/After=user@1001.service`（`/run/user/1001` 由 systemd 重建，否则 Wayland socket 消失）、`ExecStart=/usr/bin/dbus-run-session -- /usr/bin/Hyprland`（Omarchy 的辅助工具要会话总线）。

### 安装后多出的两个失败单元

装完这套包，`systemctl --failed` 从 0 变成 2，两者都是同一类内核缺口（第九轮起一直存在的沙箱限制）：

| 单元 | 报错 | 处理 |
| --- | --- | --- |
| `upower.service` | `Failed to set up user namespacing: Invalid argument`，`217/USER` | 补 `PrivateUsers=no`：4.19 建不出它要的用户命名空间，其余沙箱保留 |
| `shadow.service` | `Failed to set up mount namespacing, while processing '/proc': Invalid argument`，`226/NAMESPACE` | 补 `PrivateTmp/PrivateDevices/PrivateNetwork=no` + `ProtectProc=default` + `ProcSubset=all`，文件系统保护保留（`ProtectSystem=full`、`ProtectHome=read-only`） |

`upower` 是状态栏电量百分比的来源，不修就没有电量；`shadow` 只是开机核对 `/etc/passwd` 与 `/etc/shadow`，修不好也不影响使用，但保持失败单元为 0 更便于观察。改完两个 drop-in 后再次 `systemctl --failed` 为空。

### 配置与主屏

- `~/.config/hypr/` 换成 Omarchy 的骨架（`/usr/share/omarchy/config/hypr/*.lua`），`monitors.lua` 设 DSI-1 scale 2、`Virtual-1` 关闭，`looknfeel.lua` 末尾 `dofile("/usr/share/omamobile/shell/hypr/phone.lua")` 加载手机规则（窗口规则、状态栏、触摸手势）。旧的独立配置留成 `hyprland.apollo.lua`。
- `~/.config/omamobile/home.json` 是主屏布局：4 列 × 6 行，首页 clock 小组件 + 15 个应用图标，第二页是 media 与 battery 小组件。
- `omamobile-setup-user --adopt` 补齐 shell 的 profile、插件链接和一次性步骤；`omarchy-theme-set tokyo-night` 设主题（需要 `OMARCHY_PATH`，否则报 “theme does not exist”）。

### 主屏上的应用

shell 自带的只有八个（电话、短信、联系人、相机、地图、图库、设置、更新），其余靠仓库装：

| 位置 | 应用 | 来源 |
| --- | --- | --- |
| 第二行 | 电话、短信、联系人、相机 | `omaphone`、`omamessages`、`omacam` |
| 第三行 | 浏览器（Chromium）、地图、图库、音乐（Amberol） | `chromium`、`gnome-maps`、`loupe`、`amberol` |
| 第四行 | 计算器、时钟、日历、记事 | `gnome-calculator`、`gnome-clocks`、`gnome-calendar`、`gnome-text-editor` |
| 第五行 | 设置、更新、AI 助手 | `omamobile-settings`、`omamobile-update`、`omamobile-agent` |

两个坑：

1. **图标是空白方块**：Omarchy 主题把图标主题设成 `Yaru-*`，而 `yaru-icon-theme` 不在依赖里，于是所有用主题名的图标（更新、AI 助手、终端等）都画不出来；装 `yaru-icon-theme`（43 MiB）后全部出现。
2. **浏览器要配一次**：`omamobile-browser-setup` 按面板几何给 Chromium 写移动端参数，登录时由 shell 自动跑；手动跑要给 `XDG_RUNTIME_DIR` 与 `HYPRLAND_INSTANCE_SIGNATURE`。

这套 `home.json` 里已经没有任何开发工具：`qv4l2`、`qvidcap`、`uuctl`、`xgps`、`xgpspeed`、`cmake-gui`、`vim`、`foot` 都只在应用抽屉里，不进主屏。

### 实测

| 观察 | 结果 |
| --- | --- |
| 主屏 | 时钟 + 15 个图标，两页；触摸点图标即启动 |
| 浏览器 | 点 Chromium 打开手机宽度的新标签页，状态栏与手势条都在 |
| 计算器 | 点开即全屏，按键在 540 宽下可用 |
| 会话 | `systemctl is-system-running` running，失败单元 0；`/run/user/1001` 由 `user@1001.service` 持有，电量随 `upower` 显示 |

截图在本地 `artifacts/p5-evidence/desktop-hypr/`：`omarchy-phone-home-final.png`（主屏）、`omarchy-phone-app-chromium.png`、`omarchy-phone-app-calculator.png`，`artifacts/` 不入库。

### 已知缺口

- 首次登录会弹 “Setup Wi-Fi / Git” 之类的引导提示，本机没有无线也没有 git 身份，可以直接关掉。
- `omatel-agent.service` 无法启用，原因与 `uwsm-app` 相同（`app.slice` 不存在）；它只影响 AI 助手入口，登录时会再试一次。
- Chromium 走 llvmpipe，首页渲染约十几秒；能正常浏览，但不要指望流畅滚动视频。

### 固化

- [scripts/install-omamobile-shell.sh](../scripts/install-omamobile-shell.sh)：在设备上执行的幂等安装器——加仓库、装密钥环、装包、写 shim 与 shell-env、装 Hyprland 骨架并适配面板、改会话单元、跑用户设置、种子主屏。已在本机连跑两次，第二次逐项 no-op。
- [scripts/build-rootfs-image.sh](../scripts/build-rootfs-image.sh) 现在把同样的静态文件（`desktop/omamobile/`）放进镜像，并在 tarball 里带 omarchy 时直接铺骨架配置。
- 前提：pacman 需要外网与准确时钟。本机的通道是主机 HTTP 代理 + `ssh -R 3128:localhost:3128`，设备内先 `date -u -s`，否则 TLS 报证书未生效。
