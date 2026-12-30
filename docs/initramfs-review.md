# 最小 initramfs 与静态检查

日期：2026-12-28。已生成本地离线审查产物，**没有启动、打包 boot.img 或向手机发送命令**。程序本身未在目标设备或虚拟机执行。

## 已交付

- `initramfs/init.c`：专用 PID 1，静态 ARM64 Linux ELF；使用本机已有 NDK r28c 的 bionic 静态库，不依赖 Android 服务、动态链接器或 /system。
- `scripts/prepare_initramfs.py`：校验 boot 备份、提取其内嵌内核配置、编译、生成 newc cpio + gzip，并记录输入散列。
- `scripts/check_initramfs.py` / `scripts/ramfs.py`：离线检查归档白名单、ELF、配置和实验门槛。
- `initramfs/storage-disabled.config`：后续重编译内核的审查片段；尚未应用、尚未构建内核，最终必须检查 olddefconfig 后的实际配置。
- 本地产物：`artifacts/initramfs-review/`，不提交二进制或当前内核配置。NDK NOTICE 随产物保留，二进制所含第三方静态库不受本项目 MIT 许可证替代。

归档只有 PID 1、少量配置、空挂载点，以及 console / null / zero / urandom 四个字符节点。没有块设备节点、Shell、BusyBox、ADB、SSH、模块、文件系统修复工具、安装工具或原 Android/Magisk ramdisk。

## 内部存储写保护审查

当前备份内核的 UFS、MMC、MTD、SCSI 磁盘和直通接口等均启用，不符合严格最小配置。归档检查通过与内核实验资格是两个独立结果。

防护分层：

1. **内核层尚未满足**：需要在固定源码上移除可访问持久存储的驱动与接口，审查 PMIC/NVMEM breadcrumb、pstore、模块及早期 helper 等路径。当前只提供配置片段，不保证片段完整覆盖全部厂商驱动。
2. **用户空间层已实现，未实机验证**：只挂载 tmpfs、只读 proc/sysfs，以及受门槛限制的 configfs；不挂载任何块设备。PID 1 拒绝 `/sys/class/block` 中任何可见设备，包括 dm、loop、ram、zram；枚举失败也拒绝。后续若出现块设备，尝试解绑 USB 并停止继续配置。
3. **归档层已静态检查**：禁止块节点、符号链接、额外文件、运行启用文件、SUID、动态解释器和可写可执行 ELF 段。程序没有执行其他程序、自动重启或修改分区的入口。

`BLKROSET` 设置的是块层只读状态，不是 UFS 硬件级锁定；隐藏 /dev 节点、缺少挂载或启动后检查 inventory 都不能证明早期内核及固件没有写入。对应内核的 `ufshcd_complete_dev_init()` 在用户空间之前会向 UFS 设备设置初始化标志：这是设备管理操作，**不是已经写坏用户分区的证据**，但说明不能把“PID 1 没写分区”解释为“存储设备完全未被操作”。

本轮没有给块设备设置只读，没有改变任何手机状态。即使未来禁用 Linux 存储驱动，也不能由此保证 Bootloader、固件或存储控制器内部行为完全不写入。

## USB NCM 设计

对应内核源码确认支持 `ncm.usb0`、dev_addr、host_addr 和 ifname；完整配置检查中 NCM / configfs / DWC3 相关必需项均为内建，不依赖模块。

计划流程是：通过存储 inventory 检查 → 验证运行启用文件、非零 VID/PID、唯一且匹配的 UDC → 创建 configfs NCM-only 配置 → 设置 MAC 与接口名模式 → 绑定 UDC → 读取实际接口名 → 只给 NCM 接口配置 IPv4。

在对应 4.19 实现中，ifname 必须在创建 function 后、链接配置前设置；实际 `apncm0` 在 UDC 绑定时注册，不能提前假定已分配。本次已据源码调整顺序。

| 项目 | 离线设计值 |
| --- | --- |
| 手机 IPv4 | 192.0.2.2/30 |
| 主机 IPv4 | 192.0.2.1/30，后续手动设置；本轮未修改电脑网络 |
| 设备 / 主机 MAC | 02:41:50:4f:4c:02 / 02:41:50:4f:4c:01，仅实验局域链路 |
| 接口 | apncm%d，当前代码期望新建 apncm0，否则拒绝 |
| 应用通信 | 仅 TCP 8080 的固定 GET /status 响应，绑定 NCM 接口和设备地址 |
| 路由与服务 | 不配置默认路由、DNS、DHCP；没有远程命令执行和文件读取接口 |
| VID/PID、UDC | 未分配 / 未实测，不伪装成已支持设备 |

归档刻意缺少 enable-ncm、usb-vid、usb-pid、udc 文件。**当前程序不能越过 NCM 运行门槛**；不能仅添加这些文件就认为已经通过内核禁写审查。主机驱动兼容、USB 外设角色、供电、SELinux 初始权限、libc/RNG 早期初始化和目标硬件枚举均未实测。本轮没有绑定主机 NCM 驱动或修改 USB 角色。

## 静态结果与验证范围

检查器验证：

- newc 路径、边界、唯一性、所有者、权限、文件白名单及字符设备号；拒绝路径穿越、额外启用文件、块节点、链接和异常 gzip。
- AArch64 ELF64 静态 ET_EXEC，没有 PT_INTERP / PT_DYNAMIC，没有可执行栈或 W+X 载入段。
- 必需内核选项必须是 y；m 不能当作已打包模块。禁止的存储能力为 y 或 m 都阻断。
- 即使提供理想配置，runtime_ready 仍为 false，因为配置或散列不是硬件安全与启动验证证明。

测试使用合成损坏归档/ELF及配置；没有运行目标 ELF。源码 mount 白名单检查只是回归辅助，不能证明任意 C 程序无副作用；ELF 结构和散列也不证明程序语义安全。

本机两次独立编译和打包输出逐字节一致，只证明同一工具链、同一主机环境的可重复性，不宣称跨工具链结果相同。NDK / clang / linker / libc / CRT、Python / zlib、源文件与配置散列记录在本地 build-manifest.json。

## 离线复现

在项目根目录运行，仅写入电脑 artifacts 目录：

```powershell
python scripts/prepare_initramfs.py --clang C:\development\Android\sdk\ndk\28.2.13676358\toolchains\llvm\prebuilt\windows-x86_64\bin\clang.exe --boot-backup backups/20261228T032658Z/boot.img
python scripts/check_initramfs.py artifacts/initramfs-review/initramfs-review.cpio.gz --kernel-config artifacts/initramfs-review/kernel.config --report artifacts/initramfs-review/static-report.json
python -m unittest discover -s tests -v
```

检查器对结构合格但禁止实验的产物返回 **2**，这属于预期结果，不应忽略或改成“可以启动”。当前没有任何部署或启动命令。

## 后续门槛

继续离线固定匹配的内核构建输入，审查禁用存储配置对 NCM/显示/电源的依赖，核对最终配置和驱动 initcall。准备可测试的内核后，仍需单独解决保留 DTBO 的临时启动路径；本归档本身不解决 ABL 选择 DTB 的问题。

## 来源与锁定

- 备份 uname 中的短提交解析为 `6b34d24765327d746074c8e53b5ad0d24a51acc7`；已下载该提交 NCM/configfs/UFS/块层源码。此对应关系不是完整内核二进制可复现证明。
- [对应内核 f_ncm](https://github.com/LineageOS/android_kernel_xiaomi_sm8250/blob/6b34d24765327d746074c8e53b5ad0d24a51acc7/drivers/usb/gadget/function/f_ncm.c)
- [对应内核 u_ether](https://github.com/LineageOS/android_kernel_xiaomi_sm8250/blob/6b34d24765327d746074c8e53b5ad0d24a51acc7/drivers/usb/gadget/function/u_ether.c)
- [对应 UFS 驱动](https://github.com/LineageOS/android_kernel_xiaomi_sm8250/blob/6b34d24765327d746074c8e53b5ad0d24a51acc7/drivers/scsi/ufs/ufshcd.c)
- [Linux gadget configfs 文档](https://www.kernel.org/doc/html/latest/usb/gadget_configfs.html)
- [Linux initramfs 文档](https://www.kernel.org/doc/html/latest/filesystems/ramfs-rootfs-initramfs.html)

逐文件散列见 initramfs-source-lock.json，静态报告见 initramfs-static-report.json。
