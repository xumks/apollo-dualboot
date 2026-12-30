# Apollo 内部存储禁用内核：离线研究

本目录固定源码、工具链、基线配置和候选配置。构建脚本没有 ADB / Fastboot、镜像打包或目标执行功能。

## 固定输入

- 内核源码：LineageOS android_kernel_xiaomi_sm8250，`6b34d24765327d746074c8e53b5ad0d24a51acc7`。
- 基线：从本机已校验 boot 备份的 IKCONFIG 提取，不用其他机型 defconfig 替代。
- 工具链：官方 Linux clang-r596125 / 22.0.2，使用独立工具链锁，不沿用 initramfs 的 NDK Clang 19。
- 固定候选预编译构建编号 15682573，与备份记录 15071444 不同；LLVM 提交相同，差异明确记录在 build-plan.json，不宣称原二进制复现。
- 存储禁用片段：`../initramfs/storage-disabled.config`。
- 候选配置必须由固定源码执行 olddefconfig 解析，然后检查实际结果；手动片段不是最终配置。

归档 URL、长度、SHA-256、Git 提交见 source-lock.json / toolchain-lock.json。获取输入需要网络；后续解压、配置、审查、编译在本机完成，手机保持未操作。

## 主机构建环境

本次使用 Windows 上的 Ubuntu 24.04 WSL，安装了主机构建依赖。配置/编译工作目录为 WSL 用户的 `~/.cache/apollo-dualboot/kernel-6b34d2476532`，输出报告复制回本工程 artifacts/kernel-review；不使用 WSL 易清理的 /tmp 保存构建状态。

`prepare_kernel.py` 仅支持 Linux。Windows 用户可以通过 WSL 调用该文件；传入 WSL 中的工程绝对路径。

```text
python3 kernel/fetch_inputs.py source
python3 kernel/fetch_inputs.py toolchain
python3 kernel/prepare_kernel.py --stage configure
python3 kernel/prepare_kernel.py --stage compile --jobs 4
```

第一、二条只下载并校验输入；第三条解压固定输入、执行 olddefconfig 并生成配置审查；第四条仅在离线配置审查通过时编译原始 Image 和 DTB。不会生成 boot.img，不会启动产物。不能把“配置审查通过”当成允许进行实机实验。

主机依赖包括 make、GCC（构建主机工具）、flex、bison、OpenSSL/ELF 开发头文件、bc、Python、Perl、压缩与 cpio 工具。实际包版本、Clang / linker 散列、构建参数记录在 artifacts/kernel-review。

## 配置保护合同

- 禁用 UFS / MMC / NVMe / MTD / ATA、SCSI 磁盘/直通、device mapper、loop/ram/zram、USB mass storage 等。
- 保留已启用的 USB 公共配置、NCM、DWC3、EXTCON/Type-C、显示基础、背光、KGSL、电源/充电/电量计、时钟、稳压器、SPMI/NVMEM 和平台项。
- 厂商显示还有 `techpack/display/config/konadisp.conf` 与 `konadispconf.h` 覆盖项，必须独立纳入来源审查；不能仅凭最终 .config 的 DRM_MSM 值判断显示是否构建。
- 修改仅发生在电脑候选配置；本机已有 LineageOS、boot、recovery、dtbo 均不参与写入。

保存来源和配置只证明输入固定。实际显示、USB 枚举、充电、电量、温控及休眠/唤醒仍须未来经过授权的实机验收，当前不宣称功能无回归。

本轮原始 Image / dtbs 已成功编译，内嵌配置与选定链接符号检查通过。三个基础 DTB 与备份一致，重新生成的 Apollo overlay 不一致，不用于替换现有 dtbo。完整结果见 [内核审查报告](../docs/kernel-storage-review.md)。
