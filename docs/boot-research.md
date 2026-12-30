# 双启动研究

## 初步结论

本机非 Pixel A/B 布局，不能借用另一槽位。先保留全部现有分区和引导组件，研究设备专用 RAM 启动。最终启动菜单仍是未解决的研发任务。

2026-12-28 离线审查补充：现有 boot / recovery 内核 KEXEC 未启用；优先评估原内核、原 DTB 配合最小 RAM Linux 用户空间。该路线保留原 DTBO 配对，但因 UFS 驱动内建，尚不满足内部存储禁写要求。主线完整 DTB 匹配和双 DT loader 仍为独立待证方案，详见 [临时启动审查](temporary-linux-review.md)。

| 路径 | 当前判断 | 进入下一步的证据 |
| --- | --- | --- |
| Bootloader 临时载入 Linux Android boot image | 首选调查路径，未验证支持 | 匹配镜像格式、DTB、DTBO、内存布局；设备实测；内部存储禁写 |
| 独立 Linux loader / kexec 菜单 | 候选研究，不是现成 Android 双启动方案 | 能分别启动原有 Android 和 Linux；固件复位、显示及输入正常；回退可靠 |
| Recovery 充当启动菜单 | 不作为当前方案 | 会占用独立救援入口，违反当前保护目标 |
| 修改 ABL / XBL / GPT | 第一阶段排除 | 不作为启动实验前置条件 |

社区 apollo Linux 工程提供设备树、内核与固件方向，但并未证明本机双启动可用。其说明指出 Android dtbo 与主线 DTB 可能冲突，并建议独立安装时修改 dtbo；本项目不能照做。须先查明临时镜像能否在不修改现有 dtbo 的情况下获得正确设备树，否则暂停本机启动实验。

## RAM 启动镜像要求

- 审查并固定内核、设备树、initramfs 的来源提交和 SHA-256。
- 不运行分区、格式化、自动安装、fsck 修复、固件更新或 Android 数据解密流程。
- 初始内核禁用 UFS / 内部块设备写入路径，或采用经审查、实测有效的只读保护；initramfs 不挂载内部文件系统，不启用 swap。
- 以 RAM 根文件系统启动，不依赖被 Android 加密的 userdata；先 USB gadget 控制台，后桌面。
- 临时启动前已有离线救援材料；故障后可通过按键进入 Fastboot / Recovery。

## 图形与外设

目标是 MSM DRM + Adreno 650 + Mesa Freedreno 的原生硬件加速；Turnip/Vulkan 单独验证。GPU 固件来源与再分发许可必须检查。成功标准包括 renderer 指向 Adreno、无 llvmpipe/software fallback、实际渲染与稳定性测试通过，不能仅以显示桌面判定。

USB gadget（电脑连接）与 USB host（OTG 键鼠）分开验证；切换 host 时 ADB/USB 网络可能消失。必须准备本机输入或其他控制路径。蓝牙键鼠作为独立验收项，不能从 Android 下正常工作推断 Linux 已支持。

Omarchy Mobile 是后期用户空间目标，不是当前启动前提。先得到可复现的原生 Linux，再评估 Arch ARM / Omarchy 软件栈与触屏界面。

后续持久分区、启动与恢复设计见 [Omarchy Mobile 持久分区、启动与恢复方案](omarchy-persistent-plan.md)：建议先以不做 A/B 槽位假设的 `fastboot boot` + 独立 Linux GPT 分区落地持久根，保留原 boot/recovery/dtbo/vbmeta/super；本机开机菜单仍作为独立研究门槛，不修改 ABL/XBL/GPT 启动链或占用 Recovery。
