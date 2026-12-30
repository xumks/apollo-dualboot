# P3 数据备份与恢复演练方案（未执行）

日期：2026-12-29。状态：**方案与介质/验算定义完成，尚未做任何备份或恢复操作；设备未连接写入、未格式化、未刷写。`flash_allowed=false`、`partition_edit_allowed=false`、`data_wipe_allowed=false` 保持不变。**

本文件回答 [持久方案](omarchy-persistent-plan.md) 第 6.1 节与第 7 节的门槛：在缩小 `userdata` 之前，`/data` 到底怎么备份、介质要多大、怎么证明能恢复。分区侧的精确定义见 [P3 分区计划](p3-gpt-plan.md)。

## 1. 结论摘要

1. **原始加密分区镜像不是迁移方案**。`userdata` 是 F2FS + fileencryption=ice + wrappedkey，镜像与分区大小绑定；分区缩小后旧镜像既不能挂载也不能"缩着恢复"。它只能作为"不缩容"情形下的整体回滚材料。
2. **唯一可行路径是文件级备份 → 重建较小 `userdata` → 恢复文件树**。这与第 6.1 节门槛一致，代价是必须接受 Android 侧的数据重建。
3. **本机 `userdata` 缩小属于必然**（`sda` 空闲为 0），因此"不缩容就无需迁移"的逃逸口不存在。
4. 数据量很小：P0 实测已用 **16.342 GiB**（8%），单份归档估算约 **18 GiB**。介质要求不是容量瓶颈，而是**两份独立副本 + 一次真实恢复演练**。
5. **P3 无法自证 Android 应用数据可恢复**：文件树恢复能否通过 FBE 密钥校验，必须在真正重建后的 `userdata` 上验证，而那是 P4 的破坏性步骤。因此 P3 的验收只能是"备份可用 + 文件级恢复可证 + 风险决策已书面确认"，并把"应用数据是否可解密恢复"列为 P4 的现场判定点与降级预案（第 6 节）。
6. 恢复演练必须落在能保留 Linux 元数据的文件系统（ext4）上；**Windows/NTFS 解包只能证明"可读"，不能作为验收**。

## 2. 现状数据

| 项目 | 实测值（P0，2026-12-29） | 说明 |
| --- | --- | --- |
| 块设备 | `/dev/block/dm-45`（`userdata` = sda34 的映射） | 备份走挂载点 `/data`，不直接读块设备 |
| 文件系统 | F2FS，`fileencryption=ice`、`wrappedkey`、metadata 密钥目录 | 加密由内核/Keymaster 参与 |
| 分区容量 | 237,271,020 KiB（226.279 GiB） | 与 GPT 226.281 GiB 差 2 MiB 元数据 |
| 已用 / 可用 | 17,136,148 KiB（**16.342 GiB**）/ 220,134,872 KiB | 8% 使用率 |
| 目标 `userdata` | 113.000 GiB | 余量约 96.66 GiB，远高于策略下限 |

注意：16.342 GiB 是**当时快照**。执行备份前必须重测；`scripts/gpt_edit.py` 强制要求显式传入 `--used-gib`，就是为了避免用旧值裁剪新数据。

## 3. 介质容量需求

单份归档按"tar 不压缩 + 元数据开销"保守估算为已用 × 1.1：

| 需求项 | 计算 | 数值 |
| --- | --- | --- |
| 数据量 | `df -k /data` | 16.342 GiB |
| 单份归档 | ×1.1 | 约 17.98 GiB |
| 副本 1（离线介质 A） | 完整归档 + 校验文件 | 约 18 GiB |
| 副本 2（离线介质 B） | 完整归档 + 校验文件 | 约 18 GiB |
| 恢复演练解压 | 完整展开 + 校验余量 | 约 18 GiB |
| PC 工作区 | 归档 + 解压副本 + 校验余量 | ≥ 60 GiB 可用 |
| **建议介质** | 两块**独立** ≥ 64 GiB 介质（U 盘/移动硬盘） | 各放一份完整归档 |

理由：64 GiB 单块装得下两份 18 GiB 归档，但**两份副本必须在不同物理介质上**才有意义；PC 本地另留工作副本，形成"设备 → PC → 介质 A → 介质 B"的四级留存。若重测后已用超过 40 GiB（单份归档超过 44 GiB），介质需上调到 128 GiB 级。

## 4. 备份方式取舍

| 方式 | 能否恢复应用数据 | 能否用于缩容 | 结论 |
| --- | --- | --- | --- |
| `dd` 原始镜像（整块 `userdata`） | 仅能原样写回同尺寸分区 | **否**：分区变小后无法写回，也无法部分恢复 | 不作为迁移方案；仅在"不缩容"情形下作为整体回滚材料 |
| 文件级 tar（保留 owner/xattr/SELinux） | 可能，需 P4 实测 | 是 | **采用** |
| `adb backup`（Android 旧接口） | 只有显式允许的应用，且已被大量应用禁用 | 是（但覆盖不全） | 仅作为个别应用的补充 |
| MTP/手工拷贝 `/sdcard` | 只有用户媒体，无应用数据 | 是 | 作为最小降级路径的兜底 |

结论：主路径是**文件级 tar**；原始镜像是可选的额外留档，不能替代第 4 行之后的任何一步。

## 5. 备份步骤（设备侧只读，写入只发生在 PC 与外部介质）

### 5.1 前置检查（只读）

```powershell
adb -s <serial> shell 'getprop ro.product.device'      # 必须为 apollo/apollon
adb -s <serial> shell 'id'                             # 需 root 或 su 可用
adb -s <serial> shell 'df -k /data'
adb -s <serial> shell 'su -c "du -k -d1 /data | sort -n"'
adb -s <serial> shell 'su -c "find /data -xdev -type f | wc -l"'
adb -s <serial> shell 'su -c "tar --help"'             # 先确认 tar 支持 --xattrs/--selinux/--numeric-owner
```

记录已用字节、文件总数、顶层目录用量，作为后续计数校验的基线。若 `tar --help` 不支持 xattr/SELinux 选项，必须改用经过审查的其它打包路径（例如在 PC 侧用 `adb exec-out` 拉取 `busybox tar` 的输出），**不得悄悄降级为不带元数据的 tar 而仍声称可恢复应用数据**。

### 5.2 写入量的停止条件

运行中的 Android 会在备份期间持续写盘，tar 只能保证**单文件最终一致**，跨文件没有快照语义。降低风险的次序：

1. 打开飞行模式、停止同步与下载、关闭聊天类应用的自动下载；
2. 需要更强一致性时，在 Recovery 中挂载 `/data`（LineageOS Recovery 支持用户凭据解密）后再打包，此时 Android 用户空间未运行；
3. 无论哪种方式，都要在归档完成后比对"备份期间新增/修改文件"的数量，并在报告中记录。

不建议为了备份而停用 Magisk 模块或改动系统状态：那会改变待恢复环境。

### 5.3 排除项（明确且有限）

只排除可再生成的易失内容，其余全部包含：

- `/data/local/tmp`
- `/data/dalvik-cache`
- `/data/system/package_cache`
- `/data/misc/adb`（含调试密钥，恢复后应重新授权）

**不得排除**：`/data/misc/vold`（FBE 用户密钥）、`/data/system/users`、`/data/data`、`/data/media`、`/data/app`。是否保留 `/data/misc/keystore` 需在执行时单独确认（见第 6 节）。

### 5.4 归档命令形态

Windows PowerShell 的 `>` 重定向会破坏二进制流（P0 已踩过 GPT 转储的坑）。归档必须走 Python 二进制文件对象，复用 [`scripts/backup_boot.py`](../scripts/backup_boot.py) 已验证的 `subprocess` + `open('xb')` 写法：

```python
with target.open('xb') as stream:
    subprocess.run([adb, '-s', serial, 'exec-out',
                    root_command('tar -c -C /data --numeric-owner --xattrs --selinux '
                                 '--exclude=./local/tmp --exclude=./dalvik-cache .')],
                   stdout=stream, check=True)
```

（示意：`adb`、`serial`、`root_command` 的取值方式与 `backup_boot.py` 相同；该命令只从设备读取，写入目标在 PC。）

执行时需新增一个与 `backup_boot.py` 同级的受审查脚本（设备型号校验、root 校验、大小上限、逐文件散列、`manifest.json`、禁止 `push`/`flash`/`erase`/`format`/`reboot`）。**该脚本尚未编写，属于 P3 的执行前提，不是本轮产物。**

### 5.5 校验（缺一不可）

| 校验 | 方法 | 通过标准 |
| --- | --- | --- |
| 归档完整性 | 归档前后 `SHA-256`（PC 侧两次读取） | 两次一致 |
| 可解析性 | `tar -tf <archive>` 退出码 | 0，且无 "Unexpected EOF" |
| 条目计数 | 归档条目数 vs 5.1 的文件总数（扣除排除项） | 差异必须逐条解释 |
| 内容抽样 | 取 20 个文件（按路径排序后等距取），设备 `sha256sum` vs 归档解出后的散列 | 20/20 一致 |
| 副本一致 | 介质 A 与介质 B 的归档散列 | 完全一致 |
| 清单 | `manifest.json` 记录设备、时间、命令、已用字节、文件数、归档散列、排除项 | 字段齐全 |

## 6. 加密与密钥的真实边界

`/data` 的明文透过 FBE 提供，密钥链大致是：用户凭据 → Keymaster/TEE（`keystore` 分区）→ 包装密钥（`/data/misc/vold` 与 `metadata` 分区）→ 文件级密钥。由此得到三个必须写进门槛的事实：

1. `keystore`、`metadata` 分区在本方案中不改动，TEE 状态也不变。这是"文件树恢复到新 `userdata` 后仍可能解密"的唯一依据。
2. 但**没有任何本机实测**证明：新建的 `userdata`（新 F2FS、新元数据）叠加恢复的 `/data/misc/vold` 文件树后，能通过 Android 的密钥校验。`metadata` 分区中的密钥槽与旧 `userdata` 的对应关系没有文档保证。
3. 因此必须准备判定与降级：
   - 判定点（P4，重建后首次开机）：能否通过锁屏凭据、`/data/data` 是否可读、相册是否可见；
   - 失败时的降级路径：只恢复 `/data/media` 与用户文档，应用重装并重新登录（应用内数据丢失）；
   - **降级路径必须在 P4 授权前由用户书面选择**，不能等失败后临时决定。

如果用户不接受"可能丢失应用数据"，唯一安全的替代是不缩小 `userdata`，即放弃内部 113 GiB 根分区方案（外部存储或不做持久双系统）。这一点在 [持久方案](omarchy-persistent-plan.md) 第 6.1 节已写明。

## 7. 恢复演练（P3 内可完成，不碰设备数据）

### 7.1 文件级恢复演练（必须做）

目标是证明"归档能完整展开且元数据正确"，在 ext4 上进行：

```bash
# 在一台 Linux 主机/虚拟机上（Windows 解包不计入验收）
truncate -s 20G drill.img
mkfs.ext4 -L drill drill.img
mkdir -p /mnt/drill && mount -o loop drill.img /mnt/drill
tar -xpf data-<date>.tar -C /mnt/drill
```

验收项：

| 检查 | 命令/方法 | 通过标准 |
| --- | --- | --- |
| 条目数 | `find /mnt/drill -xdev \| wc -l` | 与归档条目数一致 |
| 归属 | `stat -c '%u:%g %a'` 抽样 | 与设备 `stat` 对应项一致（Android uid/gid 数值） |
| 扩展属性 | `getfattr -d -m - <sample>` | 存在 `security.selinux` 等标签 |
| 内容 | 抽样 20 个文件 `sha256sum` | 与设备一致 |
| 总字节 | `du -sb` | 与归档清单偏差可解释 |

WSL2 的 `losetup`/`mount -o loop` 可用性需先验证；不可用则改用独立 Linux 机器或虚拟机，并在报告中记录用的是哪一种。**不允许**用 Windows 解包结果替代本节验收。

### 7.2 归档内容演练（不需要 Linux 也能做的部分）

- `tar -tf` 全量列举成功；
- 逐条比对排除项确实只有 4 条；
- 确认归档中存在 `/data/misc/vold`、`/data/system/users`、`/data/media` 的关键路径；
- 记录归档中最大的 20 个文件，确认没有意外的超大临时文件。

### 7.3 Android 侧恢复演练（P4 才能做）

| 步骤 | 内容 | 前置 |
| --- | --- | --- |
| 1 | 重建较小 `userdata`（破坏性，需 `data_wipe_allowed` 单独授权） | GPT 已按 [P3 分区计划](p3-gpt-plan.md) 写入并校验 |
| 2 | 在首次 Android 启动之前，以 Recovery/root 环境把归档解包回 `/data`，保留 uid/gid/xattr/SELinux 标签 | 7.1 已通过 |
| 3 | 首次启动，检查锁屏凭据、`/data/data` 可读性、相册、短信/通话记录等**用户指定**的关键应用 | 第 6 节判定点 |
| 4 | 失败则执行已确认的降级路径，并记录原因 | 用户已书面选择降级 |

第 2 步是本方案中唯一没有先例的操作，必须在 P4 的计划里单独写明命令与回退点，不能沿用"恢复镜像"式的想当然做法。

## 8. P4 准入清单（全部满足才可申请缩容）

1. 重测已用容量与文件数，归档与校验完成，两份副本在不同物理介质上且散列一致。
2. 7.1 文件级恢复演练通过，报告记录了 Linux 环境、uid/gid、xattr、抽样散列。
3. 七个启动相关分区与六个 LUN 的 GPT 双份副本散列复核一致（已有，需复核）。
4. 用户已书面选择：接受"应用数据可能需重装"的降级路径，或明确要求先做不缩容的替代方案。
5. GPT 写入上下文（`userdata`/`super` 未挂载）已审查，具备回退演练结果。
6. `data_wipe_allowed` 的单独授权已取得（仅覆盖重建 `userdata`，不覆盖其它分区）。

## 9. 风险与未决

1. **一致性**：运行中备份只有单文件一致性；数据库类应用可能处于中间状态。强一致需要 Recovery 挂载后打包。
2. **FBE 可恢复性未证**：第 6 节三项事实中第 2 项是本方案最大的不确定性，且只能由 P4 的破坏性步骤回答。
3. **Windows 无法验收元数据**：任何在 NTFS 上的解包都只能证明可读。
4. **归档工具能力未探**：设备 `tar` 是否支持 `--xattrs/--selinux` 需先只读探测，不支持时必须改路径而不是降级。
5. **介质可靠性**：两块介质都需在写入后回读校验；单块介质不做增量追加，避免"边写边坏"。
6. **时间不是指标**：本轮不评估备份耗时；以校验通过为唯一完成标准。
7. **EDL 不可用**：数据恢复失败时没有 9008 底层救援，只能靠 Fastboot/Recovery 与备份本身。

## 10. 关联文档

- [持久分区、启动与恢复方案](omarchy-persistent-plan.md)
- [P3 分区计划：缩容与新增 linux](p3-gpt-plan.md)
- [P0 只读存储测量](p0-storage-measurement.md)
- [P0 物理按键入口实测](p0-physical-rescue.md)
- [P0 EDL/QDL 救援能力确认](p0-edl-rescue.md)
- [分阶段验收与恢复](validation.md)

结构化机器可读版本：[p3-data-backup.json](p3-data-backup.json)。
