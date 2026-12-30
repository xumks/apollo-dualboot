# Omarchy Mobile 持久分区、启动与恢复方案（离线设计）

日期：2026-12-29。状态：**离线设计；P0 只读存储测量已完成（见 [P0 测量](p0-storage-measurement.md)）：真实 GPT/LUN/扇区/空闲区已采集并三源交叉校验。P1 持久内核与 initramfs 离线原型已完成（见 [P1 内核](p1-persistent-kernel.md)、[P1 initramfs 与镜像](p1-persistent-initramfs.md)）。P2 已用 `fastboot boot` 在真机临时启动两个镜像 4 次，均自行回到 LineageOS 且八个启动分区零变化（见 [P2 实机演练](p2-rescue-return.md)）。P3 已产出精确扇区计划并在真实 GPT 转储的副本上完成离线修改与独立复核，备份/恢复演练方案已定量（见 [P3 分区计划](p3-gpt-plan.md)、[P3 数据备份](p3-data-backup.md)），但备份与恢复尚未执行。仍未修改分区、未刷写；根挂载与 `switch_root` 未验证。**

本方案基于当前已验证的临时 RAM Linux 能力（G4 Wayland/GPU/NCM/显示恢复）、设备基线、内核配置和现有启动分区备份。它不是分区执行计划；真正执行 GPT 或刷写前，必须完成本文所有门槛并另行获得明确授权。

## 1. 结论摘要

推荐分两步实现持久双系统：

1. **先把“持久数据”与“安全启动”分开（推荐第一阶段，Phase A）**
   - 在内部存储新建一个独立 Linux GPT 分区（目标原始容量约 113 GiB，具体扇区待读取真实 GPT 后计算），格式化 ext4 作为 Omarchy Mobile 根分区。
   - **不改手机 `boot`、`recovery`、`dtbo`、五个 `vbmeta` 和 `super`**；LineageOS 正常开机、OTA、Recovery、Fastboot 保持原链路。
   - Linux 每次由电脑通过 `fastboot boot` 加载固定审查的启动镜像；该镜像不写入 `boot` 分区。正常断电重启仍然进入 LineageOS。
   - 独立提供 `omarchy-rescue.img`：同内核/DTB 配置的恢复 initramfs，只做只读诊断、根分区检查/只读挂载和重启，不提供 Android 分区写入或任意命令执行。
2. **之后再单独研究开机本机菜单（Phase B）**
   - 本机非 A/B，现有 LineageOS 内核与当前审查内核都**未启用 KEXEC**；Recovery 又必须保留为独立救援入口，因此不能直接把“开机选择系统”与首次持久分区绑在一起。
   - 本机菜单需要新的 loader/kexec 内核设计、保留 Android 启动载荷、DTB/DTBO 交接和物理按键救援验证，作为独立研发门槛。

## 2. 现有证据与约束

| 项目 | 已知事实 | 设计含义 |
| --- | --- | --- |
| 设备 | Xiaomi Apollo / M2007J3SC，LineageOS apollon，Android 17 | 设备专用分区和 DTB 配对，不能假设其他机型的布局 |
| 槽位 | 非 A/B，无 boot_a/boot_b | 不能借用第二槽位 |
| 关键分区 | boot `/dev/block/sde50` 128 MiB；recovery `/dev/block/sda28` 128 MiB；super `/dev/block/sda32` 动态分区；userdata `/dev/block/sda34`；dtbo 32 MiB；五个 vbmeta 各 128 KiB | 这些分区全部列入“禁止改动/禁止格式化”清单；boot 位于独立 LUN，存量和布局需从 GPT 完整复核 |
| `/data` | df 显示约 226.28 GiB；F2FS，fileencryption=ice、wrappedkey、metadata 密钥目录 | 不能假设可原地缩容；加密文件系统缩小与数据迁移是高风险独立门槛 |
| 解锁/修改状态 | Verified Boot 为 orange；存在 Magisk/Zygisk 修改 | 不能把官方 LineageOS 镜像当成现本机等价替代；备份必须保留本机修改 |
| 启动实测 | 原 Recovery/Fastboot 软件入口与返回已验证；多个临时 Linux 候选通过 `fastboot boot`、显示/GPU/G4 Wayland/NCM 验证并自动返回，八个启动相关分区散列一致 | `fastboot boot` + 保留现有 boot/dtbo 的路径已有实机证据；仍不能替代 GPT/物理按键/持久根验证 |
| 内核配置（基线） | `CONFIG_EXT4_FS=y`、`F2FS_FS=y`、`BTRFS_FS=n`、`DM_CRYPT=y`、`DM_DEFAULT_KEY=y`、`BLK_DEV_LOOP=y`、`OVERLAY_FS=y`、`DEVTMPFS=n`、`VT=n`、`FB=n`、`KEXEC=n`；UFS/SCSI 磁盘在基线启用，当前已实测的 RAM 候选为禁写存储配置 | Phase A 需要重新构建并审查**启用 UFS/块层但保留 G4 驱动能力**的独立内核：P1 已完成（与基线仅差版本标记与工具链构建号，24 项启动必需能力内建，符号复核通过），但该内核未在真机运行；ext4 是当前最稳妥根文件系统；不能用 framebuffer 文本控制台，救援需依赖 NCM/DRM 用户空间；本机菜单需另行启用/验证 KEXEC 或 loader |
| 当前缺失 | `super` 元数据与 `/data` 使用量已只读记录；`userdata` 备份与恢复演练方案已定量但未执行，应用数据能否在重建后的加密 `userdata` 上解密仍无本机证据；Omarchy Mobile 对 apollo 的支持结论仍缺 | 这些是执行任何分区修改前的硬前置条件 |

G4 通过只证明临时 Wayland 双窗口/GPU/NCM/显示路径可行；它不是完整 Omarchy 桌面，也未证明 touch、Wi-Fi/蓝牙/蜂窝、音频、相机、休眠、长期稳定性和完整 Arch/Omarchy 用户空间。

## 3. 目标与硬约束

必须保持：

- 现有 LineageOS 可正常启动、用户数据保留或经过可验证迁移恢复。
- `boot`、`recovery`、`dtbo`、`vbmeta`、`vbmeta_system`、`vbmeta_vendor`、`vbmeta_product`、`vbmeta_odm`、`super` 不因 Linux 方案被覆盖或格式化。
- 现有 `dtbo` 不改；Linux 继续使用已验证的原基础 DTB bundle 与现有 dtbo 组合。
- 独立 Recovery、Fastboot 和 Android 返回路径保留；最终支持开机选择系统，但不得牺牲救援入口。
- 不在 Linux 用户空间挂载、格式化或写入 Android 的 `super`、`userdata`、`metadata` 等分区；不在内部存储放置 Android 加密数据的替代访问路径。
- 双系统目标各约 113 GiB 为设计目标，最终容量必须由真实 GPT/LUN/对齐/元数据余量计算后写入单独执行计划。
- 当前 `flash_allowed=false`、`partition_edit_allowed=false`；没有分区执行脚本。

## 4. 持久分区方案

### 4.1 当前布局（已实测）

P0 只读测量已完成，证据与推导见 [P0 只读存储测量](p0-storage-measurement.md)；六个 UFS LUN、主/备份 GPT、保护 MBR 均已采集，GPT CRC 与 116 个分区三源交叉校验一致。实测要点：

- 逻辑/物理块 4096 B，**GPT LBA 单位是 4096 B**；`minimum_io_size=8192`、`optimal_io_size=0`。
- `sda`（237.281 GiB）铺满 34 个分区，**空闲区为 0**：`userdata` 起点 LBA 2,883,584、终点 62,201,850 等于最后可用 LBA；`super` 为 LBA 647,168–2,875,391（8.5 GiB）。
- `sdd`/`sde`/`sdf` 名义空闲 121.69 MiB 全在厂商零类型 `last_parti` 占位条目内，不可用。
- 已有离线备份覆盖八个启动相关分区（见 `backups/20261228T032658Z/manifest.json`），本轮散列复核一致。
- 其余待补项：`/data` 用户文件备份与恢复演练（方案见 [P3 数据备份](p3-data-backup.md)，未执行）。

在完成上述待补项前，不能执行任何 GPT 写入；固定起止扇区已可按第 4.2 节的实测数值推算，但仍需在 P3 单独成文并人工审查。

### 4.2 推荐目标布局（Phase A）

| 区域 | GPT 名称/类型 | 文件系统/内容 | 处理 |
| --- | --- | --- | --- |
| boot | `boot`（原样） | LineageOS boot v2，含原 Magisk 修改 | 不动；不刷入 Linux 内核 |
| recovery | `recovery`（原样） | 原 LineageOS Recovery | 不动；保持独立救援入口 |
| dtbo | `dtbo`（原样） | 12 条目原 DTBO 容器 | 不动；不替换 overlay |
| vbmeta 系列 | 原名称 | 原校验数据 | 不动 |
| super | `super`（原样） | LineageOS 动态分区 | 不修改 metadata 或逻辑分区 |
| userdata | `userdata`（保留名称） | 加密 F2FS；缩小后由 Android 重新创建/恢复 | **实测已确认必须缩小**：`userdata` 占满 LUN 尾部，迁移门槛通过前不得执行；不能假设原地缩容 |
| **新增 Linux 根分区** | GPT 名 `linux`，类型 Linux filesystem | ext4，label `omarchy-root`；根内 `/boot`、`/home`、fw 等 | 新建；按实测可取 LBA 32,505,856–62,201,850（113.281 GiB）；只被 Linux 根和救援镜像使用 |

设计规则：

- **实测结论：`sda` 空闲为 0，`userdata` 无“后面还有空隙”可用**。新分区必须通过缩小 `userdata` 腾出空间，即强制走第 6 节的数据迁移路径，不能只增加一个 GPT 条目。
- 边界按 1 MiB 对齐（实测 `optimal_io_size=0`、`minimum_io_size=8192`、逻辑块 4096 B，1 MiB 对齐已满足并对齐良好）；不跨越 UFS LUN 或 GPT 最后可用 LBA 62,201,850。
- 实测可推算的取整方案：`userdata` 起点 LBA 保持 2,883,584、长度收到 29,622,272 LBA（113.000 GiB，终点 32,505,855）；`linux` 取 32,505,856–62,201,850（29,695,995 LBA = 113.281 GiB，起点 1 MiB 对齐）；若 `linux` 只取 113 GiB，尾部余 287.98 MiB。
- 新分区 GPT 名称使用 `linux`（不占用 `boot`/`recovery`/`userdata`/`super` 名称），但 Linux 启动和 fstab **以 PARTUUID + ext4 超级块 UUID 双重校验**定位，绝不依赖 `/dev/sda35` 之类易变编号；`sda` 现有 64 条目中仅用 34 个，新增条目不会耗尽 GPT 槽位。
- 以上仅为容量推导，不是执行计划：实际扇区、`userdata` 重建方式、F2FS 加密恢复与回退脚本必须在 P3 单独成文并经人工审查。
- 初版不单独划分 `/boot` 分区、swap 分区、LVM 或 btrfs：启动镜像留在电脑和 Linux 根分区 `/boot`；swap 需求后续用 zram/swapfile 单独评估，避免额外 GPT 修改。
- 文件系统先选 **ext4**：当前基线内核已内建 ext4，支持标准 fsck/恢复；基线内核没有 btrfs。
- 加密：基线有 `DM_CRYPT`/`CRYPTO_XTS`，但 Phase A 初期建议先以未加密 ext4 完成引导与恢复验证；**在存入个人数据前**应决定并验证 LUKS2（需要 ARM64 cryptsetup/initramfs 支持、NCM 或键盘解锁和救援流程），或明确接受未加密根分区的风险。加密方案未验证前不把敏感数据写入 Linux 持久分区。

## 5. 启动方案

### 5.1 Phase A：保留原 boot 的电脑辅助启动（推荐先做）

正常开机流程：

```
Bootloader -> boot(sde50, 原 LineageOS) -> Android
```

Linux 启动流程：

```
电脑验证 omarchy-boot.img 散列
  -> fastboot boot omarchy-boot.img
  -> ABL 载入 boot v2 容器（原基础 DTB bundle；手机原 dtbo 分区不变）
  -> 持久 initramfs 只识别并挂载 linux 分区（PARTUUID + UUID 双重校验）
  -> ext4 根检查/只读探测 -> 必要时进入 rescue -> switch_root 到 Omarchy Mobile init
```

关键设计：

- **不刷入 `boot`**：`omarchy-boot.img` 只通过 `fastboot boot` 临时加载；LineageOS、OTA 和 Recovery 均不依赖该镜像的持久槽位。
- 内核必须是单独的固定提交构建：
  - 沿用 LineageOS 内核提交 `6b34d24765327d746074c8e53b5ad0d24a51acc7` 和原 DTB 基础 bundle；
  - 恢复并审查基线中的 UFS/SCSI 磁盘、ext4、必要块层/DM/loop 配置；保留当前已验证的显示/KGSL/Turnip/NCM 所需配置；
  - 不使用当前禁写内部存储的 RAM 诊断内核；
  - 不要求 KEXEC、VT 或 framebuffer console；面板参数继续使用现有固定参数；
  - 固定为本地 `artifacts`/根分区产物，不自动跟随 LineageOS OTA 内核。
  - **P1 已完成该构建**：`omarchy` 版本标记与基线仅差 `CONFIG_LOCALVERSION`/`LOCALVERSION_AUTO`、`CONFIG_CC_VERSION_TEXT`；UFS/SCSI/SD/ext4/DM/loop 全部内建，显示/充电/电量计/NCM 符号仍在，`KEXEC` 仍关闭。见 [P1 持久内核](p1-persistent-kernel.md)。
- initramfs（持久版）职责最小化（**P1 已实现并用主机测试与静态检查复核，未实机**）：
  1. 挂载 tmpfs/proc/sysfs；因为 `DEVTMPFS=n`，只按 sysfs 发现并创建允许的 block 设备节点；只允许目标 Linux 根分区，拒绝 `super`、`userdata` 等 Android 分区节点。
  2. 按编译固定的 PARTUUID 与预期 ext4 UUID 校验目标；若不存在、UUID 不符、文件系统不干净或需修复，**不自动执行破坏性 fsck，不 mount 可写**，进入有界救援状态。
  3. 通过检查后以受控选项挂载 ext4 根并 `switch_root`；不以 fstab 自动挂载任何 Android 分区，不在内部存储启用 swap。
  4. 正常持久启动**不启用 180 秒自动退出**。仅在救援/根挂载失败路径保留有界默认返回策略（180 秒无主机处理则普通重启回 Android；不写分区），物理电源仍为最终兜底。
- 独立 `omarchy-rescue.img`：
  - 复用同一固定内核/DTB；initramfs 进入只读救援模式，仅提供 NCM 固定状态、根分区只读检查、只读挂载诊断、明确确认后的普通重启；不提供 shell、任意命令、文件写入或分区管理接口。
  - 用于根分区损坏、挂载失败、内核更新失败后的诊断与恢复入口。
- OTA 兼容性：
  - LineageOS OTA 可能更新 `boot`/`recovery`/`dtbo` 等分区；每次 OTA 后记录新的启动相关分区散列并重新校验原 DTBO/DTB 配对，再决定是否启动 Linux。
  - Linux 根分区不写入 Android 启动分区；OTA 不应识别或触碰 `linux` 分区，但仍需实机验证。

### 5.2 Phase B：本机开机选择菜单（独立研发门槛）

需求是实现开机选择系统且仍保留独立 Recovery/Fastboot。当前不建议将 Phase B 作为首次持久分区的前提，原因与候选方向：

- **不可采用/不优先**：
  - 修改 ABL/XBL/GPT 启动链作为第一阶段实验（高风险、无本机源码/回退证据）；
  - 占用 Recovery 作为 Linux/启动菜单（违反保留独立救援入口）；
  - 无保护地反复改写 `boot` 分区切换系统（OTA、掉电、线刷恢复风险高，非原子）。
- **研究方向（均未验证）**：
  1. `boot` 分区放固定 boot selector，selector 内核启用并验证 KEXEC；LineageOS 原 boot 载荷按哈希保存在小型独立分区或可验证存储中，由 selector kexec 启动 Android 或 Linux。前提是解决 Android DTB/DTBO 交接、Magisk/AVB 修改保留、kexec 可用性和掉电恢复。
  2. 固定 U-Boot/EFI 第一级加载器 + extlinux 菜单（内核/initramfs 存于 Linux 根），再链式启动 Android 载荷。需要审查外设、显示、USB、电量、启动时间和安全性。
- 任何 Phase B 候选必须满足：默认超时回到 Android、选择失败可物理按键进入 Fastboot/Recovery、整机断电不破坏 `boot`/`recovery`/`dtbo`/`super`、OTA 后仍可恢复。

## 6. 数据迁移与分区执行前置

### 6.1 空间分支

1. **空闲区足够（已实测排除）**：P0 测量显示 `sda` 空闲为 0、`userdata` 直抵最后可用 LBA 62,201,850，不存在无需缩容即可容纳 `linux` 的连续空闲区；其余 LUN 的 121.69 MiB 名义间隙均落在厂商零类型 `last_parti` 占位内。该分支不适用。
2. **需要缩小 userdata（唯一可行路径）**：这是破坏性且数据风险最高的路径，必须先满足：
   - 完整备份 `/data` 用户文件到足够大的外部介质，并做抽样/完整可读性验证；
   - 明确 Android 加密数据在重建较小 `userdata` 后的恢复流程（密钥、应用数据、SELinux/权限）；普通 raw 加密分区镜像不能直接当成可缩小恢复方案；
   - 重新创建 `userdata` 需保持 LineageOS 的 F2FS/加密配置，并在恢复后验证应用数据、登录状态、Recovery 进入和 OTA；
   - **在上述迁移流程完成验证前，不缩小 `userdata`**。如果无法保证数据恢复，就应保持 `userdata` 不变，改用空闲区/较小 Linux 分区或外置存储方案，而不是冒险执行。

### 6.2 GPT 修改的强制步骤（未来单独执行计划，不在本轮）

- 只读采集主/备份 GPT、保护 MBR、所有 LUN GPT、扇区大小和分区布局，保存两份独立副本并校验 CRC/哈希。
- 在电脑上的磁盘镜像中先演练 GPT 修改：缩小 `userdata` 条目、增加 `linux` 条目、保持其他条目字节不变；用独立解析器核对 LBA、CRC、按名称/类型查找和边界（已完成，见 [P3 分区计划](p3-gpt-plan.md)）。
- 执行前再次校验八个启动相关分区备份、完整 GPT 备份、用户文件备份和已知可用的物理按键/Fastboot/Recovery 入口。
- 任何时刻不写入 `boot`、`recovery`、`dtbo`、`vbmeta*`、`super`；不修改 LUN 数量/大小；不在 `linux` 分区外创建文件系统。
- GPT 写入后先验证分区表和原系统启动、数据、Recovery/Fastboot，再单独授权在该分区创建 ext4/安装 Linux。

## 7. 恢复体系

| 故障/风险 | 恢复目标 | 方案 |
| --- | --- | --- |
| 普通重启不想进入 Linux | 回到 Android | Phase A 的 `boot` 分区保持原样；直接重启/正常开机进入 LineageOS |
| Linux 启动镜像损坏/更新失败 | 回到可启动状态 | 电脑保留上一版已校验 `omarchy-boot.img` 与 `omarchy-rescue.img`；用 `fastboot boot` 旧镜像，不写设备分区 |
| Linux 根分区损坏/无法挂载 | 只读诊断并恢复根文件系统 | 自动进入 `omarchy-rescue.img` 或手动 fastboot boot 它；NCM 只读状态/检查，不自动修复；从电脑/外置已知良好 rootfs 备份恢复，Linux 分区单独写入前需明确确认 |
| Linux 内核/用户空间卡死 | 重新启动回 Android | 物理电源键长按；Phase A 正常启动仍为 Android；G4/持久内核超时不能保证从内核死锁恢复，物理电源是最终兜底 |
| 需要进入原 Recovery/Fastboot | 保留救援链 | 原 recovery/boot sboot 分区未改；需先通过物理按键进入 Recovery/Fastboot 的实测（当前仅软件入口已验证） |
| LineageOS OTA 更新了 boot/recovery/dtbo | Android 与本机 Linux 启动都可恢复 | OTA 后比对启动分区/DTBO 散列；DTBO 改变则先用原备份检查/重新审查 Linux 启动镜像，不直接启动 Linux |
| GPT 损坏/位置错误 | 避免永久砖机 | 编辑前保存主/备份 GPT 与保护 MBR，验证物理按键/Fastboot/Recovery；把 EDL/QDL 恢复能力作为独立门槛验证；未验证前禁止执行分区修改 |
| userdata 缩小失败/数据丢失 | 恢复 Android 用户数据 | 仅使用已验证的文件级备份/恢复路径；不能在未验证恢复的情况下执行缩容；保留原分区备份或不做该操作 |
| 救援 initramfs 不可用 | 回退 | 原 Recovery/Fastboot 或电脑 `fastboot boot` 原备份 Recovery；不依赖 Linux 根分区内的救援工具 |

备份清单（执行任何分区修改前必须齐备）：

1. 原 8 个启动相关分区备份及散列（已有，需复核）。
2. 主/备份 GPT、保护 MBR、完整 `by-name`/LBA/LUN/块大小报告（只读采集后补齐）。
3. `super` 布局/元数据记录（不改写；验证修改前后一致）。
4. 用户数据完整备份与恢复验证（按第 6 节；不能用“分区镜像存在”代替可恢复验证）。
5. 固定 Linux 内核/DTB/initramfs/`omarchy-boot.img`/`omarchy-rescue.img`、构建报告和散列，以及两份独立副本。
6. 匹配 LineageOS/Recovery/固件的离线材料与来源记录（validation.md 前置项尚未全部完成）。

## 8. 分阶段门槛与授权

| 门槛 | 工作 | 是否破坏性 | 当前状态 |
| --- | --- | --- | --- |
| P0 只读测量与备份 | 读取 GPT/LUN/扇区/对齐/空闲区/`super` 元数据、`/data` 使用量；补齐物理按键 Rescue/Fastboot 实测；确认 EDL/恢复能力；冻结分区计算 | 否 | **存储测量与物理入口（Fastboot/Recovery）已完成**；**EDL 可进入但救援不可用**（Code 39、无工具/firehose，见 [EDL 确认](p0-edl-rescue.md)） |
| P1 持久内核与 initramfs 离线原型 | 从固定内核构建启用 UFS/ext4 的持久内核配置；审查与基线差异；实现/静态校验持久 PID1、root 分区白名单和只读 rescue；主机/QEMU/镜像测试；不放宽现有诊断镜像校验 | 否 | **离线原型已完成**：内核配置契约、编译、内嵌配置与符号复核通过；PID 1 与 rescue 归档静态检查通过，24 项主机纯函数检查通过，两个 boot-v2 镜像已封装；97 项回归通过；**未实机运行**、根分区未 provision |
| P2 无内部改动的持久化演练 | 可选先以外部 USB 存储的 ext4 根验证 `fastboot boot` 持久挂载、重启、rescue 和 Android 返回；若外部存储方案不可行则用主机/QEMU 验证并明确限制 | 否 | **已完成首轮**：4 次 `fastboot boot` 均自行回到 LineageOS，八个启动分区零变化；45 s 对照实验证明保持时长由 PID 1 的编译常量控制。外部 ext4 根与真正的根挂载仍未验证 |
| P3 数据迁移准备 | 若需缩容 userdata：完成并验证数据备份、加密/恢复方案；生成独立人工审查的精确扇区/命令计划与回退脚本；明确授权 | 只读/外部写入 | **方案与离线演练已完成**：精确扇区与 CRC 处理已固化（`userdata` 2,883,584–32,505,855；`linux` 32,505,856–62,201,850），真实转储副本上的修改与独立复核通过，15 项回归；备份/恢复演练方案已定量（两份 ≥64 GiB 独立介质）。**备份与恢复未执行**；应用数据在新 `userdata` 上能否解密未证；GPT 写入上下文未审查 |
| P4 内部分区与 Linux 安装 | 写入 GPT 新条目/必要时缩小 userdata、创建 ext4、安装/恢复 Omarchy 根、验证 Android+Recovery+Fastboot+Linux 可逆闭环 | **是** | **分区层已执行**（2026-12-29，单独授权）：GPT 35 条、`userdata` 113 GiB 重建、Android 正常启动；**`linux` 未格式化、根未安装**，见 [P4 执行记录](p4-partition-execution.md) |
| P5 Omarchy Mobile 完整性 | 桌面/显示合成、触摸/键鼠、Wi-Fi/蓝牙/蜂窝、音频、电源/充电/休眠、更新/回滚、加密策略；完成真实日常使用验收 | 否/视驱动 | 未开始 |
| P6 本机启动菜单 | 单独设计并验证 KEXEC/U-Boot/selector 方案、默认 Android、掉电和 OTA 兼容 | 是（写 boot 等） | 未立项/未授权 |

任何门槛都不自动解除 `flash_allowed=false` 或 `partition_edit_allowed=false`；P4/P6 必须逐项人工批准。

## 9. 验收标准

- Android：原 LineageOS 正常启动、Recovery/Fastboot 物理与软件入口可用、用户数据（若迁移）完整可读、OTA 后启动链可恢复。
- 分区：仅新增 `linux`（以及必要时的 userdata 调整）；其余 GPT 条目、启动/救援分区、dtbo、vbmeta、super 与原备份一致。
- Linux：`fastboot boot omarchy-boot.img` 稳定挂载 `linux` 根，重启/断电阻断后仍能回到 Android；`omarchy-rescue.img` 可诊断/只读检查且不触碰 Android 分区。
- 数据安全：Linux initramfs 拒绝非目标 block 设备；不自动挂载 Android 分区、不内部 swap、不自动 fsck 修复；加密需求达成或有明确风险接受。
- 显示/图形：G4 已验证路径在持久根上重复通过；完整 Omarchy 桌面其他硬件与电源功能通过后才称为可用系统。
- 回退：每个阶段都保留已校验的已知良好镜像/备份，并完成至少一次失败演练（错误 root UUID、只读损坏盘、强制断电重启）。

## 10. 待实测与待决策

1. ~~真实 GPT、UFS LUN 边界、逻辑/物理扇区、`userdata` 起止 LBA 与可用空闲空间~~ — 已由 [P0 测量](p0-storage-measurement.md) 完成：`userdata` LBA 2,883,584–62,201,850，`sda` 空闲 0，GPT 无可用余量。
2. `userdata` 实际使用量（已测 16.342 GiB）、外部备份介质容量与可验证的 Android 数据迁移方案。
3. 物理按键进入 Recovery/Fastboot 的可靠组合与实测；EDL/QDL 救援是否可用。
4. Omarchy Mobile 对 apollo 的具体用户空间/Arch ARM64 软件包支持情况；当前 G4 仅证明自定义最小 Wayland/GPU 路径。
5. 是否接受 Phase A 需要电脑 `fastboot boot` 作为中期方案，还是必须等 Phase B 本机菜单。
6. 根分区是否必须 LUKS2 加密；加密与 NCM/键盘解锁、rescue 恢复的交互。
7. 内核启用 UFS/块层后对存储、功耗、发热、休眠和现有 G4 显示/NCM 的回归验证（P1 已构出该内核，回归仍待 P2 实机/演练）。

## 11. 关联文档

- [P0 只读存储测量](p0-storage-measurement.md)
- [P0 物理按键入口实测](p0-physical-rescue.md)
- [P0 EDL/QDL 救援能力确认](p0-edl-rescue.md)
- [P1 持久内核：启用内部存储的离线构建](p1-persistent-kernel.md)
- [P1 持久 initramfs 与启动镜像](p1-persistent-initramfs.md)
- [P2 实机演练：fastboot boot 与有界返回](p2-rescue-return.md)
- [P3 分区计划：缩容 userdata 与新增 linux（离线演练）](p3-gpt-plan.md)
- [P3 数据备份与恢复演练方案](p3-data-backup.md)
- [本机基线](device-baseline.md)
- [双启动研究](boot-research.md)
- [分阶段验收与恢复](validation.md)
- [G4 通过记录](kms-g4-live-4.md)
- [原 DTB/DTBO 配对与临时启动候选](temporary-boot-candidate.md)
- [禁用内部存储内核构建结果](kernel-storage-review.md)
- [最小 initramfs 与静态检查](initramfs-review.md)
- [来源与待核实事项](sources.md)

结构化机器可读版本：[omarchy-persistent-plan.json](omarchy-persistent-plan.json)。