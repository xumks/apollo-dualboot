# P1 持久 initramfs 与启动镜像

日期：2026-12-29。**两个镜像已离线生成并通过静态检查；没有 `fastboot boot`、没有刷写、没有在手机上运行。** 本页记录 PID 1 的行为契约、静态与主机测试结果，以及明确未验证的部分。

> P4 更新（同日，见 [P4 根文件系统安装](p4-root-install.md)）：provisioned 标识已写入后，这两个镜像在真机上完成了只读校验、挂载、转读写、`chroot` 与 `execv("/sbin/init")`。真机首次执行暴露出三处缺陷并已修复：`sysfs_dev()` 不接受 sysfs 属性的结尾换行、`MS_MOVE` 交接 `/proc`/`/sys`/`/dev` 在本内核返回 `EINVAL`/`ENOENT`、UFS 异步扫描造成的空清单。因此下面第 8 步与救援触发条件已按当前代码更新。

## 交付物

| 文件 | 说明 |
| --- | --- |
| `initramfs/persistent.c` | 持久/救援共用的静态 ARM64 PID 1 |
| `initramfs/persistent_host_test.c` | 主机纯函数测试（GPT、ext4、命令行解析） |
| `initramfs/root-provision.json` | 根分区标识记录；当前 `unprovisioned` |
| `scripts/persistent_ramfs.py` | 归档白名单、ELF、策略、内核 profile 检查 |
| `scripts/prepare_persistent_initramfs.py` | 编译 + 打包 root/rescue 两个归档 |
| `boot/build_persistent.py` | 复用原 DTB 封装两个 boot-v2 镜像 |
| `artifacts/persistent-initramfs/` | 两个归档及构建清单（本地产物，不提交） |
| `artifacts/persistent-boot/` | `omarchy-boot.img`、`omarchy-rescue.img` 及清单 |

## PID 1 行为契约

启动顺序固定，任何一步失败都进入救援路径，不存在交互式回退：

1. 只以 PID 1 运行（否则直接退出 64）。
2. `/dev` 挂 tmpfs，建 `console`/`null`/`zero`/`urandom`/`kmsg` 五个字符节点；`/proc`、`/sys` 只读挂载。所有状态行同时写控制台与 `/dev/kmsg`，以便 pstore `console-ramoops` 在回到 Android 后仍能读出上一次启动的原因。
3. 读取 `/proc/cmdline` 的 `apollo.mode`；未给出时使用编译进二进制的默认值（`omarchy-boot.img` 为 `root`，`omarchy-rescue.img` 为 `rescue`）。
4. `root` 模式先要求本构建已 provision（否则直接拒绝，不探测任何块设备）。
5. 枚举 `/sys/class/block`，**只接受分区节点**，逐个以 `O_RDONLY` 打开，读取一个整逻辑块（4096 B，只检查前 2 KiB）的 ext4 超级块：
   - magic 必须是 `0xEF53`，`s_uuid` 必须等于编译进二进制的 UUID；
   - 同时读取父磁盘 GPT，用 `/sys/class/block/<part>/partition` 得到分区序号，校验该条目的 **unique PARTUUID** 等于编译值；
   - `s_state` 的 clean 位与 `s_feature_incompat` 的 `RECOVER`（0x4）位共同决定挂载顺序，**不再作为拒绝条件**：两者都正常时先只读挂载校对，否则（上次未干净卸载）直接读写挂载、由内核重放该卷自己的日志。
   - sysfs 属性以换行结尾，解析必须接受 `\n`（P4 修复）。
6. 命中数必须**恰好为 1**；0 个或多个都拒绝。整个扫描在 60 × 250 ms 的有界窗口内重试，以覆盖 `CONFIG_SCSI_SCAN_ASYNC=y` 造成的分区后到。
7. 挂载到 `/root` 后确认 `etc/os-release` 与可执行的 `sbin/init` 存在。干净卷的顺序是 `MS_RDONLY | MS_NOSUID | MS_NODEV` → 校对 → `MS_REMOUNT` 转读写；需要重放的卷直接以 `MS_NOSUID | MS_NODEV` 读写挂载。
8. `chdir("/root")`，`chroot(".")` + `chdir("/")`，`execv("/sbin/init")`。**不再 `MS_MOVE` 交接 `/proc`、`/sys`、`/dev`**：真机实测 `MS_MOVE` 对 `proc` 返回 `EINVAL`、对 `sysfs`/`tmpfs` 返回 `ENOENT`，改由目标 init 自己挂载。

除上述 `/sbin/init` 外没有任何 `exec`；没有 shell、没有 `system`/`popen`、没有 `fork`、没有 mkfs/fsck、没有 swap、没有 `pivot_root`、没有 kexec。整个程序只有一次 `O_RDWR` 打开，就是 `/dev/console`。日志重放由内核自己完成，initramfs 不调用任何检查或修复工具。

## 双标识校验为什么必须成对

- PARTUUID 保证"这是 GPT 表里那个 `linux` 条目"；
- ext4 `s_uuid` 保证"里面确实是预期那个文件系统"；
- 只认 ext4 magic + 编译期 UUID，因此加密 F2FS 的 `userdata`、`super`、`metadata` 等 Android 分区在结构上不可能被选中，也不会被 `fsck`、格式化或挂载；
- 编号（`/dev/sda35`）从不参与判断，只作为枚举时的临时节点，用完即删。

## 救援路径

- 触发条件：未 provision、无匹配（含 15 s 扫描重试耗尽）、匹配不唯一（含「一个干净 + 一个脏」）、只读挂载失败、缺少 `os-release`/`sbin/init`、转读写失败、读写挂载（含日志重放）失败、`execv` 失败。
- 行为：打印原因 → `umount2(/root, MNT_DETACH)` → 删除临时节点 → 等待 180 秒 → `reboot(RB_AUTOBOOT)` 回到原 `boot` 分区（即 LineageOS）→ 若重启未生效则永久睡眠。
- 救援镜像的编译默认模式是 `rescue`，即使命令行缺失也不会转去挂载根分区。
- 当前救援路径**没有网络观测手段**：NCM 需要已审查的 VID/PID/UDC，本项目尚未确定，因此没有把未验证的 gadget 代码塞进持久镜像。所以本轮的救援只保证"有界返回 Android"，不提供远程诊断。

## 静态检查与主机测试

`scripts/persistent_ramfs.py` 对每个归档验证：

- newc 路径、边界、唯一性、父子顺序；白名单恰好是 `dev`、`proc`、`sys`、`root`、`etc`、`etc/apollo` 六个目录 + 五个字符节点 + `init` + `policy.json` + `BUILD-STATUS`；
- 拒绝块节点、符号链接、SUID/SGID、额外文件、路径穿越、异常 gzip；
- `init` 必须是 AArch64 静态 `ET_EXEC`，无 `PT_INTERP`/`PT_DYNAMIC`，无可执行栈、无 W+X 段；
- `policy.json` 必须声明 `shell=false`、`remote_access=false`、`automatic_repair=false`、`android_partitions_mounted=false`、`runtime_validated=false`，且标识与 provisioning 记录一致；
- 内核配置必须满足 13 项持久必需能力（内建），并且 `KEXEC` 仍关闭；
- 已 provision 的构建必须能在 `init` 中检出两个标识字符串。

`initramfs/persistent_host_test.c` 用 `-DAPOLLO_HOST_TEST` 把挂载、`mknod`、`reboot`、`exec` 分支整体排除，只测纯函数：GPT 头几何、GUID 混合字节序、ext4 magic/UUID/clean 判定、`apollo.mode` 解析。24 项检查全部通过。它不执行任何目标代码，也不能证明 PID 1 在真机上的行为。

## 当前构建状态

`initramfs/root-provision.json` 已于 P4 写入 `provisioned`（PARTUUID `d94a27d6-877c-2755-af15-ff767edee3d5`、ext4 UUID `394bf49f-d4a8-4577-bfef-06407f836dbb`），并按该记录重建为 `artifacts/persistent-boot-provisioned/` 下的镜像（`omarchy-boot.img` 55,799,808 B / `3389533b…`，`omarchy-rescue.img` 55,799,808 B / `c2feefb8…`）。下表是**首次离线构建**时的记录，尺寸随 provisioned 标识写入而变。

| 镜像 | 字节 | SHA-256 | 内核段 | 命令行 |
| --- | --- | --- | --- | --- |
| `omarchy-boot.img` | 55,787,520 | `bf32b1db…dd130` | 53,467,160（= 原内核段，未超包络） | 原候选命令行 + `apollo.mode=root` |
| `omarchy-rescue.img` | 55,787,520 | `72e032dc…779166` | 同上 | 原候选命令行 + `apollo.mode=rescue` |

| initramfs | gzip 字节 | gzip SHA-256 | init SHA-256 |
| --- | --- | --- | --- |
| root | 885,933 | `8901840f…a107c88` | `f332b93e…71319b`（2,158,176 B） |
| rescue | 885,937 | `31bab62f…e11b18d623e` | `44f0b60d…bdf7ca5`（2,158,176 B） |

两个镜像都保留了原 `boot` 备份的头部字段（page 4096、`kernel_addr`、`ramdisk_addr`、`second_addr`、`tags_addr`、`dtb_addr`、`board`、`os_version`）与原 DTB bundle，并已用独立解析器与 AOSP `unpack_bootimg.py` 双向核对组件一致。完整数值见 `artifacts/persistent-boot/manifest.json` 与本页配套的 `p1-persistent-images.json`。

## 明确未验证

- **根分区挂载与 `switch_root` 从未执行**：没有 `linux` 分区，也没有任何 provision，合法路径走不通。两个镜像已在 P2 用 `fastboot boot` 临时启动 4 次并有分区零变化证据，见 [P2 实机演练](p2-rescue-return.md)。
- ABL 对 `fastboot boot` 的加载/重定位行为已由 P2 间接确认可用，但真实的 UFS 枚举时序与根挂载仍未知。
- 持久内核重新启用了内部存储写入，"PID 1 只读" 不再是这个镜像的安全描述。
- 救援路径没有 NCM 或串口观测；`/dev/kmsg` 的输出在 P2 中没有留下可读的 pstore 记录，因此救援原因只能靠时长与行为推断。
- 没有对 `dtbo` 做任何替换；ABL 选择 DTB 的行为仍依赖既有实测结论。
- 未验证 Display/USB/充电/休眠在启用存储后的回归。

## 复现

```powershell
# 主机纯函数测试（需要 gcc；也可在 WSL 里跑）
wsl.exe -e bash -lc 'cd /mnt/c/Users/Welays/Downloads/X17/Apollo-DualBoot && gcc -O2 -Wall -Wextra -Werror -I initramfs initramfs/persistent_host_test.c -o /tmp/persistent-host && /tmp/persistent-host'

# 两个 initramfs 变体
python scripts\prepare_persistent_initramfs.py --clang C:\development\Android\sdk\ndk\28.2.13676358\toolchains\llvm\prebuilt\windows-x86_64\bin\clang.exe --kernel-config artifacts\kernel-persistent\final.config

# 两个启动镜像
python boot\build_persistent.py
```

所有命令只写 `artifacts/`，不接触手机。部署仍需 P2/P3/P4 的单独授权。
