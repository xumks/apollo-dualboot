# P0 只读存储测量：GPT、LUN 边界、分区扇区与空闲区

日期：2026-12-29。状态：**只读采集已完成；未写入 GPT、未修改任何分区、未刷写、未重启。`flash_allowed=false`、`partition_edit_allowed=false` 保持不变。**

本文件只记录实测事实与由其推导的容量结论，不构成分区执行计划。任何 GPT 写入仍需按 [持久方案](omarchy-persistent-plan.md) 第 8 节单独授权。

## 1. 结论摘要

1. 目标仍为 M2007J3SC / apollo / apollon，LineageOS 24.0-20261107-NIGHTLY-apollon（Android 17，SDK 37），内核 `4.19.325-cip136-st20-perf-g6b34d2476532`，引导设备 `1d84000.ufshc`，Verified Boot 为 orange、非 A/B、动态分区启用。
2. 六个 UFS LUN 全部读取。主 GPT、备份 GPT、保护 MBR 均取得，**全部 6 个 LUN 的头部 CRC、条目 CRC、备份条目与主条目一致性校验通过**。
3. 三源交叉校验通过：原始 GPT 解析、设备 `sgdisk --print`、内核 sysfs（`/sys/class/block/*/start`、`size`、`by-name`）共 116 个分区，**0 差异**。
4. 扇区几何：逻辑/物理块 4096 B，`minimum_io_size=8192`，`optimal_io_size=0`、`alignment_offset` 不存在。**GPT LBA 单位是 4096 B，不是 512 B**；`/proc/partitions` 与 sysfs 的扇区数按 512 B 单位报告，换算需除以 8。
5. 主存储 LUN `sda`（237.281 GiB）**可用空闲区为 0 扇区**：`userdata` 起点 LBA 2,883,584、终点 62,201,850 正好等于 GPT 最后可用 LBA，34 个分区连续铺满，GPT 64 个条目已用 34 个、剩余 30 个空槽。
6. 因此 [持久方案](omarchy-persistent-plan.md) 第 6.1 节的“空闲区足够、不缩容 `userdata`”分支被**实测排除**。目标“Linux 根约 113 GiB”只能通过**缩小 `userdata` 并重建 + 数据恢复**实现，属 P3/P4 破坏性门槛，当前禁止。
7. 存在三处容易误读的“空闲”：`sdd`/`sde`/`sdf` 的 25.73/63.98/31.98 MiB，全部落在厂商**零类型 `last_parti` 占位条目**范围内，内核不创建对应块设备，不可用，也不应改动。
8. `/data` 实测已用 16.342 GiB（8%）、可用 209.937 GiB。它降低了迁移的数据量，但**不改变**加密 F2FS 不能原地缩容的事实，备份与恢复演练仍是硬前置。
9. 八个启动相关分区（boot、recovery、dtbo、五个 vbmeta）当前散列与 2026-12-28 备份逐项一致，证明本轮为只读。
10. P0 尚未完成项：物理按键进入 Recovery/Fastboot 的实测组合、EDL/QDL 救援可用性；`super` 元数据已记录（只读，未改）。

## 2. 采集方法与只读保证

采集脚本：[Collect-StorageLayout.ps1](../scripts/Collect-StorageLayout.ps1)。所有设备侧命令来自固定白名单，仅读取 sysfs、`/proc`、GPT 扇区、`lpdump` 元数据与 `blkid`：

| 项目 | 命令 | 只读性 |
| --- | --- | --- |
| 身份/引导属性 | `getprop`、`uname` | 只读 |
| 内核分区表 | `cat /proc/partitions`、`ls -l /dev/block/by-name` | 只读 |
| 队列/几何 | `cat /sys/block/sd*/{size,queue/*}` | 只读 |
| 分区起止 | `cat /sys/class/block/sd*/{start,size}` | 只读 |
| GPT 表 | `sgdisk --print`（无 `-e`/`-f`/`--move` 等写选项） | 只读 |
| 原始 GPT | `dd if=/dev/block/sdX bs=4096 count=34` 及尾部 34 扇区 | 只读，无 `of=` |
| super 元数据 | `lpdump /dev/block/by-name/super` | 只读 |
| 使用量 | `df -k /data`、`blkid` | 只读 |

补充说明：

- 未执行 `adb root`、`su -c` 提权；当前 shell 已在 `u:r:su:s0` 域，脚本不含提权动作。
- 未执行 flash、erase、format、`dd of=`、`sgdisk` 写操作、reboot、push、wipefs、mkfs。
- 二进制扇区数据经 `exec-out` 以 base64 传输并在本地解码；每条 34 扇区转储校验长度必须等于 139,264 字节，避免 Windows 文本流转换破坏二进制（本轮已发现直接重定向会污染 GPT 字节，故改为 base64）。
- 三源交叉校验：GPT 条目 ↔ `sgdisk` 文本 ↔ sysfs 起止扇区，逐项比对名称与 LBA。

## 3. 设备与扇区几何

| 项目 | 实测值 |
| --- | --- |
| 型号 / 代号 / 产品 | M2007J3SC / apollo / apollon |
| 平台 | kona |
| 系统 / SDK | LineageOS 24.0-20261107-NIGHTLY-apollon / 37 |
| 内核 | 4.19.325-cip136-st20-perf-g6b34d2476532（作为元数据附带） |
| 引导设备 | `1d84000.ufshc` |
| Verified Boot | orange（`ro.boot.vbmeta.device_state`、`ro.boot.flash.locked` 为空，不能用其推断锁定状态） |
| 槽位 | `ro.boot.slot_suffix` 空、`ro.build.ab_update=false`、`ro.boot.dynamic_partitions=true` |
| 逻辑 / 物理块 | 4096 B / 4096 B（六个 LUN 相同） |
| `minimum_io_size` | 8192 B（2 × 4096） |
| `optimal_io_size` | 0（未声明） |
| `alignment_offset` | 不存在该 sysfs 文件 |
| `rotational` | 0（固态） |

LUN 容量（GPT 总 LBA，LBA 单位 4096 B）：

| LUN | 总 LBA | 字节 | 容量 | 分区条目 | 间隙 | 备份条目=主条目 |
| --- | --- | --- | --- | --- | --- | --- |
| sda | 62,201,856 | 254,778,802,176 | 237.281 GiB | 34（+0 占位） | 0 | 是 |
| sdb | 4,096 | 16,777,216 | 16 MiB | 4（+1 占位） | 0 | 是 |
| sdc | 4,096 | 16,777,216 | 16 MiB | 4（+1 占位） | 0 | 是 |
| sdd | 8,192 | 33,554,432 | 32 MiB | 6（+1 占位） | 1（占位内） | 是 |
| sde | 262,144 | 1,073,741,824 | 1 GiB | 58（+1 占位） | 1（占位内） | 是 |
| sdf | 16,384 | 67,108,864 | 64 MiB | 10（+1 占位） | 1（占位内） | 是 |

合计 116 个内核对块设备分区、116 个 `by-name` 链接、116 个类型非空 GPT 条目，三源一致。

## 4. 主 LUN `sda` 完整 GPT 表（LBA 单位 4096 B）

| # | 名称 | 起始 LBA | 结束 LBA | 容量 |
| --- | --- | --- | --- | --- |
| 1 | switch | 6 | 7 | 8 KiB |
| 2 | ssd | 8 | 15 | 32 KiB |
| 3 | dbg | 16 | 23 | 32 KiB |
| 4 | bk01 | 24 | 31 | 32 KiB |
| 5 | bk02 | 32 | 63 | 128 KiB |
| 6 | bk03 | 64 | 127 | 256 KiB |
| 7 | bk04 | 128 | 255 | 512 KiB |
| 8 | keystore | 256 | 383 | 512 KiB |
| 9 | frp | 384 | 511 | 512 KiB |
| 10 | bk05 | 512 | 1,023 | 2 MiB |
| 11 | misc | 1,024 | 2,047 | 4 MiB |
| 12 | bk06 | 2,048 | 4,095 | 8 MiB |
| 13 | logfs | 4,096 | 6,143 | 8 MiB |
| 14 | bk07 | 6,144 | 8,191 | 8 MiB |
| 15 | oops | 8,192 | 12,287 | 16 MiB |
| 16 | devinfo | 12,288 | 16,383 | 16 MiB |
| 17 | oem_misc1 | 16,384 | 16,639 | 1 MiB |
| 18 | metadata | 16,640 | 20,735 | 16 MiB |
| 19 | bk08 | 20,736 | 24,575 | 15 MiB |
| 20 | splash | 24,576 | 32,767 | 32 MiB |
| 21 | bk09 | 32,768 | 40,959 | 32 MiB |
| 22 | persist | 40,960 | 57,343 | 64 MiB |
| 23 | persistbak | 57,344 | 73,727 | 64 MiB |
| 24 | logdump | 73,728 | 90,111 | 64 MiB |
| 25 | rawdump | 90,112 | 122,879 | 128 MiB |
| 26 | minidump | 122,880 | 147,455 | 96 MiB |
| 27 | mtdblk | 147,456 | 155,647 | 32 MiB |
| 28 | recovery | 155,648 | 188,415 | 128 MiB |
| 29 | cache | 188,416 | 286,719 | 384 MiB |
| 30 | exaid | 286,720 | 385,023 | 384 MiB |
| 31 | cust | 385,024 | 647,167 | 1024 MiB |
| 32 | super | 647,168 | 2,875,391 | 8.5 GiB（9,126,805,504 B） |
| 33 | bk010 | 2,875,392 | 2,883,583 | 32 MiB |
| 34 | userdata | 2,883,584 | 62,201,850 | 226.281 GiB（242,967,621,632 B） |

结构与预留：

- LBA 0 保护 MBR（签名 55AA，类型 0xEE 项覆盖全盘）；LBA 1 主 GPT 头；LBA 2–3 主条目数组（64 条 × 128 B = 8,192 B）。
- 首个可用 LBA 6；末个可用 LBA 62,201,850；备份条目数组 LBA 62,201,851–62,201,854，备份 GPT 头 62,201,855。
- LBA 4–5 为表尾保留间隙（8 KiB），不属可用空闲。
- `sda` 无零类型占位条目，`sgdisk` 报告 `Total free space is 0 sectors`，与本轮解析一致。

## 5. 空闲区实测结论

| LUN | 名义间隙 | 实际可用性 |
| --- | --- | --- |
| sda | 无 | 完整铺满，**0 可用字节** |
| sdb / sdc | 无 | 无 |
| sdd | LBA 1,600–8,186（25.73 MiB） | 完全落在零类型 `last_parti` 占位条目内，无块设备，**不可用** |
| sde | LBA 245,760–262,138（63.98 MiB） | 同上，**不可用** |
| sdf | LBA 8,192–16,378（31.98 MiB） | 同上，**不可用** |

要点：

1. 六个 LUN 合计名义空闲约 121.69 MiB，全部位于固件 LUN 的厂商占位条目内，且最大一块在 `boot` 所在的 1 GiB LUN 尾部；这些区域既不足 113 GiB，也不属于可规划空间。
2. `sdb`/`sdc` 还各存在一个 LBA 3,846–4,090 的 `last_parti` 占位条目，与 `xbl_config_*` 重叠（类型 GUID 为空、内核无对应分区），属惰性残留，不影响现状。
3. Android 侧 `userdata` 采用“写满 LUN”布局，是本次空闲为 0 的直接原因；这不是本机特例配置错误。

## 6. 目标 113 GiB 的容量推导（仅计算，不执行）

已知：`sda` 总 LBA 62,201,856，首可用 6，`userdata` 起点固定 2,883,584，末可用 LBA 62,201,850。

| 项目 | 数值 |
| --- | --- |
| 113 GiB 对应 LBA（4 KiB） | 29,622,272（整除，无余数） |
| 缩容后 `userdata` 结束 LBA | 32,505,855（起点不变） |
| 新 `linux` 起点 LBA | 32,505,856（÷256 = 126,976，1 MiB 对齐；÷8 整除） |
| 新 `linux` 终点 / 长度 | 62,201,850 / 29,695,995 LBA |
| 新 `linux` 容量 | 121,634,795,520 B = **113.281 GiB** |
| 若 `linux` 只取 113 GiB，尾部余量 | 73,723 LBA = 287.98 MiB |
| GPT 剩余空槽 | 64 − 34 = 30 |

对齐说明：`optimal_io_size=0`、`minimum_io_size=8192`，1 MiB 对齐满足 8 KiB 最小 I/O 要求，并远大于现有分区普遍使用的 4 KiB 起点对齐。

同时必须成立的前提（全部未完成）：

- `userdata` 完整文件级备份与可验证恢复流程（当前仅 16.342 GiB 已用，仍需外部介质与恢复演练）；
- 加密 F2FS 在重建较小 `userdata` 后的应用数据/密钥/SELinux 恢复路径；
- GPT 主/备与保护 MBR 的两份独立已校验副本（本轮已建立，见第 8 节）与物理 Rescue/Fastboot、EDL 能力实测。

## 7. `/data` 现状与迁移含义

| 指标 | 实测 |
| --- | --- |
| 块设备 | `/dev/block/dm-45`（`userdata` sda34 的映射设备） |
| 文件系统 | F2FS（`/vendor/etc/fstab.qcom` 记录 fileencryption=ice、wrappedkey、metadata 密钥目录） |
| GPT 分区容量 | 237,273,068 KiB（226.281 GiB） |
| df 总容量 | 237,271,020 KiB（226.279 GiB，差 2 MiB 为 F2FS 元数据开销） |
| 已用 / 可用 | 17,136,148 KiB（16.342 GiB，8%）/ 220,134,872 KiB（209.937 GiB） |

含义：数据量小有利于迁移，但**加密 F2FS 不支持原地缩小**的结论不变；可执行路径仍是“备份 → 重建较小 `userdata` → 恢复并验证”，须按 [持久方案](omarchy-persistent-plan.md) 第 6.1 节门槛执行。

## 8. 只读完整性与证据

八个启动相关分区本轮散列（与 `backups/20261228T032658Z/manifest.json` 逐项一致）：

| 分区 | SHA-256 |
| --- | --- |
| boot | `3a4f3bd7d8df250cd61dee8ff06d0c4cb824bfa451cbc7c1f78c0eea81f0fceb` |
| recovery | `4c764efb5e03ae758cb72e7cad55580cd48f34a296e11027c92f35f03dcb9359` |
| dtbo | `d9e1db27e039e73102cdc7e72546a88f3b72c2e86bf241f16999d3a7914843a1` |
| vbmeta | `2244b7e236e8e38fa16cf2a353e15d70a3e68035930c56bf8ab0aed3dc9b959f` |
| vbmeta_system | `c05cb5ac76df60495a2b3e0d3941b305010ffeaf60b38307c27a495a00ec525d` |
| vbmeta_vendor | `fa43239bcee7b97ca62f007cc68487560a39e19f74f3dde7486db3f98df8e471` |
| vbmeta_product | `fa43239bcee7b97ca62f007cc68487560a39e19f74f3dde7486db3f98df8e471` |
| vbmeta_odm | `fa43239bcee7b97ca62f007cc68487560a39e19f74f3dde7486db3f98df8e471` |

证据（第一份，本次采集，`local/` 与 `backups/` 均被 `.gitignore` 忽略）：

- 目录：`local/20261229-153347-327-p0-storage/`
- 原始扇区：`raw/sd{a..f}-head.bin`、`raw/sd{a..f}-tail.bin`（各 139,264 B）
- 文本证据：`gptprint.txt`、`geometry.txt`、`lbas.txt`、`byname.txt`、`partitions.txt`、`supermeta.txt`、`blkid.txt`、`usage.txt`、`startup-hashes-after.txt`
- 结构化解析：`parse.json`（SHA-256 `728B5DC917D5D76F25E3490EAB33874CC973AA957493658F93DFED38C319EC7D`）
- 采集清单：`manifest.json`（含每条命令、退出码与所有文件 SHA-256）

第二份独立副本（满足方案第 7 节“主/备 GPT 两份副本”要求）：

- 目录：`backups/20261229T-p0-gpt/`，含全部 `raw/*.bin`、`parse.json`、`manifest.json` 及关键文本，文件散列与第一份逐项一致（如 `raw/sda-head.bin` = `C8336F32D5795B16EC9AFF74B262A20D341A02BA64075900B8C8B111B2B84583`）。

GPT CRC 校验结果（本地独立解析，不依赖设备工具）：6 个 LUN 的头部 CRC、主条目 CRC、备份条目 CRC 全部有效，备份条目数组与主条目数组逐字节等价。

## 9. P0 其余项完成情况

1. 物理按键进入 Recovery / Fastboot：**均已通过**（关机后音量下+电源约 12 秒进 Fastboot；音量上+电源进 Recovery，两者均完成返回 Android 闭环，详见 [P0 物理按键入口](p0-physical-rescue.md)）。
2. EDL/QDL 救援能力：**已确认“可进入 9008、但救援不可用”**（驱动 Code 39、无 QFIL/QPST/`edl`/firehose），见 [P0 EDL/QDL 救援确认](p0-edl-rescue.md)。
3. `userdata` 外部备份介质容量、备份与恢复演练（P3 前置，不属纯测量项）。
4. Omarchy Mobile 对 apollo 的用户空间支持结论（P5 前置）。

## 10. 对持久方案的影响

- [omarchy-persistent-plan.md](omarchy-persistent-plan.md) 第 4.1、4.2、6.1、10 节与 [omarchy-persistent-plan.json](omarchy-persistent-plan.json) 已按本轮实测更新：GPT/LUN/扇区/空闲区均为已采集状态，容量分支明确为“必须缩容 `userdata`”。
- P0 门槛状态改为“存储测量完成、物理救援实测待补充”。
- `flash_allowed=false`、`partition_edit_allowed=false`、P4/P6 禁止状态不变。

## 11. 关联文档

- [持久分区、启动与恢复方案](omarchy-persistent-plan.md)
- [本机只读基线](device-baseline.md)
- [分阶段验收与恢复](validation.md)
- [无刷写验证状态](live-validation-status.md)
- [来源与待核实事项](sources.md)

结构化机器可读版本：[p0-storage-measurement.json](p0-storage-measurement.json)。
