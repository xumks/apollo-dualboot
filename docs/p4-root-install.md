# P4 根文件系统安装与首次 Linux 用户空间启动

> **2026-12-30 更正**：本页关于“systemd 到达 `sysinit.target` 并干净重启”的结论**不再成立**。P5 五次启动实测显示用户空间零活动：三个固定块探针全空、`/var/log/journal` 从未创建、超级块停在“已挂载未卸载”，`execv("/sbin/init")` 之后进程即静默挂起；当时的“干净卸载 + 无 `RECOVER`”同样可以用有界救援路径解释。本页仍然成立的部分是 GPT/ext4 双标识校验、只读与读写挂载、`chroot` 与 `execv`。证据与后续见 [P5 观测通道](p5-observability.md)。

日期：2026-12-29。本页记录 `linux` 分区上 Arch Linux ARM 根文件系统的构建方式、真机写入记录、首次启动验证，以及这一过程暴露并修复的三个 PID 1 缺陷。所有命令与数值都来自本机执行，未写入任何 Android 分区。

## 1. 结论

- `linux` 分区（`/dev/block/sda35`，PARTUUID `d94a27d6-877c-2755-af15-ff767edee3d5`）已被写入一个 113 GiB、label `omarchy-root`、ext4 UUID `394bf49f-d4a8-4577-bfef-06407f836dbb` 的根文件系统；内容是 Arch Linux ARM aarch64 官方根包 + 本项目的 fstab/hostname 定制。
- `omarchy-boot.img` 在真机上完成了「GPT PARTUUID + ext4 UUID + clean」双标识校验、只读挂载、转读写、`chroot` 与 `execv("/sbin/init")`。
- 带入探针单元的根镜像上，systemd 到达 `sysinit.target`，探针单元执行 `systemctl reboot` 干净关机；重启后超级块显示 `s_mnt_count=1`、`s_mtime≈2026-12-29 21:xx`、`s_state=clean`、`incompat=0x000002c2`（无 `RECOVER`）。**这是根挂载与 `switch_root` 已生效的直接证据。**
- 正式镜像（无探针单元）启动后设备持续运行在 Linux，不再在 180 s 救援窗口返回 Android。
- 上述过程发现并修复了 3 个真实缺陷，见第 5 节。它们都属于 P1 代码在真机上首次被执行的路径。

## 2. 方案切换：不再做 initramfs 安装通道

原计划是在持久 initramfs 里增加一次性「安装通道」，由最小 Linux 自己解包根文件系统。切换原因是一条被推翻的前提：**本机存在可用的 Linux 构建环境**。

| 事实 | 数值 |
| --- | --- |
| WSL2 内核 | `uname -a` 可用，ext4 工具齐全 |
| e2fsprogs | `mke2fs 1.47.0`，支持 `-d`、`-U`、`-O ^orphan_file`、`resize2fs`、`debugfs` |
| 网络 | 可达 `mirror.archlinuxarm.org` |
| 实测 | 8 GiB 带 48 MB 内容镜像 0.1 s 生成、稀疏实占 117 MB、`e2fsck` 通过 |

因此改为「PC 侧生成 ext4 镜像 → 稀疏编码 → `fastboot flash linux`」。收益：不新增特权代码、可离线 `e2fsck` 校验、失败可重刷、不依赖 USB host 或网络栈。用户于 2026-12-29 确认切换。

`linux` 分区在写入前是 P4 创建的空 ext4（`mke2fs` 后从未挂载，`s_mnt_count=0`），所以本次写入没有覆盖任何既有数据。

## 3. 根镜像构建

数据来源：`http://mirror.archlinuxarm.org/os/ArchLinuxARM-aarch64-latest.tar.gz`，`829,367,415 B`，`sha256 42a4eeaa038994ffd31fa173256ef2f0ef511358eeb41b9ea1f8626391b9b319`。

构建脚本：[build-rootfs-image.sh](../scripts/build-rootfs-image.sh)，必须在 WSL 里以 root 运行（保留 tar 的数值属主与 setuid 位；实测 `/usr/bin/passwd` 在镜像内仍为 `04755 root:root`，`/sbin/init` 仍是指向 `/usr/lib/systemd/systemd` 的 root 属主符号链接）。

```
build-rootfs-image.sh --tarball rootfs.tar.gz --output rootfs.img \
  --uuid 394bf49f-d4a8-4577-bfef-06407f836dbb \
  --partuuid d94a27d6-877c-2755-af15-ff767edee3d5 \
  --report rootfs-image-report.json
```

脚本做的定制只有三处：`/etc/fstab` 写入 `PARTUUID=<linux> / ext4 rw,relatime 0 1`、`/etc/hostname`、`/etc/apollo/INSTALL-ORIGIN`。没有装包、没有改 systemd 默认目标、没有设置密码。

| 属性 | 值 |
| --- | --- |
| 镜像大小 | `121,634,795,520 B` = 29,695,995 × 4096，与 `fastboot getvar partition-size:linux`（`0x1C51FFB000`）完全一致 |
| label / UUID | `omarchy-root` / `394bf49f-d4a8-4577-bfef-06407f836dbb` |
| inode 容量 | 1,059,376（`-N 1048576`，实际建 1,059,376） |
| 已用块 | 705,502 / 29,695,995（≈2.7 GiB） |
| 特性 | `has_journal ext_attr resize_inode dir_index filetype extent 64bit flex_bg sparse_super large_file huge_file dir_nlink extra_isize metadata_csum` |
| 禁用项 | `orphan_file`（4.19 内核不认识） |
| `e2fsck -fn` | 通过 |
| 原始镜像 sha256 | `3c4d94f2fee05f2d7714638c4fe52f1a9bfa67af7623fe340835c948cae18818` |

### 稀疏编码

`fastboot flash` 只传有数据的块，因此 113 GiB 文件系统不需要整盘上传。[sparse_image.py](../scripts/sparse_image.py) 实现 Android sparse 格式（28 字节文件头 + 12 字节块头，`RAW`/`FILL`/`DONTCARE`），用 `SEEK_DATA`/`SEEK_HOLE` 把空洞编码为 `DONTCARE`。

| 产物 | 字节 | sha256 |
| --- | --- | --- |
| `omarchy-root.simg` | 2,028,148,032 | `6303ac852e430ac0738c0883265c01240d5e10894c39974584ed08e5cbc04a3f` |
| `omarchy-root-probe.simg` | 2,028,152,128 | `7b782c14ab26364b233066e8338c1f319f0e76f440a0a731ab4d4de42784ead8` |

两个稀疏包都在本机做过完整回环校验：解码后与原 113 GiB 镜像逐字节相同（`cmp` 通过）。`tests/test_sparse_image.py` 覆盖往返、块类型、头部布局、未对齐拒绝与非法输入拒绝。

探针镜像与正式镜像的唯一差别是多一个 systemd 单元 `/etc/systemd/system/apollo-probe.service`：`DefaultDependencies=no`、`After=local-fs.target`、`WantedBy=sysinit.target`，执行 `sleep 25` 后 `systemctl --no-block reboot`。它用来把「systemd 真的跑起来了」变成一次可观测的重启，而不是黑屏等待。

## 4. 设备侧记录（均经用户逐项授权）

| 步骤 | 命令 | 结果 |
| --- | --- | --- |
| 进入 bootloader | `adb reboot bootloader` | 12 s 内可见 |
| 分区只读核对 | `fastboot getvar partition-size:linux` / `partition-type:linux` | `0x1C51FFB000` = 121,634,795,520；`raw` |
| 写入探针根 | `fastboot flash linux omarchy-root-probe.simg` | 3 个稀疏块，52.6 s |
| 写入正式根 | `fastboot flash linux omarchy-root.simg` | 3 个稀疏块，53.5 s |
| 启动 | `fastboot boot artifacts/persistent-boot-provisioned/root/omarchy-boot.img` | 41.5 s 传输/引导，随后不再返回 Android |

写入前后复核：八个启动相关分区仍与 `backups/20261228T032658Z/manifest.json` 一致（`scripts/backup_boot.py --verify`）。设备序列号不写入文档。

启动镜像也按 provisioned 标识重建（此前的 P1 镜像是在 `root-provision.json` 为空时构建的）：

| 镜像 | 字节 | sha256 |
| --- | --- | --- |
| `omarchy-boot.img` | 55,799,808 | `819cf37bdc8a4a1d9b7c7827327938c04181eb7adc556a1a30884b4b7e0d60a6` |
| `omarchy-rescue.img` | 55,799,808 | `461f3b3ab1a0ecde975e382bc54bb276443ac0f69396f8e9266fefc51a8bb8cc` |

（这两个散列是允许日志重放策略改动后的版本；5.4 的真机验证用的就是它们。）

## 5. 首次启动失败暴露的三个缺陷

### 5.1 `sysfs_dev()` 拒绝以换行结尾的 sysfs 属性（致命）

`sysfs_dev()` 用 `strtoul` 解析 `/sys/class/block/<name>/dev`，随后要求 `*end == 0`。sysfs 属性一律以 `\n` 结尾，于是**每一个分区**都被判为读取失败，`find_root()` 永远得到「no partition matches the compiled PARTUUID and ext4 UUID；probe error on sde32」。

取证方式：在诊断编译里把进度写进 `linux` 分区的固定逻辑块再回读。标记显示 `m0 sda35#35` 之后没有任何后续行，即 `matches()` 在 `sysfs_dev` 处返回 -1。`partitioned()` 之所以正常，是因为它本来就允许 `\n`。

修复：`if (errno || (*end && *end != '\n') || ...)`；新增回归 `test_sysfs_value_may_end_with_a_newline`。

### 5.2 `MS_MOVE` 交接 `/proc`、`/sys`、`/dev` 在本内核失败

原计划把三个伪文件系统移进新根。真机实测：`proc` 返回 `EINVAL(22)`，`sysfs` 与 `tmpfs` 返回 `ENOENT(2)`，于是 `rescue("cannot hand over proc, sys and dev")`。

修复：不再搬运。`chroot` 后由目标 init 自己挂载（systemd 必然挂 `/proc`、`/sys`、`/dev`、`/dev/pts`、`/dev/shm` 与 cgroup2）。initramfs 的那三个挂载留在旧根里，`chroot` 后不可达。回归 `test_pseudo_filesystems_are_left_to_the_target_init` 断言源码里不再出现 `MS_MOVE, NULL`。

同时撤销了中途加入的「把 `/proc`、`/sys` 就地重挂载为读写」补丁：既然不再交接，它们对新根没有意义。

### 5.3 UFS 异步扫描与立即扫描的竞态

内核带 `CONFIG_SCSI_SCAN_ASYNC=y`，PID 1 在分区节点出现之前就可能完成一次扫描。修复：`find_root_wait()` 在有界窗口内重试（60 次 × 250 ms = 15 s），最后一次的失败原因原样上报；首次等待后被命中时额外写一行 `verified root after waiting for the storage scan`。

### 5.4 未干净卸载的根分区：策略已改为允许日志重放（2026-12-29 决策）

初版 PID 1 只接受 `s_state & 1`、无 `s_state & 2`、且 `incompat & 0x4`（`RECOVER`）为 0 的 ext4。代价是：**只要在 Linux 里强制断电，下一次启动就会被拒绝**（`incompat` 变成 `0x2c6`、`clean=0`），必须重新刷镜像或离线 `e2fsck`。调试期间多次长按电源重启，正是靠重新刷入镜像才恢复。

用户选择「允许读写挂载时重放日志」，实现如下：

- `matches()` 仍把「干净」与「脏」区分开（返回 1/2），但两者都算命中；`find_root()` 通过文件级开关 `root_needs_recovery` 告诉 `boot_root()` 该用哪种挂载顺序。
- 干净卷：`MS_RDONLY | MS_NOSUID | MS_NODEV` → 校对 `os-release`/`sbin/init` → `MS_REMOUNT` 转读写（原行为不变）。
- 脏卷：直接以 `MS_NOSUID | MS_NODEV` 读写挂载，由内核重放该卷自己的日志；随后同样校对 `os-release`/`sbin/init`。**不调用任何检查/修复工具**，仍不做 `fsck`/`mkfs`。
- 双标识校验依旧发生在**任何挂载之前**；歧义（两个命中，或「一个干净 + 一个脏」）继续拒绝。

真机验证（镜像副本上用 `debugfs` 精确构造 `state=0` + `needs_recovery`）：

| 步骤 | 结果 |
| --- | --- |
| 构造脏卷 | `dumpe2fs`：`Filesystem state: not clean`、`features` 含 `needs_recovery`、校验和有效 |
| 刷入 + 启动新镜像 | 设备 321 s 内**没有**返回 Android，即未走 180 s 救援 |
| 事后超级块 | `s_mnt_count` 0 → 1、`s_mtime`/`s_wtime` 均已更新 → 卷确实被读写挂载并写入 |
| 再次断电后状态 | `state=0`、`incompat=0x2c6`，下一次启动会再次重放而不是被拒绝 |

副作用：这个分区现在可以长期保持「脏」状态并自愈，不再需要每次断电后重刷；但 `e2fsck` 仍然从不运行，若元数据真的损坏，只会在挂载阶段失败并走救援。

## 6. 已知缺口（不影响本次结论）

- Linux 用户空间**没有任何观测通道**：没有串口、没有 fbcon（`CONFIG_VT=n`）、没有网络栈/gadget，`adb` 不可见。用户空间的进度只能通过「写文件后重启再读回」这类间接手段获得。
- 首次启动时 systemd 到 `sysinit.target` 花了约 7 分钟（无 `CONFIG_DEVTMPFS`，udev 只能往 tmpfs 里逐个 `mknod`）。桌面可用性属于 P5 范围。
- 内核缺少 `CONFIG_FHANDLE`、`CONFIG_PID_NS`/`IPC_NS`、`CONFIG_CGROUP_PIDS`/`CGROUP_DEVICE` 等 systemd 常用能力，预计会影响 P5 的服务隔离与设备管理。
- 根包是 Arch Linux ARM 官方 `generic` 根，不是 Omarchy 桌面本体；Omarchy 需要后续装包（P5）。
- 归档来源里 `LIBARCHIVE.xattr.security.capability` 被 GNU tar 忽略，因此文件 capabilities 没有恢复（例如 `ping` 的 `cap_net_raw` 需要后续用 `setcap` 补）。

## 7. 复现命令

```
# 1) 根镜像（WSL，root）
wsl -u root -e bash -lc 'bash scripts/build-rootfs-image.sh \
  --tarball ~/apollo-rootfs/rootfs.tar.gz --output ~/apollo-rootfs/rootfs.img \
  --uuid 394bf49f-d4a8-4577-bfef-06407f836dbb \
  --partuuid d94a27d6-877c-2755-af15-ff767edee3d5'

# 2) 稀疏编码
wsl -u root -e bash -lc 'python3 scripts/sparse_image.py encode \
  ~/apollo-rootfs/rootfs.img local/p4-rootfs/omarchy-root.simg'

# 3) 启动镜像（Windows，按 provisioned 标识重建）
python scripts/prepare_persistent_initramfs.py --clang <ndk>/clang.exe \
  --kernel-config artifacts/kernel-persistent/final.config
python boot/build_persistent.py --output-name persistent-boot-provisioned

# 4) 设备（需逐项授权）
fastboot flash linux local/p4-rootfs/omarchy-root.simg
fastboot boot artifacts/persistent-boot-provisioned/root/omarchy-boot.img
```

## 8. 相关文件

- [build-rootfs-image.sh](../scripts/build-rootfs-image.sh)、[sparse_image.py](../scripts/sparse_image.py)、[test_sparse_image.py](../tests/test_sparse_image.py)
- [persistent.c](../initramfs/persistent.c)、[test_persistent.py](../tests/test_persistent.py)
- [diagnose.c](../initramfs/diagnose.c)、[build_diagnose_image.py](../scripts/build_diagnose_image.py)：仅用于失败取证的诊断 PID 1，会把原因写进 `linux` 分区尾部固定块，**从不刷入**，且会故意破坏该块（之后必须重刷镜像）。
- [P1 持久 initramfs](p1-persistent-initramfs.md)、[P4 分区执行](p4-partition-execution.md)、[验收清单](validation.md)
