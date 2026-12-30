# P0 EDL/QDL 救援能力确认

日期：2026-12-29。状态：**设备侧进入 EDL（9008）已确认可用；电脑侧驱动与工具链不可用，因此 EDL 救援能力判定为“不可用”，需独立决策补齐。本轮未安装任何驱动/工具、未使用 firehose、未读写任何分区。**

## 1. 结论

| 环节 | 结果 | 判定 |
| --- | --- | --- |
| 物理组合进入 EDL | 关机后 音量上 + 音量下 + 电源 约 10–15 秒，屏幕保持黑屏，`adb`/`fastboot` 均无设备 | **通过** |
| 电脑 USB 枚举 | `Quectel QDLoader 9008 (COM10)`，`USB\VID_05C6&PID_9008\5&56518F7&0&3` | **通过**（VID/PID 正确） |
| 驱动加载 | `Status=Error`、`Problem=CM_PROB_DRIVER_FAILED_LOAD`、**Code 39**，绑定 Quectel `oem330.inf`（v5.0.1.2） | **失败** |
| QFIL / QPST / fh_loader / QSaharaServer | 均未安装 | **缺失** |
| Python `edl` 工具 | 未安装 | **缺失** |
| firehose 编程器（`prog_firehose_ddr.elf`） | 无（机型专用） | **缺失** |
| EDL 退出 | 长按电源 20 秒后回到 Android | **通过** |

综合：**“能进 9008、能被识别为 9008”成立；“能用 9008 做救援”不成立。** 现有条件下 EDL 无法用于分区备份或恢复。

## 2. 操作与只读边界

进入 EDL 由人工按键完成，电脑侧只做 USB 枚举与驱动状态查询（`Get-PnpDevice`、PnP 属性）。设备返回后只读复核启动分区散列。

本轮**未执行**：`flash`、`erase`、`format`、`oem unlock/lock`、任何 Sahaha/Firehose 握手、任何分区读写、驱动安装或工具下载。`flash_allowed=false`、`partition_edit_allowed=false` 不变。

## 3. 进入与识别证据

| 项目 | 实测 |
| --- | --- |
| 进入前的组合 | 音量上 + 音量下 + 电源（关机状态，持续 10–15 秒） |
| 进入后 `adb devices` | 空 |
| 进入后 `fastboot devices` | 空 |
| Windows 设备名 | `Quectel QDLoader 9008 (COM10)` |
| 硬件 ID | `USB\VID_05C6&PID_9008\5&56518F7&0&3` |
| 设备类 / 状态 | `Ports` / `Error` |
| 问题码 | `CM_PROB_DRIVER_FAILED_LOAD`（**Code 39**） |
| 绑定驱动 | `oem330.inf`，版本 5.0.1.2（Quectel 驱动包） |

Code 39 的含义是“驱动文件损坏或缺失，无法加载”。该绑定来自本机已安装的 Quectel 驱动包，而不是 Qualcomm 官方 QDLoader 驱动；因此即便硬件被正确识别，通道仍不可用。

## 4. 退出与完整性复核

| 项目 | 实测 |
| --- | --- |
| 退出方式 | 长按电源 20 秒 |
| 回到系统 | `sys.boot_completed=1`、`init.svc.bootanim=stopped`、`ro.boot.verifiedbootstate=orange` |
| adb 权限 | 中途为读取分区散列执行 `adb root`，完成后已 `adb unroot`，最终 `uid=2000(shell)` |
| boot / recovery / dtbo | `3a4f3bd7…` / `4c764efb…` / `d9e1db27…`，与备份一致 |
| vbmeta / vbmeta_system | `2244b7e2…` / `c05cb5ac…`，与备份一致 |
| vbmeta_vendor / product / odm | `fa43239b…`，与备份一致 |
| misc | `ca65bb29…`（Recovery 阶段为 `7caec47f…`）：BCB 随 Recovery 进入与正常启动清除而变化，属设计行为；该分区不在备份基线内 |

即：进入并退出 EDL 未改动任何启动相关分区。

## 5. 为什么现在仍不能算“救援可用”

EDL 救援通常需要三件东西同时成立：

1. **可加载的 9008 驱动**：当前 Code 39，需要正确驱动包或修复现有绑定；
2. **可用工具**：QFIL/QPST 或 `edl` 等，当前全缺；
3. **机型匹配的 firehose 编程器**：本机没有，且这类文件来源与安全性需要单独评估，不能随意下载。

在 1、2、3 都不满足时强行“试着握手”没有意义，也无法验证任何恢复路径。因此本轮到此为止，不再尝试写入或安装。

## 6. 若要补齐，需要单独决策的事

- 驱动：从可信来源安装 Qualcomm HS-USB QDLoader 9008 驱动，或先卸载冲突的 Quectel 驱动包再验证；会影响本机其他 Qualcomm/Quectel 设备，需要评估。
- 工具：QFIL/QPST 或开源 `edl`，以及是否允许联网下载。
- firehose：机型专用，需明确来源、完整性与合法性；任何写入都必须在 `flash_allowed=true` 的独立授权下进行。
- 流程：即便具备能力，也应先只做“只读识别 + 指定分区备份”演练，再讨论恢复写入。

## 7. 对 P0 的影响

| P0 子项 | 状态 |
| --- | --- |
| GPT / LUN / 扇区 / 空闲区 / `super` 元数据 / `/data` 使用量 | 完成（[P0 存储测量](p0-storage-measurement.md)） |
| 物理按键进入 Fastboot / Recovery | 完成（[P0 物理按键入口](p0-physical-rescue.md)） |
| EDL/QDL 救援能力 | **已确认：进入可用、救援不可用**（本文件） |
| `userdata` 外部备份与恢复演练 | 未开始（P3 前置） |

P0 的"只读测量与入口确认"部分到此结束；EDL 救援被登记为独立待决策项，不阻塞 P1（离线内核/initramfs 原型），但**阻塞任何依赖 EDL 兜底的分区修改**。P4/P6 继续禁止。

## 8. 证据

目录：`local/20261229-162802-p0-edl/`（本地忽略目录）

| 文件 | 字节 | SHA-256 |
| --- | --- | --- |
| `edl-adb-devices.txt` | 31 | `2C78F42F4DB6072E94B1EC707521BDE5219484D210A5B9A35B30172914A1967D` |
| `edl-fastboot-devices.txt` | 0 | （空输出，`fastboot devices` 无设备） |
| `edl-pnp-devices.txt` | 383 | `E8F421F72B7C6BEB8EA537F0ACD51F5D4C4DCF47C0DDD79A6E0E1F3CB9A90C65` |
| `edl-driver-info.txt` | 75 | `28161D8EA0BD48AFFF33E491A5E6D86087D8A06D73EE660989052893DCCD32D3` |
| `edl-exit-adb-devices.txt` | 48 | `C9999CE95EF14C7BDC33E8E2A0DECDFF6EE919EEBC3B30F2B95BEE8415502961` |
| `edl-exit-verify.txt` | 1,124 | `4D62BECEAFB4D3ADF43258A5A89ECE262722EB9A02A13C09387F0BF3D2F452DC` |
| `edl-exit-adb-root.txt` | 30 | `93D1754EC6779B95E0C21CE11A3FAA2BB8231C8882D5F36CE67F942C1455E6C5` |
| `edl-exit-adb-unroot.txt` | 280 | `DA0C47B34B9C97AC3DB55BBFB5A94B5CFD446905EC1D4FCB1FFF67B33862B0E4` |

## 9. 关联文档

- [P0 只读存储测量](p0-storage-measurement.md)
- [P0 物理按键入口实测](p0-physical-rescue.md)
- [持久分区、启动与恢复方案](omarchy-persistent-plan.md)
- [分阶段验收与恢复](validation.md)
- [无刷写验证状态](live-validation-status.md)
