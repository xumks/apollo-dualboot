# 禁用内部存储驱动的内核：离线构建结果

日期：2026-12-28。**已完成源码固定、最终配置解析、完整离线编译和选定符号检查；没有操作手机，也没有运行目标内核或 initramfs。** 只执行了主机构建及检查工具。

可以确认的是：本候选在配置及链接层面移除了所检查的内部存储能力，并保留了 USB NCM、厂商显示与电源管理代码。不能离线确认实际 USB 枚举、画面、充电、温控及休眠无回归。

## 固定输入与构建

| 输入 | 固定值 |
| --- | --- |
| 内核 | LineageOS android_kernel_xiaomi_sm8250，6b34d24765327d746074c8e53b5ad0d24a51acc7 |
| 源码归档 | 209732569 字节，散列见 kernel/source-lock.json |
| 原配置 | 从已校验的本机 boot 备份 IKCONFIG 提取 |
| 候选配置 | kernel/configs/apollo-ram-review.config，经该源码的 olddefconfig 解析 |
| 候选配置 SHA-256 | 9ad5bf22cd0da5a5ede8182dc363998ce46a073a2ec2749be51a9a6028beb9aa |
| 工具链 | 官方 Clang 22.0.2 / r596125，快照 eee65fafaf32761c5372473f0d4bcade91e3c7d0 |
| 工具链散列 | kernel/toolchain-lock.json，独立于源码归档 |
| 构建计划 | kernel/build-plan.json |
| 内核源码补丁 | 无；使用固定源码，仅改变候选构建配置 |

候选工具链的 Android 构建编号是 **15682573**，原备份记录是 **15071444**。两者 LLVM 提交相同，但工具链二进制构建编号不同；此差异被明确锁定，**不声称逐字节复刻原内核**。未降级为 NDK Clang 19，也未为通过编译关闭 LTO/CFI。

主机是 Ubuntu 24.04 WSL；本轮在该主机环境安装了构建依赖，未安装或替换主机内核。源码和工具链解压到 WSL 用户的持久缓存；实际包版本、命令、环境、编译器及 linker 散列留在 artifacts/kernel-review。

## 配置保护检查

| 项目 | olddefconfig 后结果 |
| --- | --- |
| UFS 及其专用 PHY | 禁用 |
| MMC / NVMe / MTD / ATA 等 | 禁用或原先即未启用 |
| SCSI 磁盘/直通、device mapper、loop / ram / zram | 禁用 |
| USB host mass storage / gadget mass storage | 禁用 |
| NCM / configfs / DWC3 必需项 | 全部内建，无缺失或仅为模块的项 |
| 显示保护项 | 17 项原有启用值保留 |
| 电源保护项 | 66 项原有启用值保留 |
| USB 共享保护项 | 97 项原有启用值保留；明确排除有意禁用的 mass-storage 功能 |
| 平台保护项 | 3 项原有启用值保留 |

总计 183 个受保护配置值未改变。所有配置差异另有完整记录，包括存储父项关闭后消失的子项、候选版本后缀及编译器构建编号。关闭原用户数据所需的存储/映射能力，只作用于这个 RAM Linux 候选，不改动手机上现有 Android 内核。

## USB、显示、电源依赖审查

**USB NCM：** DWC3 MSM 控制器配置不依赖 UFS / MMC；NCM、configfs、libcomposite、以太网辅助代码与共享 USB 配置保留。UFS 专用 PHY 被移除，共享 USB/GENERIC_PHY 及必要的 EXTCON/Type-C 配置保留。NCM 的 VID/PID、UDC、主机驱动和运行启用门槛仍未解决，原有 initramfs 仍不允许自动开启 NCM。

**显示：** 厂商 techpack 通过 konadisp.conf 和 konadispconf.h 另外启用 SDE / DSI，不能只看最终 .config 中 DRM_MSM 的值。本轮固定了这两个文件及构建入口的散列，实际编译日志和链接符号也证实显示代码存在。源码包含 dsi_prop 固件不可用时回退到设备节点的路径；正确面板节点、供电状态及用户空间图形初始化仍未实测。保留显示驱动不等于现有最小 PID 1 已能显示桌面或控制台。

**电源：** SMB5 与 FG Gen4 依赖 PMIC/SPMI，而不是 UFS 块设备。本轮保留充电、电量计、温控、时钟、稳压器、休眠及 CPU 电源相关项。FG Gen4 仍有 PMIC SDAM/NVMEM 状态读写，因此“禁用 UFS 用户分区访问”不能被描述为“所有非易失硬件都不写入”。没有为了禁止磁盘而一并关掉 PMIC/NVMEM；Linux 最小用户空间也尚未替代 Android 的全部电源/温控策略。

## 完整编译与链接后复核

已执行固定配置的 Image 与 dtbs 构建，LTO、MODPOST、最终链接、System.map、原始 Image 生成成功，没有对内核源码打补丁。

- 原始 Image：53387288 字节，约 50.9 MiB。
- SHA-256：83e0248d0074190fa1b05b9662455a2ee4d42a2c0399a052608dabeafc48c6f9。
- 内嵌 IKCONFIG 与最终 .config 逐字节一致。
- vmlinux 中找到了 NCM、DWC3/MSM、DSI/SDE、SMB5、FG Gen4 的选定符号。
- 未找到检查清单中的 UFS、MMC、MTD、SCSI 磁盘、device mapper、loop、zram 关键入口符号。
- 离线工具测试共 31 项通过。

符号检查是选定入口的证据，不是对所有可能写入路径的形式化证明。没有运行这个内核，也没有把静态结果升级为实机功能保证。

## 设备树比较

本轮生成了 15 个设备树文件。三个基础 Kona DTB 均与已备份 boot 中的对应 DTB **逐字节一致**，这支持继续沿用原基础 DTB 与原 DTBO 的配对。

重新生成的 Apollo overlay 与备份条目**并不逐字节相同**：旧 FDT 459753 字节/1797 节点，新文件 476360 字节/2402 节点。结构比较存在大量 fragment / fixup 编号及节点差异；这不是已经应用 overlay 后的语义等价证明，也未证明差异仅来自编译工具。**本候选不采用新 overlay 替换手机现有 dtbo。**

保留原 DTBO 的临时启动路径仍需独立审查。基础 DTB 一致和内核编译成功，均不能替代对 ABL 临时加载行为的验证。

## 产物与边界

- `artifacts/kernel-review/Image-UNTESTED`：原始内核，不是 Android boot.img，不应当作已验证启动包。
- `kernel/configs/apollo-ram-review.config`：固定候选配置。
- `docs/kernel-config-audit.json`：配置与工具链审查。
- `docs/kernel-linked-audit.json`：内嵌配置与选定符号检查。
- `docs/kernel-device-tree-comparison.json`：设备树比较。
- `docs/kernel-build-summary.json`：输入与产物概要。

原始 vmlinux、DTB/DTBO、完整编译日志、主机环境记录保留在本地构建缓存及 artifacts；不提交二进制、固件或用户备份。只有源码获取阶段使用网络，配置/编译/检查都在电脑上完成。本轮没有生成 boot.img，没有执行 adb / fastboot，没有刷写或修改任何手机分区。

下一步仍应离线完成：复核原 DTB/DTBO 配对的镜像封装参数，审查启动早期的非块设备写入路径及固件依赖，再整合 RAM initramfs。当前 runtime_ready / hardware_validated 继续为 false。

## 固定源码入口

- [内核提交](https://github.com/LineageOS/android_kernel_xiaomi_sm8250/tree/6b34d24765327d746074c8e53b5ad0d24a51acc7)
- [厂商显示配置](https://github.com/LineageOS/android_kernel_xiaomi_sm8250/blob/6b34d24765327d746074c8e53b5ad0d24a51acc7/techpack/display/config/konadisp.conf)
- [DWC3 配置](https://github.com/LineageOS/android_kernel_xiaomi_sm8250/blob/6b34d24765327d746074c8e53b5ad0d24a51acc7/drivers/usb/dwc3/Kconfig)
- [PMIC 电量计](https://github.com/LineageOS/android_kernel_xiaomi_sm8250/blob/6b34d24765327d746074c8e53b5ad0d24a51acc7/drivers/power/supply/qcom/qpnp-fg-gen4.c)
