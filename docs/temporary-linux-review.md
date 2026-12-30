# 保留 DTBO 的临时 Linux 启动：源码与镜像审查

日期：2026-12-28。结论：存在可以继续验证的路线，但没有已验证可启动的实验镜像。本轮未向手机发送命令，也未生成可启动镜像。

## 离线实证

使用本机先前备份的镜像，新增 `scripts/inspect_boot.py` 分析 v2 镜像头、FDT 和 DTBO 容器，原始报告保存在 `local/research/`。

| 项目 | 实测 |
| --- | --- |
| boot / recovery | Android header v2，4096 字节页 |
| 两者基础 DTB | 相同的三个 Kona v2.1 / v2 / v1 DTB；msm-id=0x164，board-id=0 |
| DTB 区段 | 1424944 字节；boot 内偏移 54792192，recovery 内偏移 74346496 |
| 独立 DTBO 容器 | 12 个条目，不是只有 Apollo 一个 overlay |
| 标记 Apollo 的条目 | 索引 1，board-id=<0x2a 0>，134 个 fragment，145 个外部符号 |
| 符号依赖检查 | 145 个符号在三个 Android 基础 DTB 的 symbols 中全部存在；这只是必要条件，不等于 overlay 已应用成功 |
| Recovery 内嵌 DTBO | 5517312 字节，与独立 dtbo 分区前同等长度内容逐字节相同 |
| 原内核与恢复内核 | IKCONFIG 可提取；两者 CONFIG_KEXEC 均关闭 |
| RAM 根支持 | BLK_DEV_INITRD=y、RD_GZIP=y；CMDLINE_EXTEND=y |
| /dev | DEVTMPFS 未启用，不能使用通用 initramfs 的 devtmpfs 挂载假设 |
| USB gadget | CONFIGFS 与 NCM 启用；ACM 未启用，不能预设 USB 串口可用 |
| 内部存储 | UFSHCD 与 UFS_QCOM 内建；仅更换 initramfs 不会自动禁用存储驱动 |

Apollo overlay 索引由 model / board-id 判断，尚未采集本机运行时 dtbo_idx 确认。Recovery 内嵌 DTBO 与独立分区内容相同，不证明任意临时 boot image 的 recovery_dtbo 字段都会被本机 ABL 使用。

## 候选路径

| 路径 | 保留 DTBO 的方法 | 当前结论 |
| --- | --- | --- |
| A：原内核 + 原基础 DTB + RAM Linux initramfs | 沿用已知 Android DTB/DTBO 配对，只更换主机上的 ramdisk 内容 | 优先离线准备最小原生 Linux 环境；不是主线内核，也没有证明 GPU 加速或临时启动支持 |
| B：主线完整 DTB 由 ABL 完全匹配 | 参考 Qualcomm 源码存在完全匹配后不再寻找 overlay 的分支 | 只是待证假设；本机 ABL 来源未匹配，不能靠修改 board-id 就认定生效 |
| C：中间 loader，分别使用控制 DT 与 Linux DT | loader 保留兼容 Android overlay 的入口，后续向 Linux 传入独立主线 DT | 需要开发验证：loader 驱动绑定、内存保留区、运行状态及载荷交接均未证明 |
| 现有 Android 直接 kexec | 依赖现有内核跳转能力 | 已排除当前实现：本机 boot 与 recovery 均未启用 KEXEC |

路线 A 中 Linux 用户空间直接运行于 ARM64 内核，没有虚拟机；不能将“原生”与“主线内核”混为一谈。其用途是先验证 RAM Linux / USB 控制路径。长期 Adreno 650 / Freedreno 目标仍需主线内核路径或另行验证兼容的图形栈。

## 源码审查结果与边界

- LineageOS 设备配置继承 sm8250-common：v2 头、独立 DTBO、boot 中 DTB，以及 Recovery 内嵌 DTBO，与本地镜像结构一致。下载的分支当前提交不是已证明的本机原构建提交。
- Apollo 主线 packages 固定为 `4c52c8bc8f8bd23a0e31dcd944a15f838777c3e2`；APKBUILD 指向内核标签 apollo-7.1.0-r12，本轮解析到 `a56a2fc569790472b10ec1b4e7e5cc4e858b37fd`。已读取该提交的 Apollo DTS、SM8250 DTSI 和部分启动代码。
- 主线 Apollo DTS 本身有完整 board-id=0x2a、启用 UFS、PMIC NVMEM breadcrumb，以及大量外设节点。原配置内建 UFS 与 breadcrumb，不能直接作为禁止持久写入的最小实验配置。
- Qualcomm 参考 BootLib 存在 `GetSocDtb → CheckAllBitsSet → DtboNeed=FALSE` 路径。此源码来自 SHIFTPHONES，**不等于本机 Xiaomi ABL**；缺少确切来源、硬件匹配条件和本机日志证据，路线 B 仍未成立。
- U-Boot 固定源码具备控制 FDT 与外部 FDT 的选择逻辑，说明可以研究“双 DT”设计；不能证明它接受 Android 下游设备树。通用配置默认包含 UFS、DFU、FASTBOOT_FLASH、自动存储扫描和 EFI 启动，必须先做最小配置及副作用审查。

## 离线构建规格草案

第一候选只生成本地审查产物，不能直接进入实机实验：

1. 逐项校验原备份散列，提取原 kernel、基础 DTB 和镜像头字段；保留 kernel 与 DTB 字节，不使用包含 Magisk / Android init 的原 ramdisk 作为 Linux 根。
2. 使用固定来源、静态链接的 ARM64 最小用户空间与自定义 PID 1，打包 newc cpio + 确定性 gzip。工具链必须支持 Linux 4.19，记录版本和完整来源。
3. RAM `/dev` 用 tmpfs 和明确的 console / null / zero 等字符设备节点；不创建内部块设备节点，不加载 Android init、vold、fsck、swap、包管理或安装服务。
4. 初始 USB 控制路径候选为 configfs NCM；需要独立配置 UDC、网络地址和主机驱动，不能依赖通用 ACM 示例。显示和 shell 输入各有独立验收。
5. 必须审查内核早期存储行为。隐藏节点或不挂载不构成硬件写保护；原内核 UFS 内建，因此路线 A 当前尚未满足严格的内部存储禁写条件。若需要重编译去掉 UFS，必须另行固定匹配源码和配置，再验证设备树与驱动依赖。
6. 采用固定版本的 AOSP mkbootimg 重建 v2 容器，仅写入电脑的 artifacts 目录。不能将镜像头 load offset 当作最终物理地址；还须审查 ABL 对大内核、ramdisk、DTB 的地址调整。
7. 离线解包后核对区段对齐、边界、kernel / DTB 散列、initramfs 文件白名单、可执行架构与动态依赖；无源码缺口、无存储保护缺口才可讨论后续实验。

本轮没有实现打包器、没有下载可刷写成品，也没有运行 fastboot boot。上述规格不是已通过验证的构建说明。

## 后续研究顺序

1. 离线复核内嵌内核配置、RAM 用户空间与 NCM 所需选项；构造 initramfs 文件清单和静态检查器。
2. 从固定源码构建主机侧 dtc / libfdt，再做 Android base+overlay 的离线应用基线；主线 DTB 单独编译后比对。当前只完成符号依赖检查，尚未执行 fdtoverlay。
3. 确认本机 ABL 对临时镜像的 DTB/DTBO 选择行为，优先来源或既有日志证据；不得为了验证猜想直接启动镜像。
4. 审查匹配源码的最小存储禁写内核配置、RAM initramfs 与可恢复控制路径，然后再准备标为“未验证”的本地候选产物。

Ubuntu WSL 存在，但本轮检测仅发现 Python3；未检测到 dtc、fdtoverlay、C 编译器、make、AArch64 GCC 或 clang。本轮没有安装工具。

## 来源

- [AOSP boot header 结构](https://android.googlesource.com/platform/system/tools/mkbootimg/+/refs/heads/android16-release/include/bootimg/bootimg.h)
- [LineageOS apollon 配置固定提交](https://github.com/LineageOS/android_device_xiaomi_apollon/tree/db85210a0ec7607cdfc61abd02f854388a731e2d)
- [LineageOS sm8250 公共配置固定提交](https://github.com/LineageOS/android_device_xiaomi_sm8250-common/tree/b097978d9fd9fa3fab4f237de2e19803602d8b23)
- [Apollo 主线 DTS 固定提交](https://gitlab.nura.eco/royka1/linux/-/blob/a56a2fc569790472b10ec1b4e7e5cc4e858b37fd/arch/arm64/boot/dts/qcom/sm8250-xiaomi-apollo.dts)
- [参考 Qualcomm DT 选择代码](https://github.com/SHIFTPHONES/android_bootable_bootloader_edk2/blob/7d391d8b1059ed48259728cab004ca6f16ee3de2/QcomModulePkg/Library/BootLib/LocateDeviceTree.c)
- [U-Boot 控制 FDT 代码](https://github.com/u-boot/u-boot/blob/ece349ade2973e220f524ce59e59711cc919263f/arch/arm/mach-snapdragon/board.c)

逐文件下载散列见 source-review-lock.json；上游代码保留原许可，本项目未把固件或镜像纳入公开文件。
