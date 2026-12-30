# P1 持久内核：启用内部存储的离线构建

日期：2026-12-29。**已用固定源码与固定工具链完成配置审计、完整编译和选定符号复核；没有操作手机，也没有运行该内核。** 本页只记录电脑上的构建与静态证据。

当前已实测的 RAM 诊断内核是**禁用**内部存储的配置；Phase A 持久方案需要相反的配置，因此本轮从同一份 LineageOS Kona 基线重新解析、重新编译一个独立内核，产物归入 `artifacts/kernel-persistent/`，不覆盖 `artifacts/kernel-review/` 的 RAM 候选。

## 输入锁定

| 输入 | 值 |
| --- | --- |
| 内核源码 | LineageOS `android_kernel_xiaomi_sm8250`，`6b34d24765327d746074c8e53b5ad0d24a51acc7` |
| 源码归档 | `kernel/source-lock.json`（209,732,569 B，散列固定） |
| 工具链 | Clang 22.0.2 / r596125，`kernel/toolchain-lock.json`，LLVM 提交 `de03d430…cbdbad` |
| Android 构建号 | 候选 **15682573**；手机原备份 15071444（同 LLVM 提交，不同预编译构建号） |
| 基线配置 | `kernel/configs/apollo-lineage-baseline.config`，SHA-256 `57b68864…6f84` |
| 配置文件片段 | `kernel/configs/persistent-fragment.config`，SHA-256 `913a2488…8145` |
| 解析后配置 | `kernel/configs/apollo-persistent.config` 与 `artifacts/kernel-persistent/final.config`，SHA-256 `88351f09…01f5e` |
| 构建入口 | `kernel/prepare_persistent.py --stage configure\|compile`（独立 `O=out-persistent`） |

## 配置差异（唯一合法变更集）

`olddefconfig` 之后与基线逐键比较，只出现三处差异，且全部已在构建计划中声明：

| 键 | 基线 | 持久候选 | 性质 |
| --- | --- | --- | --- |
| `CONFIG_LOCALVERSION` | `"-perf"` | `"-perf-omarchy"` | 仅版本标记，便于在 `uname` 区分 |
| `CONFIG_LOCALVERSION_AUTO` | `y` | `n` | 去掉 `+`/scm 后缀，保证可复现 |
| `CONFIG_CC_VERSION_TEXT` | 构建号 15071444 | 构建号 15682573 | 已锁定的工具链差异，非功能项 |

任何其他差异都会被 `audit_config()` 判为阻断。24 项启动必需能力必须为 `=y`（模块不算），全部满足：

`BLK_DEV_INITRD`、`RD_GZIP`、`BINFMT_ELF`、`PROC_FS`、`SYSFS`、`TMPFS`、`EXT4_FS`、`JBD2`、`SCSI`、`BLK_DEV_SD`、`SCSI_UFSHCD`、`SCSI_UFS_QCOM`、`PHY_QCOM_UFS`、`BLK_DEV_LOOP`、`BLK_DEV_DM`、`DM_CRYPT`、`NET`、`INET`、`CONFIGFS_FS`、`USB_GADGET`、`USB_DWC3`、`USB_U_ETHER`、`USB_F_NCM`、`USB_CONFIGFS_NCM`。

同时要求仍然关闭 `KEXEC`、`DEVTMPFS`、`DEVTMPFS_MOUNT`：本方案不使用 kexec，也不依赖 devtmpfs（PID 1 按 sysfs 自行建节点）。

## 编译与链接复核

| 项目 | 结果 |
| --- | --- |
| `Image` | 53,467,160 B，SHA-256 `8a6758ed…a5a1c9` |
| 内嵌 IKCONFIG 与 `.config` | 逐字节一致 |
| 版本标记 | `Image` 内含 `-perf-omarchy`，不含 `-perf-apollo-ram-review` |
| 体积对照 | 与手机原 `boot` 的内核段（53,467,160 B）同尺寸，未超出原始尺寸包络 |
| 基础 DTB | 继续使用原 `boot` 备份中的 DTB bundle；本轮不重新生成、不替换 `dtbo` |

选定符号证据（`kernel/check_persistent_kernel.py` → `artifacts/kernel-persistent/linked-audit.json`）：

- 存储路径已恢复：`ufshcd_probe_hba`、`ufs_qcom_*`、`sd_probe`、`ext4_fill_super`、`dm_init`、`loop_init`。
- 既有能力未丢：`ncm_alloc`、`dwc3_msm_probe`、`dsi_display_dev_probe`、`sde_kms_init`、`smb5_probe`、`fg_gen4_probe`。
- 禁用项确认缺席：`kernel_kexec` / `machine_kexec`。

符号检查是选定入口的存在性证据，不是全路径证明，也不证明任何一次读写行为。

## 边界：这一步到底改变了什么

- **这是有意重新引入持久存储写入的内核。** 与 RAM 候选相反，UFS/SCSI/块层/DM/loop 全部内建，因此内核在用户空间之前就会初始化 UFS、扫描分区并可能进行设备管理操作。这一点不是缺陷，而是 Phase A 的前提；但绝不能再用"PID 1 不写盘"来描述这个镜像。
- 本内核**没有**在真机上运行过：USB 枚举、显示、充电、温控、休眠相对 RAM 候选是否回归都未知。RAM 候选的实机结论不能自动继承到这个配置。
- 配置一致不等于二进制复刻手机内核：工具链构建号不同，因此不声称与原厂内核逐字节等价。
- 本轮没有生成或替换 DTBO，`dtbo` 分区与备份散列仍应保持一致；ABL 的 `fastboot boot` 加载与重定位行为仍未实测。

## 复现

在 Linux / WSL 中，仅写入主机缓存与 `artifacts/`：

```bash
python3 kernel/prepare_persistent.py --stage configure
python3 kernel/prepare_persistent.py --stage compile --jobs 12
python3 kernel/check_persistent_kernel.py --report artifacts/kernel-persistent/linked-audit.json
```

机器可读结果见 `artifacts/kernel-persistent/config-audit.json`、`kernel-build.json`、`linked-audit.json`；镜像封装见 [P1 持久 initramfs 与启动镜像](p1-persistent-initramfs.md)。
