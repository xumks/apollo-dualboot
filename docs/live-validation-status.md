# Apollo 无刷写验证

[P0 EDL/QDL 救援确认](p0-edl-rescue.md)：关机后“音量上+音量下+电源”10–15 秒可进入 9008（屏幕黑屏、adb/fastboot 均无设备），Windows 识别为 `Quectel QDLoader 9008 (COM10)`、`USB\VID_05C6&PID_9008`，但驱动为 Code 39（绑定 Quectel `oem330.inf` 5.0.1.2 加载失败）；本机无 QFIL/QPST/fh_loader/`edl` 与 firehose 编程器。**结论：可进入 EDL，但救援能力不可用**。长按电源 20 秒退出后 `sys.boot_completed=1`、`uid=2000(shell)`，八个启动分区散列仍与备份一致（`misc` BCB 按设计变化）。未安装驱动/工具、未使用 firehose、未读写分区。

[P0 物理按键入口](p0-physical-rescue.md)：关机后“音量下+电源”约 12 秒成功进入 Fastboot（15:45:33 关机、15:45:45 检测到 `fastboot`），`getvar` 只读变量与 GPT 尺寸逐项一致（boot/recovery 128 MiB、dtbo 32 MiB、super 9,126,805,504 B、userdata 242,967,621,632 B）；“音量上+电源”成功进入 Recovery（16:03:11 `adb devices` 为 `recovery`、`init.svc.recovery=running`、`fastbootd` stopped、`uid=0`）。两个入口返回后均 `sys.boot_completed=1`、adb 恢复 `uid=2000(shell)`；Recovery 内八个启动分区散列与备份一致（仅 `misc` BCB 按设计更新）。全程未刷写、未擦除、未格式化，也未在 Recovery 内选择任何写操作。

[P0 只读存储测量](p0-storage-measurement.md)已完成：六个 UFS LUN 的主/备份 GPT 与保护 MBR 全部采集，GPT 头与条目 CRC 有效，116 个分区经原始 GPT、`sgdisk --print`、sysfs 三源交叉校验 0 差异。实测 GPT LBA 单位 4096 B；主存储 LUN `sda` 共 62,201,856 LBA，34 个分区连续铺满，`userdata`（LBA 2,883,584–62,201,850）写满到最后一个可用 LBA，**空闲区为 0**；`sdd`/`sde`/`sdf` 的 121.69 MiB 名义间隙全在厂商零类型 `last_parti` 占位内，不可用。`/data` 已用 16.342 GiB、可用 209.937 GiB；`super` 元数据只读记录。八个启动相关分区散列与 2026-12-28 备份逐项一致，本轮未写入分区或 GPT，`flash_allowed=false`、`partition_edit_allowed=false` 不变。Recovery 物理入口与 EDL 确认仍待补。证据见 `local/20261229-153347-327-p0-storage/`，第二份独立副本见 `backups/20261229T-p0-gpt/`。

[P1 持久内核与 initramfs](p1-persistent-initramfs.md)：用固定源码与工具链另行构建了启用 UFS/SCSI/ext4 的持久内核（与基线仅差版本标记与工具链构建号），并实现只认「GPT PARTUUID + ext4 UUID + clean 状态」唯一匹配的静态 PID 1；`omarchy-boot.img`/`omarchy-rescue.img` 各 55,787,520 B，保留原 DTB bundle，归档/ELF/策略静态检查、24 项主机纯函数检查与 97 项回归通过。

[P2 实机演练](p2-rescue-return.md)：经授权仅用 `fastboot boot` 临时启动上述镜像 4 次（未 `flash`/`erase`/`format`）。每次都在约 3 分钟后自行回到 LineageOS 且 `sys.boot_completed=1`，八个启动相关分区散列四次全部不变、与备份一致；把编译期救援窗口改为 45 s 的对照实验使保持时长同步减少 134.6 s（配置差 135 s），证明时长由 PID 1 常量控制而非 Bootloader 超时。`omarchy-boot.img` 在 `root-provision.json` 为空时直接拒绝探测任何块设备。返回后 `/sys/fs/pstore` 为空、dropbox 无 `LAST_KMSG`，日志不可回收；**根分区挂载与 `switch_root` 仍未执行**，磁盘上没有 `linux` 分区。

[G3 动画实测](kms-g3-live.md)通过。Adreno 650 渲染并经 primary plane 80 提交 240 帧，目视确认连续移动和变色。结束后恢复未激活状态，屏幕变黑。自动返回 LineageOS，八项散列一致。

[G4 首轮 Wayland 实测](kms-g4-live-1.md)未通过：`kms-colour-bars` 退出码 153（对应信号 25 / SIGXFSZ），stdout 为空；`drm-query` 与 `kgsl-query` 正常，未进入 Wayland 合成、GPU 提交或显示阶段。180 秒自动返回 LineageOS，八项分区散列与原备份一致，ADB 恢复 `uid=2000(shell)`。

[G4 修复候选实测](kms-g4-live-2.md)仍未通过：候选 `4b31b357…` 的 `SIGXFSZ` 已消除，worker 正常以退出码 1 结束，但 `kms-colour-bars` 在 `gpu-init` 失败（`vk_error=0`、`vk_line=0`、`commits=2`、`keys/motions/clicks=0`），未执行显示提交或输入事件循环。53 份 NCM 采样、0 传输错误、POST 次数 0；观察开始后 211.5 秒自动返回 LineageOS，八项散列一致，ADB 恢复 `uid=2000(shell)`。G4 仍为未通过。已离线增加 `gpu_init_error`、`g4_init_error`、`g4_init_errno`、`g4_connect_error` 独立诊断码并重建新候选 `7036ecc5…`（见 [G4 初始化诊断码候选](kms-g4-diagnostics.md)）。

[G4 诊断候选实测](kms-g4-live-3.md)仍未通过，但已定位具体分支：`gpu_init_error=16`、`g4_init_error=20`、`g4_init_errno=99`（`EADDRNOTAVAIL`）、`g4_connect_error=0`、`commits=2`。Wayland 初始化已走到最后一步，失败发生在绑定 `fe80::a11:0:0:2:8081` 时 NCM link-local 地址尚未可用。51 份采样、0 传输错误、POST 次数 0；210.84 秒自动返回 LineageOS，八项散列一致，ADB 恢复 `uid=2000(shell)`。

[G4 绑定重试候选实测](kms-g4-live-4.md)通过：候选 `fd9808b9…` 的 `kms-colour-bars` 退出码 0，`gpu_init_error=0`、`g4_init_error=0`、`g4_connect_error=0`，六项自动化检查全部为 true；提交 240 帧、240 次呈现，耗时 11957 ms，最大帧间隔 56 ms，7 个像素检查点共 1680 次校验通过；`commits=2`，收到 253 个移动、47 个按键、24 个点击；`display_changed=true`、`restored=true`。46 份 complete 采样、0 传输错误、POST 次数 0；观察开始后 212.2 秒自动返回 LineageOS，八项散列一致，ADB 恢复 `uid=2000(shell)`。结构化记录中的 `visual=not-observed`，画面由像素校验验证但没有额外人眼观察记录；G4 为临时 RAM Wayland 验证，不是桌面，未启动桌面、刷写或修改分区。

持久双系统的离线设计已单独形成：[Omarchy Mobile 持久分区、启动与恢复方案](omarchy-persistent-plan.md)。真实 GPT/LUN/扇区/空闲区已由 [P0 测量](p0-storage-measurement.md) 只读补齐，结论是 `sda` 空闲为 0、必须缩容 `userdata`；`flash_allowed=false`、`partition_edit_allowed=false`，未修改分区或刷写。推荐先用保留原 boot/recovery/dtbo/vbmeta/super 的 `fastboot boot` + 独立 Linux GPT 分区方案，本机开机菜单作为后续独立门槛。

[15 秒变色验证](kms-cycle-live.md)已确认三段实屏画面。Plane 80 恢复后黑屏，DRM 属性回到原值。已自动返回 LineageOS，八项散列均匹配。

## 历史记录

[两秒色条实测](kms-short-display-live.md)已完成一次临时启动。Plane 80 真实提交、恢复及属性回读通过，面板显示与恢复尚未目视确认。

最新实测中 CRTC 184 的七个替代 plane 均通过 TEST_ONLY，首选 primary 80。已自动返回 LineageOS，八项散列一致。真实显示与恢复尚未验证。见 [多 plane 结果](kms-plane-scan-live.md)。

本轮已定位完整前向 EINVAL。plane 58 的 pipe 1 被 CRTC 129 的启动画面占用，目标为 CRTC 184。已自动返回 LineageOS，八项散列一致。见 [实测与日志](kms-stage-window-live.md)。下文为历史记录。

最新实测：七阶段结果为 `[0,0,0,22,22,22,0]`，绑定 plane 后仍 EINVAL；IN_FORMATS 不可用，kmsg 读取 32 条／1974 字节后预算耗尽，未捕获拒绝点摘要。180 秒机制自动返回完整 LineageOS，八个启动分区散列匹配原备份，最终 ADB uid=2000。未真实显示提交、桌面、刷写或修改分区。见 [七阶段实测](kms-plane-live-validation.md)。

最新离线准备：已审查 plane／framebuffer／CRTC 联合校验，补充七阶段独立 TEST_ONLY、有界只读 kmsg 与 IN_FORMATS 元数据查询，重建诊断候选并完成静态校验。本轮未访问手机，新候选未启动，前向 EINVAL 根因仍未确认。见 [离线审查与诊断方案](kms-plane-offline-review.md)。既往实测结果如下。

最新实测：rotation 修正候选的原基线、模式和恢复检查均为 0，完整前向仍为 EINVAL（22）；NCM／DRM／KGSL 正常，180 秒机制自动退出后完整返回 LineageOS，八个启动相关分区散列与原备份一致，最终 ADB uid=2000。未执行真实显示提交、桌面、刷写或分区修改。见 [本轮实测记录](kms-rotation-live-validation.md)。

最新离线阶段：已修正 inactive TEST_ONLY 恢复基线中的 rotation=0 setter，补充基线／模式／完整前向／恢复四阶段诊断并重建候选，静态检查及 68 项回归通过。本阶段未访问手机，新候选未启动，前向 EINVAL 仍待定位。见 [修正及校验记录](kms-rotation-restore-offline-fix.md)。下文保留既往实测历史。

2026-12-28。用户已确认可在手机旁操作按键并保持 USB 连接。

## 已完成

- 只读确认目标仍是 apollo / M2007J3SC，原 LineageOS 24.0 已完成启动，电量 100%。
- 读取八个启动相关分区 SHA-256，均与原备份一致。
- 实测唯一 UDC：a600000.dwc3；当前 Android gadget 的 g1 绑定该控制器。
- 电脑为 Windows 11，DriverStore 已有 Microsoft usbncm.inf 与 UsbNcm.sys；类匹配包含 USB Class 02 / Subclass 0d / Protocol 00。未安装驱动、未修改电脑网络。
- 原 recovery.img 的 SHA-256 为 4c764efb5e03ae758cb72e7cad55580cd48f34a296e11027c92f35f03dcb9359，与备份记录一致。
- Bootloader 实测 product=apollo、unlocked=yes、max-download-size=805306368。
- 只执行内存临时加载原 Recovery，131072 KiB 下载返回 OKAY，Booting 返回 OKAY；未执行任何 flash / erase / format。

## 临时加载与返回闭环已完成

用户完成 Recovery 的 USB 调试授权后，ADB 枚举为 recovery，已只读确认恢复进程及 LineageOS 24.0 恢复环境。运行时 cmdline 和原始 FDT 已保存到本地忽略目录，未公开其中的设备标识。

- 运行时实际选择 dtb_idx=0、dtbo_idx=1，与预期原 Apollo 配对相符。
- 运行时 FDT 为 844888 字节、4073 节点；initrd 范围长度 15353275 字节，与原 Recovery ramdisk 大小一致。这是原 Recovery 的实测，不是实验 Linux 的地址验证。
- 通过普通 ADB reboot 返回原 LineageOS 24.0-20261107-NIGHTLY-apollon，sys.boot_completed=1，bootanim=stopped，boot_id 已改变。
- 返回后再次读取 boot、recovery、dtbo 和五个 vbmeta 分区 SHA-256：八个全部与测试前及原备份一致。
- 最后执行 adb unroot，并实测 uid=2000(shell)，已恢复普通 ADB 权限。

本轮实验 Linux 候选未启动，没有执行刷写或清除操作，没有覆盖 LineageOS 的 boot。

本地证据：artifacts/live-validation/before-stock-tempboot.json、after-stock-tempboot.json、stock-recovery-tempboot.log、stock-temp-recovery-environment.json、stock-temp-recovery-runtime.dtb。可公开摘要见 original-recovery-live-validation.json。

八个指定分区的散列一致，不代表 userdata、cache、misc、PMIC 等所有状态完全无变化。普通 Recovery/Android 启动可能产生正常日志，本轮不作整机所有字节未变保证。

## 新增的启动参数证据

原 Recovery 的实测 cmdline 包含 Bootloader 追加的 block2mtd / mtdoops 日志参数，因此仅编辑镜像头 cmdline 不能排除这类附加参数。存储禁用候选的 MTD/block2mtd 路径仍须保持关闭；该候选尚未实际启动。本次没有据此放开实验部署门槛。

## 下一步顺序

### 最新实测：修订 TEST_ONLY 仍受阻，恢复 rotation 错误已定位

NCM 快照已采集，前向和恢复检查均为 EINVAL（22）。已核实恢复请求的 rotation=0
违反固定 DRM 核心 setter 校验；前向 rotation=1 合法，前向拒绝原因仍未确认。
bit 29 是内核允许的厂商模式标志，不应盲目清除。
180 秒自动返回、完整 LineageOS 和前后八分区散列复核均通过，ADB uid=2000。
未启动显示候选、模式切换、桌面或刷机；条件式后续／刷机门槛未通过。
见 [实测与定位](kms-revised-live-validation.md) 及 [快照摘要](kms-revised-live-validation.json)。

### 最新离线修订：补充 TEST_ONLY 诊断，未启动

已核验 9 个固定内核源码文件并审查 SDE mode、plane、framebuffer 和原子属性。
诊断候选增加 encoder 路由优先、显式 non_sec／零旋转请求、时序及属性原值／请求值快照。
真实提交分支已编译移除，--display 拒绝检查通过；NCM 和 180 秒退出保留。
静态检查、68 项回归及重复构建通过。本轮未访问手机，未证明 EINVAL 已解决。
详见 [离线审查](sde-einval-offline-review.md) 与 [源码索引](sde-einval-source-audit.json)。

### 最新实测：TEST_ONLY 前向受阻，未进入显示提交

NCM、DRM/DSI、KGSL 正常。前向原子检查被驱动以 EINVAL（22）拒绝；诊断版
独立执行的恢复 TEST_ONLY 成功（0）。没有真实模式提交或恢复，也未启动显示候选、
桌面、刷写或修改分区。两轮均靠 180 秒计时器自动回到完整 LineageOS，前后八分区
散列全部一致，最终 ADB uid=2000。当前应停在离线 SDE 配置审查阶段。
详见 [实测记录](kms-test-only-live-validation.md) 和 [结果摘要](kms-test-only-live-validation.json)。

### 最新准备：KMS 色条候选已完成离线构建，未启动

已准备独立 TEST_ONLY 和 3 秒显示／恢复候选，保留 NCM、180 秒退出和原 dtbo。
68 项回归及主机隔离测试、pitch 自检、ELF／归档／镜像校验和重复构建检查通过。
本轮没有访问手机或执行显示 ioctl。未占用管线前提及恢复路径仍需日后实机验证。
详见 [色条验证准备](kms-colour-bars-preparation.md) 和 [候选报告](kms-candidate-validation.json)。

### 最新实测：Adreno 650 离屏 GPU 路径通过

离屏候选首次实测通过：Turnip Adreno (TM) 650 完成 8×8 清屏、复制和 64 个
RGBA 像素读回，三个 worker 均退出码 0，无超时或截断。NCM 持续可读，全程
没有发送返回请求，180 秒计时器自行返回原 LineageOS。前后八个分区散列全部
匹配原备份，dtbo 保留，最终 ADB uid=2000。

没有切换屏幕模式、启动桌面、刷写或修改分区。这是最小离屏 GPU 命令路径验证，
不外推到着色器、扫描输出、桌面或性能。详见
[实测说明](graphics-offscreen-live-validation.md) 和 [机器可读证据](graphics-offscreen-live-validation.json)。
以下为此前阶段历史记录。

### 最新实测：查询候选通过，离屏未启动

修复 cpio 父目录顺序和 Bionic/Scudo 与地址空间限制的冲突后，GNU 静态查询
候选已通过 NCM /graphics、DRM/DSI 和 KGSL 查询：1080×2400 四个刷新率模式、
GPU ID 650，两个 worker 均正常退出。仅 GET 观察，180 秒自动退出后返回完整
LineageOS；三轮前后共六次八分区散列全部匹配备份，最后 ADB uid=2000。

没有启动离屏候选、提交 GPU 命令、刷写或修改分区。详见
[查询实测记录](graphics-query-live-validation.md) 和 [机器可读摘要](graphics-query-live-validation.json)。
以下为此前阶段的历史状态。

### 最新图形构建：运行库与两个候选的离线验证完成

已从固定 Mesa 提交构建 Turnip KGSL 运行库，暂存完整 arm64 ELF 依赖闭包，
接入独立 worker 和 NCM /graphics，生成查询／离屏两个候选。64 项 Python 测试、
原生监督器／HTTP 回归、AArch64 用户态装载／PID1 拒绝检查和重复打包均通过。

没有启动手机镜像、刷写或修改分区；原 NCM-only 镜像及 dtbo 保留。
当前仍不声称实机显示或 GPU 加速成功。详见
[构建与候选说明](graphics-runtime-candidate.md) 和 [机器可读摘要](graphics-build-validation.json)。

### 图形阶段：离线审查与准备完成，尚未临时启动

已只读采集 Android 的 KGSL/SDE、面板和固件信息，备份校验 7 个原 GPU 固件，
固定图形源码/UAPI 并编译静态诊断工具及离屏 Vulkan 目标文件。NCM／180 秒退出
源码和已测试镜像不变；现有 dtbo 不变。没有生成或启动图形候选，没有刷写或分区修改。

图形运行库、独立 worker／NCM 图形结果端点和实际 modeset 程序仍需实现，
不能把这次离线准备记为显示或硬件加速成功。
详见 [图形验证准备](graphics-temporary-validation.md) 和 [离线证据](graphics-review.json)。

### 最新实测更新：HTTP 确认及 180 秒自动退出均通过

修复为读取完整 HTTP 请求头，写出响应后先发送 TCP FIN，有限等待客户端关闭，
再解绑 USB。独立一次临时启动已收到完整返回确认，并返回原 LineageOS。

另一次临时启动全程只发送 GET：53 次状态采样记录倒计时从 177 降至 0，
POST 次数为 0，随后手机自行返回 LineageOS。监测器启动约 212 秒后，
Android 报告启动完成；180 秒从 PID1 启动计算，不包含 Android 后续启动时间。
两轮前后八个启动相关分区散列全部匹配原备份，包含 dtbo，最终 ADB uid=2000。
本轮没有刷写或修改分区。51 项 Python 测试和原生主机协议测试通过。

最新机器可读记录：`ncm-exit-live-validation.json`。以下是此前阶段的历史记录。

### 后续实测更新：临时 Linux NCM 已运行

已用 `fastboot boot` 临时启动独立 NCM 验证镜像；NCM 状态端点实测报告
`4.19.325-cip136-st20-perf-apollo-ram-review`、RAM 根文件系统、0 个块设备、
UDC configured。发送返回请求后，原 LineageOS 已完成启动；返回 HTTP 确认
未完整收到，不能将其记为已验证。180 秒自动退出也未独立实测。

启动前后八个指定分区散列全部与原备份一致，包含 dtbo；ADB 已恢复 uid=2000。
没有执行刷写或分区修改。详见 `ncm-live-validation.json` 和 `ncm-validation.md`。
以下顺序记录为此前规划；NCM 临时启动阶段现已完成，持久部署仍未具备条件。

1. 原 Recovery 的临时加载与返回 LineageOS 闭环已通过；不外推为实验内核可用。
2. 基于实测 UDC、主机类驱动和明确的实验 USB 描述符，准备单独的临时 NCM 验证配置；保留现有离线审查候选不变。
3. 为实验候选补齐可观测状态与退出/救援步骤，完成检查后再安排无刷写验证。
4. 当前没有双启动菜单，持久刷入仍未满足条件。
