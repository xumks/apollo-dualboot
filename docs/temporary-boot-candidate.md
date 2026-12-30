# 原 DTB/DTBO 配对、早期写入审查与候选启动镜像

日期：2026-12-28。已完成离线封装和静态校验；**没有执行候选镜像，没有对手机发送命令，没有刷入或修改任何手机分区。**

结论：候选容器与固定组件的静态检查通过，但尚未确认可启动或可部署。用户提出的“确认可行后刷入”条件尚未满足，当前部署决定为 **不刷入**。

## 候选组成与固定输入

| 项目 | 结果 |
| --- | --- |
| 本地文件 | artifacts/boot-review/candidate-a/apollo-ram-review-UNTESTED.img |
| 类型 | Android boot header v2，4096 字节页 |
| 文件长度 | 55721984 字节，约 53.1 MiB |
| SHA-256 | 177c14e16fb0521f75601b170f25b9ccca5728ebcdc01fb682ad5cb4d970aaef |
| kernel | 上阶段已校验、禁用存储驱动的原始 ARM64 Image |
| ramdisk | 已校验的最小静态 PID 1 initramfs，未加入 NCM 运行启用文件 |
| DTB | 从本机已校验 boot 备份提取的完整三个原 DTB，字节不变 |
| DTBO | 候选内不嵌入 Recovery DTBO；保留手机原 dtbo 分区，不使用新生成 overlay |
| 头字段 | 原 kernel/ramdisk/tags/DTB 地址、空 board、OS 元数据保留 |
| 封装工具 | 官方 AOSP mkbootimg 固定提交 d2bb0af5ba6d3198a3e99529c97eda1be0b5a093 |

封装/解包源码逐文件散列见 boot/mkbootimg-lock.json。只走 v2 封装路径，未调用 GKI 签名或 AVB 工具，未复制原分区尾部数据。legacy image-id 检查只是格式一致性检查，不是镜像真实性、设备接受能力或部署许可证明。

## 原配对离线验证

使用固定内核源码中的 libfdt，在主机上将**备份中的原 Apollo overlay**分别应用到三个原基础 DTB：三组均成功，合并后节点数为 4072、4072、4025。报告同时记录了 USB、显示、充电和电量计相关兼容节点。

这证明测试中的 libfdt 可以解析并解决这些原始配对的 fixup，不证明本机 ABL 实际选择了哪组 DTB/DTBO，也不证明硬件驱动初始化成功。测试输出仅是电脑文件，未写入手机。

上一阶段重新生成的 Apollo overlay 与备份有结构差异；本次候选直接保留原 DTB/DTBO 配对，不依赖该新 overlay。普通 boot 头中不加入 recovery_dtbo，避免把“Recovery 可带内嵌 DTBO”误当作本机临时 boot 一定支持的机制。

后续原 Recovery 基线测试已实测通过内存临时加载和返回原 LineageOS，运行时选择 DTB=0/DTBO=1，往返前后八个启动分区散列一致。此结果只适用于原 Recovery；实验候选的地址布局、NCM 与驱动功能仍未验证，不能据此刷入。见 [实机基线验证](live-validation-status.md)。

## 启动早期写入路径

审查固定源码的 init/main.c、PMIC 充电/电量计、重启原因、pstore、PIL/子系统固件与 usermode-helper 路径。报告包含相对路径、行号和文件散列；这是选择性审查，不是完整调用图或形式化证明。

| 路径 | 离线发现与边界 |
| --- | --- |
| 内核驱动 initcall | 可以发生在 initramfs PID 1 启动前；PID 1 的块设备 inventory 检查覆盖不到此前副作用 |
| UFS/MMC 等块存储 | 候选配置与已完成的链接检查均显示被禁用；不等于所有硬件非易失状态均不可写 |
| FG Gen4 | 保留的 PMIC SDAM/NVMEM 状态写入路径，与 UFS 用户数据分区不同 |
| SMB5 | 充电器 probe / 配置会写 PMIC 控制寄存器；不能通过禁用磁盘消除这些操作 |
| 重启/故障路径 | 保留的重启、panic notifier、启动原因和固件接口可能改变 PMIC/共享状态，是否执行取决于事件和板级状态 |
| ramoops/pstore | 保留 RAM 日志；部分可跨暖重启留存，不是 UFS 文件系统 |
| PIL/子系统固件 | 有固件加载、认证/复位、子系统重启等调用；不能从无块设备推导出固件无副作用 |
| 用户态 helper | 配置的静态 helper 路径为空，initramfs 不包含模块或固件 helper；仍可能有固件缺失/超时造成驱动不就绪 |
| Bootloader / 安全固件 | 没有已匹配本机 Xiaomi ABL 的确切源码与运行证据，不能排除内核之前的持久状态更新 |

因此 `no_persistent_write_guarantee=false`，不能声称本候选在所有启动阶段绝对不写入。为维持原有电源代码，本轮没有关闭 PMIC 充电/电量计路径；需要先明确可接受范围并继续审查，不能仅靠隐藏块节点或 `ro` 参数给出保证。

## 地址与启动参数审查

保留了原头字段：kernel 0x8000、ramdisk 0x1000000、tags 0x100、DTB 0x1f00000。候选各组件均不大于原备份对应区段；原始 ARM64 Image 的 text_offset=0x80000、flags=0xa 也被保留。

ARM64 头声明的 image_size 从原 64675840 降为 64593920 字节。这个内存足迹检查比单纯比较文件大小更充分，但仍不是运行时内存分配证明。

**若把 boot 头的数值直接当作最终物理地址，会看到 kernel 与 ramdisk/DTB 区间重叠。原备份也如此。** 参考 Qualcomm 代码会重新计算保留区及加载地址，但它不是确切的本机 Xiaomi ABL；此处仍为部署阻断项，不能靠静态算术消除。

候选参数在 boot/candidate-plan.json 固定：保留必要的平台/USB/内存参数，移除 Android fstab、init-fatal-reboot-target 与 loop 分区参数，增加 rdinit=/init、ro、panic=0。panic=0 用于避免沿用原配置的立即 panic 重启设定；不能保证固件或 watchdog 不另行复位。`ro` 也不构成硬件写保护。原有 lpm_levels.sleep_disabled=1 仍保留，因此未承诺深度休眠行为。

## 静态校验结果

- 独立 v2 解析器检查头版本、区段边界、对齐、零填充、尾部长度和 legacy image-id。
- 组件逐字节比对固定的候选 kernel、原 initramfs 和原 DTB bundle。
- 复核头地址、OS 元数据、候选命令行与尺寸约束。
- 官方 AOSP unpack_bootimg 再次解包，三个组件与输入逐字节一致。
- 两次独立封装输出 SHA-256 一致。
- 46 项离线测试通过，包括损坏区段、额外尾部、错误地址/元数据、错误组件及部署状态回归测试。

这些通过项只描述容器和已检查的组件。检查器仍返回 **2** 表示结构合格但部署阻断；即使全部静态项通过，也保持 runtime_ready / deployment_allowed / hardware_validated 为 false。

## 为什么当前不刷入

1. 本候选没有经过临时启动、USB 枚举、显示/充电和返回原 LineageOS 的实机验收。
2. NCM 的 VID/PID、已确认 UDC 及运行启用文件仍缺失；PID 1 默认停留在阻断状态。
3. 手机只有单个 boot，当前没有双启动菜单。将此镜像刷入 boot 会替换原 LineageOS 启动内核，不满足“保留现有 LineageOS、开机选择系统”的目标。
4. 本机 ABL 的临时加载/地址处理和启动早期持久状态写入边界尚未闭合。

已备份镜像与可进入 Recovery/Fastboot，不等于这个候选已能无损启动或恢复。下一阶段应先解决临时加载和非刷写验收方案，再讨论持久引导；本轮不以实际启动或刷入来试错。

## 工程入口

- boot/check_pairs.py：仅在 Linux 主机执行 libfdt 配对测试。
- boot/audit_early_writes.py：选择性源码证据与写入范围分类。
- boot/build_candidate.py：在电脑封装候选并调用 AOSP 解包交叉检查。
- boot/check_candidate.py：独立静态检查，预期部署阻断退出码 2。
- docs/boot-original-pairs.json、boot-early-write-audit.json、boot-candidate-report.json、boot-candidate-summary.json：复核报告。

原始内核、备份、候选镜像及第三方工具源码仍在本地 Git 忽略目录；项目没有新增任何刷写或启动设备的脚本。
