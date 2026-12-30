# Apollo DualBoot

为 Xiaomi `apollo` / LineageOS `apollon` 研究原生 Linux 与现有 LineageOS 双启动。

**当前已验证原生 Linux 临时启动、Adreno 650 着色器动画、实体屏幕显示、G4 Wayland 双窗口/NCM 输入与自动返回 LineageOS。** G4 绑定重试候选 `fd9808b9…` 的 `g4_init_error=0`、`g4_connect_error=0`，六项自动化检查全部通过，240 帧/1680 次像素校验通过并恢复显示；`visual=not-observed` 表示未额外记录人眼观察。G4 是临时 RAM Wayland 验证，尚未启动桌面、刷写或分区，持久双启动仍待验证。详见 [G4 通过记录](docs/kms-g4-live-4.md) 与 [G3 实测](docs/kms-g3-live.md)。

P1 已离线构出启用 UFS/ext4 的持久内核和 `omarchy-boot.img`/`omarchy-rescue.img`（双标识校验的 PID 1，静态与主机测试通过）。P2 已用 `fastboot boot` 在真机上临时启动这两个镜像共 4 次：均能启动，并按编译期窗口（180 s；45 s 对照实验证实时长由 PID 1 控制）自行回到原 LineageOS，八个启动相关分区散列前后完全一致，**未刷写、未改分区**。

P4 已完成根文件系统安装：`linux` 分区（PARTUUID `d94a27d6…`）被写入 113 GiB、ext4 UUID `394bf49f…` 的 Arch Linux ARM aarch64 根（PC 侧 `mke2fs -d` 生成 → Android sparse 编码 → `fastboot flash linux`，只写该分区）。真机启动时 `omarchy-boot.img` 完成了「GPT PARTUUID + ext4 UUID + clean」校验、只读挂载、转读写、`chroot` 与 `execv("/sbin/init")`；过程修复了三个 P1 缺陷（sysfs 换行解析、`MS_MOVE` 交接失败、UFS 异步扫描竞态）。未干净卸载的根分区按用户决策改为「读写挂载 + 内核重放日志」（不做 `fsck`），已在真机用 `debugfs` 构造的 `state=0`+`needs_recovery` 镜像验证。

P5 第一步（Linux 侧观测通道）**尚未打通**：已实现 USB NCM gadget + `sysinit` 阶段的 sshd + 三个固定块探针，并按需要重建内核（补 `DEVTMPFS`、`FHANDLE` 等）；但真机五次启动实测用户空间零活动——探针全空、`/var/log/journal` 从未创建、超级块停在“已挂载未卸载”，`execv` 之后的进程静默挂起。P4 中“systemd 已启动”的结论据此更正为未验证。见 [P5 观测通道](docs/p5-observability.md)。

## 目标

- 保留现有 LineageOS 及用户数据。
- 原生 Linux，无虚拟机；最终支持开机选择系统。
- 两个系统各约 113 GiB，最终容量以实测扇区、对齐和保留空间为准。
- Linux 使用 Adreno 650 硬件加速，支持外接键鼠。
- 保留独立 Recovery、Fastboot 和经过实测的 Android 恢复路径。

## 先启动，后分区

1. 采集只读基线，审查上游代码和本机差异。
2. 准备并校验现有启动镜像、恢复镜像与匹配安装包的离线备份。
3. 验证 Recovery / Fastboot 进入与返回 Android，不刷写。
4. 审查设备专用 RAM 启动镜像：initramfs 不挂载或写入内部存储，先验证原生 Linux 与 USB 通信。
5. 验证返回原有 Android，随后验证显示、GPU、USB host / 键鼠。
6. 研究持久启动菜单，仍不分区；候选方案必须能回退并与 Android OTA 共存。
7. 上述验证通过且备份恢复完成后，另行设计、审查和执行存储迁移。

`fastboot boot` 只是不持久刷入镜像，**不保证镜像运行时不写磁盘**。本机已实测原 Recovery 和禁用内部存储驱动的最小 Linux 可临时启动并返回 LineageOS；启动相关八个分区的前后散列一致。此结论不覆盖全部存储及固件状态。

## 工程内容

- [本机基线](docs/device-baseline.md)
- [启动方案与决策门槛](docs/boot-research.md)
- [恢复与验收清单](docs/validation.md)
- [来源及待核实事项](docs/sources.md)
- [第二阶段实测记录](docs/stage2-review.md)
- [保留 DTBO 的临时 Linux 源码审查](docs/temporary-linux-review.md)
- [最小 initramfs、存储禁写与 NCM 审查](docs/initramfs-review.md)
- [禁用内部存储内核的离线构建结果](docs/kernel-storage-review.md)
- [固定内核构建入口与配置](kernel/README.md)
- [原 DTB/DTBO 与临时启动候选审查](docs/temporary-boot-candidate.md)
- [当前无刷写验证状态](docs/live-validation-status.md)
- [临时 Linux NCM 通信与退出机制](docs/ncm-validation.md)
- [Linux 显示与 Adreno 650 临时验证准备](docs/graphics-temporary-validation.md)
- [Mesa/Turnip 运行库、NCM 图形接口与离线候选](docs/graphics-runtime-candidate.md)
- [查询候选实测与自动返回闭环](docs/graphics-query-live-validation.md)
- [Adreno 650 离屏清屏、复制与读回实测](docs/graphics-offscreen-live-validation.md)
- [DRM/KMS 色条验证离线准备](docs/kms-colour-bars-preparation.md)
- [KMS TEST_ONLY 实测与前向配置阻断](docs/kms-test-only-live-validation.md)
- [SDE EINVAL 离线审查与诊断候选修订](docs/sde-einval-offline-review.md)
- [修订 TEST_ONLY 快照与恢复 rotation 错误定位](docs/kms-revised-live-validation.md)
- [rotation 恢复请求修正与离线诊断候选](docs/kms-rotation-restore-offline-fix.md)
- [rotation 修正候选四阶段实测与自动返回](docs/kms-rotation-live-validation.md)
- [plane／framebuffer 离线审查与有界内核诊断](docs/kms-plane-offline-review.md)
- [七阶段 TEST_ONLY 实测与日志采集限制](docs/kms-plane-live-validation.md)
- [内核日志逐阶段预算、筛选核对与 IN_FORMATS 状态区分](docs/kms-log-budget-offline.md)
- [旧版日志预算实测与 IN_FORMATS 结论修订](docs/kms-log-budget-live-validation.md)
- [逐次提交的日志窗口和属性读取校验](docs/kms-stage-window.md)
- [完整前向 EINVAL 与启动画面管线冲突实测](docs/kms-stage-window-live.md)
- [多 plane 筛选、逐项 TEST_ONLY 和日志字段](docs/kms-plane-scan.md)
- [七个替代 plane 的 TEST_ONLY 实测与自动返回](docs/kms-plane-scan-live.md)
- [独立两秒色条候选与恢复检查](docs/kms-short-display.md)
- [Plane 80 色条实测与自动返回](docs/kms-short-display-live.md)
- [Plane 80 的 15 秒变色与恢复验证](docs/kms-cycle-live.md)
- [G4 Wayland 首轮实测：SIGXFSZ 失败与自动返回](docs/kms-g4-live-1.md)
- [G4 修复候选实测：SIGXFSZ 消除但 GPU 初始化失败](docs/kms-g4-live-2.md)
- [G4 初始化诊断码候选：重建与静态校验](docs/kms-g4-diagnostics.md)
- [G4 诊断候选实测：定位 UDP bind EADDRNOTAVAIL](docs/kms-g4-live-3.md)
- [G4 NCM UDP 绑定重试候选：重建与静态校验](docs/kms-g4-bind-retry.md)
- [G4 绑定重试候选实测：全部自动化检查通过](docs/kms-g4-live-4.md)
- [Omarchy Mobile 持久分区、启动与恢复离线方案](docs/omarchy-persistent-plan.md)
- [P0 只读存储测量：GPT、LUN、扇区与空闲区](docs/p0-storage-measurement.md)
- [P0 物理按键入口实测：Fastboot 与 Recovery](docs/p0-physical-rescue.md)
- [P0 EDL/QDL 救援能力确认](docs/p0-edl-rescue.md)
- [P1 持久内核：启用内部存储的离线构建](docs/p1-persistent-kernel.md)
- [P1 持久 initramfs 与启动镜像](docs/p1-persistent-initramfs.md)
- [P2 实机演练：`fastboot boot` 与有界返回](docs/p2-rescue-return.md)
- [P3 分区计划：缩容 `userdata` 与新增 `linux`（离线演练）](docs/p3-gpt-plan.md)
- [P3 数据备份与恢复演练方案](docs/p3-data-backup.md)
- [P4 执行记录：GPT 缩容、新增 `linux` 与 userdata 重建](docs/p4-partition-execution.md)
- [P4 根文件系统安装与首次用户空间启动](docs/p4-root-install.md)
- [P5 第一步：Linux 侧观测通道（未打通，根因已定位）](docs/p5-observability.md)
- [图形离线构建与固定输入](graphics/README.md)
- `scripts/Collect-ReadOnly.ps1`：白名单只读 ADB 采集，输出仅保留本地。
- `scripts/Collect-StorageLayout.ps1`：白名单只读 GPT/LUN/扇区/空闲区采集，原始扇区以 base64 传输并本地校验。
- `scripts/backup_boot.py`：白名单启动分区二进制备份及散列复核，不重启、不刷写。
- `scripts/gpt_edit.py`：P3 离线 GPT 修改（缩容 `userdata` 并新增 `linux`）与双份 CRC 重算，只操作电脑上的转储文件，无设备代码。
- `scripts/inspect_boot.py`：纯离线镜像头、设备树和内嵌内核配置分析，不访问手机。
- `scripts/prepare_initramfs.py` / `scripts/check_initramfs.py`：本地 ARM64 initramfs 构建与静态检查；当前产物明确禁止实验。
- `scripts/prepare_persistent_initramfs.py` / `scripts/persistent_ramfs.py`：Phase A 持久/救援 initramfs 构建与归档、ELF、策略、内核 profile 检查。
- `kernel/prepare_persistent.py` / `kernel/check_persistent_kernel.py`：启用 UFS/SCSI/ext4 的持久内核配置审计、离线编译与符号复核。
- `boot/build_persistent.py`：复用原 DTB 离线封装 `omarchy-boot.img` 与 `omarchy-rescue.img`，不做设备操作。

运行采集（单一在线设备，或指定 `-Serial`）：

```powershell
./scripts/Collect-ReadOnly.ps1
```

不包含自动刷写、擦除、解锁或分区脚本。实验 initramfs 的固定返回端点和计时器会触发普通重启；主机只读观察器支持请求返回及独立超时观察两种模式。原始采集、备份、固件和个人数据不提交仓库。MIT 许可证仅适用于本项目原创文件；第三方代码、固件保留各自许可。本地 Git 工程尚未发布到公共托管平台。
