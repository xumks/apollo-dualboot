# 分阶段验收与恢复

所有未打勾项目均未完成；文档不是恢复能力保证。

## 第一阶段：调查

- [x] 实机 ADB 型号、系统、分区映射与 fstab 检查。
- [x] 独立工程、许可证、只读采集工具。
- [x] 上游 Apollo Linux 候选与 DTBO 风险记录。
- [ ] 固定上游提交，审查内核、DTB、镜像格式和内部存储只读机制。
- [ ] 主机 Linux 构建环境、工具链版本与可复现构建方案。

## 启动实验前

- [ ] 校验本机 boot、recovery、dtbo、vbmeta 系列及 GPT 的离线备份；同时保存必要恢复材料，明确恢复操作范围。
- [ ] 用户文件独立备份，并验证可读；分区备份不能代替文件备份。
- [ ] 匹配 LineageOS 安装包、Recovery 和厂商固件来源与散列核实；本机 root 修改另行记录。
- [ ] Fastboot 只读查询支持情况，不刷写；按键进入与返回系统实测。
- [ ] Recovery 启动、返回 Android、ADB 通信实测，不格式化数据。
- [x] 2026-12-28：通过软件入口进入 Recovery，ADB 确认恢复进程，返回原 LineageOS 且启动完成。
- [x] 2026-12-28：通过软件入口进入 Bootloader Fastboot，只读查询后返回原 LineageOS 且启动完成。
- [x] 原 Recovery 通过 fastboot boot 内存临时加载，ADB 确认恢复进程及运行时 DTB=0/DTBO=1；返回原 LineageOS 后八个启动相关分区散列与备份一致，恢复普通 ADB 权限。实验 Linux 尚未启动。
- [x] boot / recovery / dtbo / 五个 vbmeta 镜像已备份；设备读取前后与电脑散列一致，两轮救援测试后复核不变。GPT 与完整恢复材料仍未完成。
- [ ] 审查过的 RAM 镜像散列、构建来源与禁止内部写入证据齐全。

## 实机 Linux 验收

2026-12-28：离线镜像解析及 5 个二进制解析测试通过；本机备份与固定源码已交叉审查。本轮未连接或操作手机，以下实机项目仍均未完成。

后续离线准备：最小静态 ARM64 initramfs 已生成，两次构建归档一致；25 项测试通过（包括此前 5 项解析测试）。结构检查通过，但当前内核存储配置不合格且 NCM 运行启用文件缺失，实验仍阻断。见 [initramfs 审查](initramfs-review.md)。

后续内核阶段：另行构建的存储禁用候选已完成 olddefconfig、183 项配置保护检查、完整 Image/dtbs 编译和选定符号复核；31 项离线工具测试通过。三个基础 DTB 与备份一致，新 Apollo overlay 不一致，因此不替换现有 DTBO。候选仍未启动或实机验证；见 [内核构建结果](kernel-storage-review.md)。

后续离线封装：原 Apollo overlay 对三个原 DTB 的 libfdt 测试均成功；boot-v2 候选约 53.1 MiB，AOSP 解包组件一致，两次封装散列相同，46 项测试通过。早期 PMIC/固件写入及确切 ABL 加载行为未闭合，没有双启动菜单，部署继续阻断。用户“确认可行后刷入”的条件尚未满足，本阶段未发送任何设备命令。见 [候选审查](temporary-boot-candidate.md)。

后续持久原型（P1）：用同一固定源码与工具链另行构建了**启用 UFS/SCSI/ext4** 的持久内核（53,467,160 B；与基线仅差 `CONFIG_LOCALVERSION`、`LOCALVERSION_AUTO` 与工具链构建号，24 项启动必需能力内建，内嵌配置与选定符号复核通过），并实现只认「GPT PARTUUID + ext4 UUID + clean 状态」唯一匹配的静态 PID 1；`omarchy-boot.img` 与 `omarchy-rescue.img` 各 55,787,520 B，保留原 DTB bundle，AOSP 独立解包组件一致。归档白名单/ELF/策略静态检查与 24 项主机纯函数检查通过，97 项回归通过。见 [P1 持久内核](p1-persistent-kernel.md) 与 [P1 持久 initramfs 与镜像](p1-persistent-initramfs.md)。

实机演练（P2）：经用户明确授权后，仅用 `fastboot boot` 临时启动上述镜像 4 次（未 `flash`/`erase`/`format`）。每次都在约 3 分钟后自行回到原 LineageOS，`sys.boot_completed=1`；八个启动相关分区散列四次全部不变且与备份清单一致。把编译期救援窗口改成 45 s 的对照实验使保持时长同步减少 134.6 s（配置差 135 s），证明时长由 PID 1 常量控制而非 Bootloader 超时。**根分区挂载与 `switch_root` 仍未执行**：磁盘上没有 `linux` 分区，`root-provision.json` 仍为空值，`omarchy-boot.img` 在不 provision 时直接拒绝探测任何块设备。返回后 `/sys/fs/pstore` 为空、dropbox 无 `LAST_KMSG`，日志不可回收；见 [P2 实机演练](p2-rescue-return.md)。

数据迁移准备（P3）：把目标布局固化为精确扇区——`userdata` 2,883,584–32,505,855（113.000 GiB）、`linux` 32,505,856–62,201,850（113.281 GiB），间隙 0，仅改 `userdata.last_lba`、追加一条 `linux` 条目并重算两份条目数组与头部 CRC。用 P0 真实转储的**副本**跑通完整修改，并用另一套解析器独立复核：35 条条目、双份 CRC 有效、主备逐字节相等、33 个保留条目逐字节不变；15 项新回归通过。备份侧给出定量方案（单份归档约 18 GiB、两块 ≥64 GiB 独立介质、ext4 恢复演练）。**备份、恢复演练与任何设备写入均未执行**；重建后的加密 `userdata` 能否解密应用数据仍无本机证据。见 [P3 分区计划](p3-gpt-plan.md) 与 [P3 数据备份](p3-data-backup.md)。

根文件系统安装与首次用户空间启动（P4，2026-12-29）：`linux` 分区写入 113 GiB、label `omarchy-root`、ext4 UUID `394bf49f…` 的 Arch Linux ARM 根（PC 侧 `mke2fs -d` → Android sparse → `fastboot flash linux`，只写该分区）；`omarchy-boot.img` 在真机上完成双标识校验、只读挂载、转读写、`chroot`、`execv("/sbin/init")`，带探针单元的镜像上 systemd 到达 `sysinit.target` 并干净重启，事后超级块 `s_mnt_count=1`、`s_state=clean`。过程修复三个 P1 缺陷（sysfs 换行解析、`MS_MOVE` 交接失败、UFS 异步扫描竞态），回归 121 项通过。**桌面、显示、输入与 Linux 侧观测通道仍未验证。** 未干净卸载的根分区按用户决策改为「读写挂载 + 内核重放日志」，已用 `debugfs` 构造 `state=0`+`needs_recovery` 的镜像在真机验证（321 s 未走救援，`s_mnt_count` 0→1、时间戳更新）。见 [P4 根安装](p4-root-install.md)。

- [ ] 临时 Linux 内核及 RAM 根启动、日志可采集。（P5 第一步专门补这个通道：USB NCM + sshd + 固定块探针，尚未打通，见 [P5 观测通道](p5-observability.md)。）
- [x] 持久根分区挂载、`switch_root` 与 initramfs 交接（P4：双标识校验、只读/读写挂载、`chroot`、`execv` 均执行；P5 用阶段日志复核了同一条路径）。
- [ ] systemd 启动。（**更正**：P4 曾记为已验证，P5 五次启动实测用户空间零活动——探针全空、`/var/log/journal` 从未创建、超级块停在“已挂载未卸载”。`execv` 之后进程静默挂起，补 `DEVTMPFS`/`FHANDLE` 后仍未改变。见 [P5 观测通道](p5-observability.md)。）
- [x] 未干净卸载的根分区可自动恢复启动（P4：读写挂载 + 内核日志重放，不做 `fsck`；真机验证 321 s 未走救援）。
- [x] Android 原样返回；关键分区散列前后对比（P2：4 次 `fastboot boot` 均自行回到 LineageOS，八个启动相关分区散列全部不变，见 [P2 实机演练](p2-rescue-return.md)）。
- [ ] 显示、触摸、Adreno 650 硬件渲染。
- [ ] OTG 键鼠与供电角色；蓝牙另测。
- [ ] 重复冷启动、退出、救援入口测试。
- [ ] 开机选择菜单、默认 Android、失败回退、OTA 兼容性验证。

## 最后才评估分区

读取真实扇区布局与 UFS LUN 边界，计算可分配空间，保留启动及救援分区；约 113 GiB 是目标而非固定扇区值。真实 GPT/LUN/扇区/空闲区已只读采集（见 [P0 只读存储测量](p0-storage-measurement.md)）：`sda` 空闲为 0，必须缩容 `userdata`。确认加密数据迁移与可验证恢复后，生成单独的人工审查计划。本工程当前没有分区执行脚本。

离线设计已单独整理为 [Omarchy Mobile 持久分区、启动与恢复方案](omarchy-persistent-plan.md)（机器可读版：[omarchy-persistent-plan.json](omarchy-persistent-plan.json)）。当前仍为设计阶段：GPT 已只读读取，未修改分区、未刷写，`flash_allowed=false`、`partition_edit_allowed=false`；推荐先用保留原 `boot` 的 `fastboot boot` 持久根方案，开机菜单作为独立后续门槛。

P3 之后仍未满足的执行前提：

- [ ] `userdata` 文件级备份完成并有两份不同物理介质上的校验副本（方案已定量，未执行）。
- [ ] ext4 上的文件级恢复演练通过（归属、xattr、SELinux 标签、抽样散列）。
- [x] 用户书面选择"接受应用数据可能需重装"（2026-12-29）。
- [ ] 具备经审查的 GPT 写扇区上下文（`userdata`/`super` 未挂载）与一次回退演练。
- [x] `data_wipe_allowed` 的单独授权（仅限重建 `userdata`，2026-12-29 已执行）。

P4 第一阶段（分区与数据重建）已执行：GPT 写入 35 条条目（`userdata` 2,883,584–32,505,855，`linux` 32,505,856–62,201,850），先写备份表后写主表并逐次回读校验；Bootloader 与内核均识别新区块设备；擦除 `userdata`/`cache`/`metadata` 后 Android 以 113 GiB 加密 F2FS 重建并正常启动。随后已在 `linux` 上创建 ext4（UUID `394bf49f-d4a8-4577-bfef-06407f836dbb`），PARTUUID `d94a27d6-877c-2755-af15-ff767edee3d5` 已写入 `initramfs/root-provision.json`；擦除与两次重启后八个启动相关分区散列仍与备份一致。**根文件系统未安装、`omarchy-boot.img` 未按新配置重建、ext4 无法从 Android 用户空间挂载**（`mount` 报 `bad /etc/fstab`）。见 [P4 执行记录](p4-partition-execution.md)。
