# P3 分区计划：缩小 `userdata` 并新增 `linux`（离线演练，未执行）

日期：2026-12-29。状态：**仅电脑侧离线演练。未连接手机写入、未改 GPT、未格式化、未刷写。`flash_allowed=false`、`partition_edit_allowed=false`、`data_wipe_allowed=false` 保持不变。**

本文件把 [持久方案](omarchy-persistent-plan.md) 第 4.2 节的目标布局固化为**精确扇区与精确字节操作**，并用 [P0 实测](p0-storage-measurement.md) 的真实 GPT 转储在副本上跑通了一次完整修改与独立复核。它是 P4 的输入，不是 P4 的授权。

## 1. 结论摘要

1. 只有一处既有条目被改动：`userdata` 的 `last_lba` 从 62,201,850 收到 **32,505,855**（起点 2,883,584 不变，容量 226.281 GiB → **113.000 GiB**）。
2. 只新增一个条目：`linux`，**32,505,856–62,201,850**（29,695,995 LBA，**113.281 GiB**，起点 1 MiB 对齐）。
3. 其余 33 个条目、保护 MBR、磁盘 GUID、首/末可用 LBA、条目数组大小全部**逐字节不变**。
4. 释放空间与新分区大小完全相等（`size_delta_bytes = 0`），没有浪费任何扇区，也没有跨越最后一个可用 LBA。
5. 修改只重写两份条目数组（各 8,192 B）与两个头部中的 4 个 CRC 字段；头部其余字段不变。
6. 已在真实转储的副本上演练：输入 `sda-head.bin` / `sda-tail.bin`，输出 `sda-head.p3.bin` / `sda-tail.p3.bin`，两份 CRC 全部有效、主备条目逐字节相等、33 个保留条目逐字节相等。**设备上不存在任何新字节。**
7. 未解决的关键前置仍在数据侧（见 [P3 数据备份与恢复演练](p3-data-backup.md)）与写入上下文（第 7 节）：缩小后的加密 F2FS 无法挂载，必须重建 `userdata`，这属于 P4 的破坏性动作。

## 2. 输入证据

| 项目 | 值 |
| --- | --- |
| 来源 | P0 只读采集 `local/20261229-153347-327-p0-storage/raw/`（`local/` 已 gitignore） |
| 第二份副本 | `backups/20261229T-p0-gpt/raw/`，与第一份逐字节一致 |
| `sda-head.bin` | 34 扇区 × 4096 B = 139,264 B，SHA-256 `c8336f32d5795b16ec9aff74b262a20d341a02ba64075900b8c8b111b2b84583` |
| `sda-tail.bin` | 34 扇区，SHA-256 `c536f08f849a7a7d1d3c8a2e67173769553dd99cfcde4ad4774d854970d4a547` |
| 磁盘总 LBA | 62,201,856（LBA = 4096 B） |
| 主 GPT | 头部 LBA 1，条目数组 LBA 2–3，64 条 × 128 B |
| 备份 GPT | 条目数组自 LBA 62,201,851 起 8,192 B（62,201,853–854 为未用填充），头部 LBA 62,201,855 |
| 保护 MBR | LBA 0，单条 0xEE，起始 LBA 1，长度 `0xFFFFFFFF`（固件按 2 TiB 上限钳位，本盘实际仅 237.281 GiB） |
| 磁盘 GUID | `DE925AAE-B85F-2115-0A4C-DE8D0C056987` |
| 首/末可用 LBA | 6 / 62,201,850 |

保护 MBR 的长度字段是本轮新发现的细节：固件写的是 `0xFFFFFFFF`，而按 UEFI 规范“磁盘扇区数减一”应为 62,201,855。工具同时接受这两种取值并原样保留，绝不改写 MBR。

## 3. 精确目标布局

单位：GPT LBA（4096 B）。`userdata` 起点以下内容与本轮无关，未列出。

| 名称 | 现状 | 目标 | 变化 |
| --- | --- | --- | --- |
| `super` | 647,168–2,875,391 | 不变 | 无 |
| `bk010` | 2,875,392–2,883,583 | 不变 | 无 |
| `userdata` | 2,883,584–62,201,850（226.281 GiB） | **2,883,584–32,505,855（113.000 GiB）** | 仅 `last_lba` |
| `linux` | 不存在 | **32,505,856–62,201,850（113.281 GiB）** | 新增第 35 条 |

计算与校验：

| 项目 | 数值 |
| --- | --- |
| 113 GiB ÷ 4096 B | 29,622,272 LBA（整除，无余数） |
| 新 `userdata` 结束 LBA | 2,883,584 + 29,622,272 − 1 = 32,505,855 |
| 新 `linux` 起点 | 32,505,856 = 126,976 × 256（1 MiB 对齐） |
| 新 `linux` 结束 LBA | 62,201,850（等于最后可用 LBA） |
| 新 `linux` 长度 | 29,695,995 LBA = 121,634,795,520 B = 113.281 GiB |
| 间隙 | 0 LBA（0 字节） |
| GPT 剩余空槽 | 64 − 35 = 29 |
| 对齐 | `minimum_io_size` 8192 B、`optimal_io_size` 0；1 MiB 对齐满足并远超最小 I/O |

`userdata` 终点与新分区起点连续，意味着缩容释放的字节与新分区长度**恰好相等**；修改报告中的 `size_delta_bytes` 为 0。

## 4. GPT 结构与 CRC 处理

改动点只有四处，均为确定性重算：

1. 主条目数组（LBA 2 起 8,192 B）：条目 34 的 `last_lba`、条目 35 的全部字段。
2. 备份条目数组（LBA 62,201,851 起 8,192 B）：与主数组**逐字节相同**（GPT 要求两处一致）。
3. 主头部偏移 88 的 `partition_entry_array_crc32`，随后偏移 16 的 `header_crc32`。
4. 备份头部同样两处 CRC。

算法与参数：

- CRC 为 zlib 的 CRC-32（IEEE 802.3，与 UEFI 规范一致）。
- 条目 CRC 覆盖 `num_entries × entry_size` = 64 × 128 = 8,192 B 的完整数组（含未使用槽位的全零条目）。
- 头部 CRC 覆盖 `header_size` = 92 B，计算前把偏移 16–19 的 CRC 字段置零。
- 条目字段偏移：类型 0–15、唯一 GUID 16–31、首 LBA 32–39、末 LBA 40–47、属性 48–55、名称 56–127（UTF-16LE，36 个字符）。
- 新条目的唯一 GUID 由 `SHA-256(磁盘GUID, "linux", 首LBA)` 派生（版本/变体位按 RFC 4122 修正）。用推导值而非随机值，保证同一输入的任何重跑产生完全相同的字节，便于复核。

不变量（工具在应用前后各校验一次）：

| 不变量 | 要求 |
| --- | --- |
| 保护 MBR | 512 B 逐字节不变（含 55AA 与 0xEE 项） |
| 磁盘 GUID | 主备头部一致且等于原值 |
| 头部其他字段 | `my_lba`、`alternate_lba`、首/末可用 LBA、条目数与条目大小不变 |
| 条目 1–33 | 逐字节不变 |
| 重叠 | `overlaps` 必须为空 |
| 可用区 | 所有条目落在 6–62,201,850，且新 `userdata` 终点不越过任何其他条目 |
| 空槽 | 至少 1 个 |

## 5. 拒绝条件（工具强制）

`scripts/gpt_edit.py` 在以下任一情况直接失败，不产出文件：

- 输入主/备头部 CRC、条目 CRC、主备一致性、保护 MBR 任一不成立；
- `userdata` 不是最后一条，或终点不等于最后可用 LBA（说明布局已变，实测数据过期）；
- 目标容量不是整数 GiB，或不是 4096 B 的整数倍；
- 目标容量没有缩小 `userdata`，或越过最后可用 LBA；
- 缩小后剩余空间小于 `已用 + 20 GiB`（20 GiB 为策略余量，见第 9 节）；
- 新名称已存在、无空闲条目槽、新分区起点未对齐或空间不足；
- 输出文件已存在（不覆盖旧演练产物）。

工具本身不含 `adb`、`fastboot`、`subprocess`、`reboot`、`wipe` 任何字样与调用，只能读写电脑上的文件；这一点由回归测试断言。

## 6. 离线演练结果（真实转储的副本）

命令（仅 PC 文件）：

```powershell
python scripts/gpt_edit.py --head local/20261229-153347-327-p0-storage/raw/sda-head.bin `
  --tail local/20261229-153347-327-p0-storage/raw/sda-tail.bin `
  --total-lba 62201856 --userdata-gib 113 --used-gib 16.342 `
  --out local/20261229-p3-gpt-drill
```

产物（`local/` 已 gitignore，不入库）：

| 文件 | SHA-256 |
| --- | --- |
| `sda-head.p3.bin` | `97af9895a63c0c21e1d4e28f27e6d7888d1a779d998d48a22d1c0bba98974fba` |
| `sda-tail.p3.bin` | `12f96f5aa70541b88c0c5ca5fe273b3db72765c24d4e4ac77c839bc8f1727df4` |
| `edit-report.json` | 工具生成，含输入/输出散列、计划数值、前后完整性报告 |
| `independent-verify.json` | 用**另一套解析器**（`tests/test_gpt_edit.py` 中按规范独立实现的 `read_gpt`）重读输出 |

独立复核结果（全部为真，取自 `independent-verify.json`）：

| 检查 | 结果 |
| --- | --- |
| 主头部 CRC / 备头部 CRC | 有效 / 有效 |
| 主备条目数组逐字节相等 | 是 |
| 保护 MBR | 有效（含 `0xFFFFFFFF` 钳位） |
| 条目数 | 35（末尾依次为 `bk010`、`userdata`、`linux`） |
| `userdata` | 2,883,584–32,505,855 |
| `linux` | 32,505,856–62,201,850 |
| 33 个保留条目逐字节相等 | 是 |

回归测试：[`tests/test_gpt_edit.py`](../tests/test_gpt_edit.py) 共 15 项，覆盖合法夹具、精确扇区、备份表重写与 CRC、保留条目不变、头部与 MBR 不变、空隙为 0、拒绝条件（余量不足、非整数 GiB、扩容、`userdata` 不是最后一条、条目表已满、名称冲突）、CRC 损坏与主备不一致的检出、工具无设备代码、CLI 报告与不覆盖。`python -m unittest discover -s tests -q` 全部通过。

## 7. 未来 P4 的执行顺序（未授权，仅顺序约束）

1. **冻结与重测**：重新只读采集 GPT 与 `/data` 使用量。任何数值与本文不符即回到方案设计，不复用本文扇区。
2. **备份齐备**：八个启动分区、六个 LUN 的 GPT（两份独立副本）、`super` 元数据、文件级 `/data` 备份且完成恢复演练（见 [P3 数据备份](p3-data-backup.md)）。
3. **确定写入上下文**：写入 GPT 时 `userdata`/`super` 必须未挂载。当前 Android 用户空间内 `dd` 覆盖 LBA 1–33 与 62,201,851–855 **未经审查**；可选上下文只有原 Recovery（`fastboot boot` 原 recovery 镜像）或经过审查的最小 initramfs，但两者都还没有"写 68 个扇区"的白名单工具。**这一项是 P4 开始前的显式缺口，不得由操作者临时决定。**
4. **只写 GPT，不建文件系统**：写入本文第 6 节的 `sda-head.p3.bin`（LBA 0–33）与 `sda-tail.p3.bin`（LBA 62,201,822–855），回读校验 35 条条目与两份 CRC。
5. **先验证 Android 侧可启动性**：`userdata` 变小后原 F2FS 无法挂载，Android 会要求格式化/重建；这一步会清除 `/data`，属 P4 破坏性动作，需单独授权（`data_wipe_allowed`）。
6. **重建后再新建 ext4**：仅对 `linux` 分区 `mkfs.ext4 -L omarchy-root`，不得触碰其他分区；随后才安装根文件系统。

顺序不可交换：**格式化和恢复数据必须都在 GPT 校验通过之后**；任何一步失败都先执行第 8 节回退，而不是继续。

## 8. 回退

| 阶段 | 回退动作 | 数据后果 |
| --- | --- | --- |
| 仅写完 GPT、未重建 `userdata` | 用 `sda-head.bin`/`sda-tail.bin` 原位写回（散列见第 2 节），重启后原加密 F2FS 仍可挂载 | 无数据损失 |
| 已重建/格式化 `userdata` | 写回 GPT 只能恢复分区表；用户数据必须从文件级备份恢复 | 需完整恢复流程与时间 |
| 重建后 Android 无法启动 | 先写回 GPT，再用已验证的 `boot`/`recovery` 备份或原 recovery 镜像 `fastboot boot`；物理按键 Fastboot/Recovery 已实测可用 | 取决于备份完整度 |
| GPT 损坏且 Fastboot 不可用 | **本机无可用 EDL/QDL 救援**（9008 驱动 Code 39、无 firehose/QFIL），只能依赖 Fastboot/Recovery 物理入口 | 高风险，故 P4 前必须冻结并双份保存 GPT |

回退本身也是设备写入，同样需要 P4 级别的单独授权；本文不包含任何可执行命令。

## 9. 风险与未决

1. **加密 F2FS 无法挂载**：任何缩小都会使原文件系统失效，因此"只改 GPT 不动数据"在本机不成立。这是缩容路径的根本代价，不是实现细节。
2. **写入上下文缺失**：第 7 节第 3 步尚无经过审查的写扇区工具；在补齐前不得进入 P4。
3. **20 GiB 余量是策略值**：`userdata` 目标 113 GiB 相对当时已用 16.342 GiB 余量约 96.66 GiB，远超阈值；但执行前必须按最新使用量重算，工具强制要求显式传入 `--used-gib`。
4. **`sgdisk` 交互式改写不建议**：本机存在 `sgdisk`，但其默认会重排/对齐条目并可能移动分区，与本计划的"只改两个字段"不一致；应采用本文的确定性字节写入。
5. **OTA**：LineageOS OTA 不识别 `linux` 条目，但可能重建 `super`/`boot`；每次 OTA 后必须重读 GPT 并复核条目 1–35。
6. **`linux` 分区不加密**：根分区加密（LUKS2）与 rescue/NCM 解锁交互仍是未决项，不影响本轮扇区计划。

## 10. 验收标准（P4 之后）

- 设备回读 GPT：35 条条目、`userdata` 2,883,584–32,505,855、`linux` 32,505,856–62,201,850、主备 CRC 有效、保护 MBR 与原值一致。
- 条目 1–33 与本文第 2 节输入转储逐字节相等（除 CRC 指针外的头部字段不变）。
- Android 正常启动、Recovery/Fastboot 物理与软件入口可用、用户数据按 [P3 数据备份](p3-data-backup.md) 恢复并可读。
- `linux` 仅有 ext4 与 Omarchy 根内容，未创建其他文件系统。
- 至少一次失败演练：写回旧 GPT 后确认原系统仍可启动（在格式化之前完成）。

## 11. 关联文档

- [持久分区、启动与恢复方案](omarchy-persistent-plan.md)
- [P3 数据备份与恢复演练](p3-data-backup.md)
- [P0 只读存储测量](p0-storage-measurement.md)
- [P0 物理按键入口实测](p0-physical-rescue.md)
- [P0 EDL/QDL 救援能力确认](p0-edl-rescue.md)
- [分阶段验收与恢复](validation.md)

结构化机器可读版本：[p3-gpt-plan.json](p3-gpt-plan.json)。
