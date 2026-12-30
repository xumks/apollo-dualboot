# P0 物理按键入口实测：Fastboot 与 Recovery

日期：2026-12-29。状态：**两个物理入口均已验证通过（Fastboot、Recovery），并都已完成返回 Android 的闭环。未刷写、未擦除、未格式化、未修改分区，`flash_allowed=false`、`partition_edit_allowed=false` 不变。**

本文件是 P0 门槛中“物理按键进入 Recovery/Fastboot 实测”的记录。存储部分见 [P0 只读存储测量](p0-storage-measurement.md)。

## 1. 结论

| 场景 | 组合 | 结果 |
| --- | --- | --- |
| A：关机 → Fastboot | 音量下 + 电源 | **通过**：15:45:33 adb 掉线（关机），15:45:45 出现 `fastboot`，约 12 秒 |
| A 返回 Android | `fastboot reboot` | **通过**：`sys.boot_completed=1`、`init.svc.bootanim=stopped`、`verifiedbootstate=orange`、adb 恢复 `uid=2000(shell)` |
| B：关机 → Recovery | 音量上 + 电源 | **通过**：16:03:11 验证到 `adb devices` 为 `recovery`，`init.svc.recovery=running`（PID 610），`fastbootd` 为 stopped |
| B 返回 Android | `adb reboot`（Recovery 内） | **通过**：16:07:09 `sys.boot_completed=1`、`verifiedbootstate=orange`、adb 恢复 `uid=2000(shell)` |

两项交叉验证：

1. Bootloader 只读变量与 [P0 存储测量](p0-storage-measurement.md) 的 GPT 分区尺寸逐项一致（第 4 节）。
2. 两个入口前后，八个启动相关分区散列均与 2026-12-28 备份一致；进入 Recovery 只在 `misc` 的 BCB 上产生按设计的正常更新，不触碰启动分区。

因此 P0 的“物理按键进入 Recovery/Fastboot”一项判定为**完成**。P0 仍剩 EDL/QDL 救援能力确认，以及 §6 列出的非本次范围项。

## 2. 判定方法与只读边界

监听方式：电脑侧每 2 秒轮询 `adb devices` 与 `fastboot devices`，记录状态跃迁时间戳；**不以软件命令替代物理按键**，只依赖人工按键触发。

设备侧实际执行的命令仅限只读查询与普通重启：

- `fastboot getvar all`（只读变量查询，11,018 字节）
- `fastboot reboot`（场景 A 返回 Android）
- Recovery 内 `id`、`getprop`、`cat /proc/cmdline`、`cat /proc/partitions`、`sha256sum`（只读）
- `adb reboot`（场景 B 返回 Android）

明确未执行：`flash`、`erase`、`format`、`oem unlock/lock`、`reboot-bootloader`、`set_active`、`wipe`、`sideload`、`fastboot boot`、`apply update`、任何分区写入；Recovery 内未选择 Factory reset / Format data。

## 3. 场景 A 时间线

| 时间（本地） | adb | fastboot | 说明 |
| --- | --- | --- | --- |
| 15:44:19 | device | 无 | 监听开始，Android 在线 |
| 15:45:33 | 无 | 无 | 关机，USB 设备消失 |
| 15:45:45 | 无 | fastboot | 物理按键进入 Bootloader 成功 |
| 15:45:54 | 无 | fastboot | `getvar all` 取证完成 |
| 15:46:06 | 无 | fastboot | `fastboot reboot`，随后 `sys.boot_completed=1` |

## 4. Bootloader 只读变量与 GPT 交叉验证

| 变量 | 值 | 与 P0 GPT 对照 |
| --- | --- | --- |
| `product` | apollo | 一致 |
| `unlocked` | yes | 一致（解锁状态，不能用空白的 `ro.boot.flash.locked` 推断） |
| `secure` | yes | — |
| `is-userspace` | no | 非 userspace fastboot，属 ABL 原生 |
| `max-download-size` | 805306368（768 MiB） | 与既往实测一致 |
| `hw-revision` | 20001 | — |
| `variant` | SM8 UFS | 与 `1d84000.ufshc` 相符 |
| `battery-voltage` / `battery-soc-ok` | 4403 mV / yes | 电量充足 |
| `partition-size:boot` | 0x8000000 = 134,217,728 B | = 32,768 LBA × 4096 B，128 MiB，一致 |
| `partition-size:recovery` | 0x8000000 = 134,217,728 B | 128 MiB，一致 |
| `partition-size:dtbo` | 0x2000000 = 33,554,432 B | 32 MiB，一致 |
| `partition-size:super` | 0x220000000 = 9,126,805,504 B | = 2,228,224 LBA，8.5 GiB，一致 |
| `partition-size:userdata` | 0x3891FFB000 = 242,967,621,632 B | = 59,318,267 LBA，226.281 GiB，一致 |

`getvar all` 完整输出含设备标识字段，仅保存在本地忽略目录，未写入文档。

## 5. 场景 B：物理按键进入 Recovery

### 5.1 识别与状态

| 项目 | 实测 |
| --- | --- |
| `adb devices` | `recovery`（`fastboot devices` 为空） |
| 进程 | `init.svc.recovery=running`（PID 610）、`init.svc.vendor.health-recovery=running`、`init.svc.fastbootd=stopped` |
| 权限 | `uid=0(root)`、`context=u:r:su:s0`、`ro.adb.secure.recovery=0` |
| Verified Boot | `ro.boot.verifiedbootstate=orange`、`ro.boot.vbmeta.device_state=unlocked`、`ro.boot.veritymode=enforcing` |
| 设备树 | `androidboot.dtb_idx=0`、`androidboot.dtbo_idx=1`（与既往原 Recovery/临时启动一致） |
| 运行环境 | Recovery init 提供的工具集含 `recovery`、`minadbd`、`fastbootd`、`tune2fs`、`resize.f2fs` 等 AOSP/Lineage 组件 |
| 指纹 | `Xiaomi/apollo_global/apollo:12/RKQ1.211001.001/V14.0.4.0.SJDMIXM:user/release-keys` |

`/proc/cmdline` 中没有 `androidboot.mode`、`androidboot.bootreason`：按键冷启动进入 Recovery 不携带 bootreason 字段，因此 Recovery 入口判定应以 `adb state=recovery` 与 `init.svc.recovery` 为准，而不是 cmdline 中的 reason。

Recovery 内 `/proc/partitions` 与 Android 视图一致（`sda28` 131,072 KiB、`sda32` 8,912,896 KiB、`sda34` 237,273,068 KiB、`sde50` 131,072 KiB），说明进入 Recovery 不改变分区映射。

### 5.2 只读完整性

Recovery 内直接对八个启动相关分区做 SHA-256，全部与 2026-12-28 备份一致：

| 分区 | 值来源 |
| --- | --- |
| boot / recovery / dtbo | 与备份一致（`3a4f3bd7…` / `4c764efb…` / `d9e1db27…`） |
| vbmeta / vbmeta_system | 与备份一致（`2244b7e2…` / `c05cb5ac…`） |
| vbmeta_vendor / vbmeta_product / vbmeta_odm | 与备份一致（`fa43239b…`） |
| misc | `7caec47f…`（进入 Recovery 时由 bootloader/Recovery 更新 BCB，属设计行为；备份基线未包含 `misc`，本次记录其值供后续比对） |

### 5.3 返回 Android

Recovery 内执行 `adb reboot` → 16:07:09 `sys.boot_completed=1`、`verifiedbootstate=orange`、adb 权限回到 `uid=2000(shell)`。场景 A 中同样复核过 8 个分区散列未变。

## 6. P0 状态

| P0 子项 | 状态 |
| --- | --- |
| 真实 GPT / LUN / 扇区 / 空闲区 / `super` 元数据 / `/data` 使用量 | 完成（[P0 存储测量](p0-storage-measurement.md)） |
| 物理按键进入 Fastboot | 完成（本文件场景 A） |
| 物理按键进入 Recovery | 完成（本文件场景 B） |
| EDL/QDL 救援能力 | 已确认：可进入 9008，但驱动 Code 39 且无 QFIL/QPST/`edl`/firehose，救援不可用（见 [P0 EDL/QDL 救援确认](p0-edl-rescue.md)） |
| `userdata` 外部备份与恢复演练 | 未开始（P3 前置，破坏性路径） |

P0 整体仍为未完成（缺 EDL/QDL 与数据迁移准备）；P4/P6 继续禁止。

## 7. 证据

目录：`local/20261229-154554-p0-keys/`（本地忽略目录）

| 文件 | 字节 | SHA-256 |
| --- | --- | --- |
| `fastboot-getvar-all.txt` | 11,018 | `C68FC6DD0FE74C3324BD8300C9C803A80DDCCE807552ABBED80EEC3155AF4D27` |
| `fastboot-reboot.txt` | 461 | `E14C60C6D26503C4787D2AECA041476E12C4C5014E7CB3F91FA6711A7491626F` |
| `recovery-adb-devices.txt` | 50 | `D517A7D54C030F3E8A0A37C3ABDCE6D9D7D29830D4E8D7717B3D9EF171C24E46` |
| `recovery-props.txt` | 311 | `764FA80BDFDCAAB3FF4515F27071464101A9A69F4591611E8E273B922EFF60CA` |
| `recovery-cmdline.txt` | 4,787 | `DC4896F42DEE0895DE65541DC1C6882FFB7EE32E2773E43123BA716F5D5AAB7F` |
| `recovery-partition-hashes.txt` | 995 | `DE7437A188554A50E8C4DEE3944BC5185669063ACADB4BB296C68183F2B4EE90` |
| `post-recovery-return.txt` | 291 | `49D327D72A8DD013A604D2ACBD92DF3B7F512EF1A49494498DE9A33EF23CB48B` |
| `summary.json` | 4,161 | `D0AF45AFC544804D4DAB51D5EA16A3F3FCF649B6B1398D9D3893D9478DD6DF89` |

## 8. 关联文档

- [P0 只读存储测量](p0-storage-measurement.md)
- [持久分区、启动与恢复方案](omarchy-persistent-plan.md)
- [分阶段验收与恢复](validation.md)
- [无刷写验证状态](live-validation-status.md)
