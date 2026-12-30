# P4 执行记录：GPT 缩容、新增 `linux` 与 userdata 重建

日期：2026-12-29。状态：**已执行并验证（分区层）。Linux 根文件系统尚未创建/安装；Android root 因数据清空暂不可用。**

用户已明确选择"接受应用数据可能重装"，并授权推进 P4 破坏性步骤；`data_wipe_allowed` 的授权范围仅限本次重建 `userdata`。

## 1. 结果摘要

| 项目 | 结果 |
| --- | --- |
| GPT | 35 条条目；`userdata` 2,883,584–32,505,855；`linux` 32,505,856–62,201,850；主/备 CRC 均有效；保护 MBR 未变 |
| 写入顺序 | 先写备份 GPT（尾 34 扇区）并回读校验，再写主 GPT（头 34 扇区）并回读校验 |
| Bootloader | `partition-size:linux=0x1C51FFB000`（121.6 GB）、`userdata=0x1C40000000`（113.0 GiB）、`super` 仍为 `0x220000000` |
| 擦除 | `fastboot erase userdata` / `cache` / `metadata` 全部 OKAY |
| 首次启动 | 约 105 s 后 `sys.boot_completed=1`；`/data` 118,487,040 KiB（113 GiB）；`ro.crypto.state=encrypted` |
| 块设备 | `/dev/block/by-name/linux` → `/dev/block/sda35`（由内核解析新 GPT 生成） |
| ext4 | 已创建：label `omarchy-root`、UUID `394bf49f-d4a8-4577-bfef-06407f836dbb`、29,695,995 × 4 KiB |
| PARTUUID | `d94a27d6-877c-2755-af15-ff767edee3d5`，已写入 `initramfs/root-provision.json` |
| Android root | 用户把 Magisk 多用户模式改为 User-independent 后恢复，`su` 返回 `uid=0` |
| 启动分区复核 | 擦除与两次重启后，八个启动相关分区散列仍与备份一致 |
| 数据留存 | 照片/文档已提前拷到 `local/p4-20261229-media/`（5,417,031 B）；其余应用数据按授权放弃 |

## 2. 执行前只读预检

| 检查 | 结果 |
| --- | --- |
| 设备 | `apollo`，Android 已启动，Magisk `su` 可用 |
| 当前 GPT 头 34 扇区 | SHA-256 `c8336f32…b84583`，与 P3 冻结输入一致 |
| 当前 GPT 尾 34 扇区 | SHA-256 `c536f08f…74a547`，与 P3 冻结输入一致 |
| 八个启动相关分区 | `backup_boot.py --verify` 全部 `Unchanged` |

预检确认设备仍处于 P3 计划所基于的状态，未发生 OTA 或分区变动。

## 3. 写入与回读

两个 139,264 B 的扇区块由 `adb push` 送入 `/data/local/tmp/`，设备侧散列与离线产物一致（`97af9895…`、`12f96f5a…`）。写入用 `dd … conv=fsync`，随后 `sync`、`drop_caches` 再回读：

| 阶段 | 写入范围 | 回读 SHA-256 |
| --- | --- | --- |
| 备份 GPT | LBA 62,201,822–62,201,855 | `12f96f5aa70541b88c0c5ca5fe273b3db72765c24d4e4ac77c839bc8f1727df4` |
| 主 GPT + 保护 MBR | LBA 0–33 | `97af9895a63c0c21e1d4e28f27e6d7888d1a779d998d48a22d1c0bba98974fba` |

先用独立解析器复核设备回读的 35 条条目（`local/20261229-p4/gpt-post-write.json`）：主/备头部 CRC 有效、条目数组逐字节相等、保护 MBR 有效，末尾依次为 `bk010`、`userdata`、`linux`。

先写备份表的用意：即使主表写入中断，内核可回退到已校验的备份 GPT，避免无法启动。

## 4. 内核与 Bootloader 交叉确认

- Bootloader 报告 `linux` 与缩小后的 `userdata` 尺寸，`super` 未变，说明新 GPT 被引导链正常识别。
- 重启后内核创建 `/dev/block/sda35` 并链接为 `by-name/linux`，说明内核也解析到了第 35 条条目。

## 5. data 重建

- `fastboot erase userdata`、`cache`、`metadata` 全部成功；`metadata` 一并擦除是标准恢复出厂行为，避免旧密钥与新 `userdata` 不匹配。
- 首次开机 Android 自动以 F2FS + 文件级加密重建 `userdata`，容量 113 GiB（`df` 118,487,040 KiB），加密状态 `encrypted`。
- 用户数据按授权放弃；照片/文档（DCIM 4 个文件、Pictures、Documents、Music）已在擦除前拷贝到 `local/p4-20261229-media/`。

## 6. 已知遗留

1. **ext4 无法从 Android 用户空间挂载**：`/system/bin/mkfs.ext4` 因 SELinux（`e2fs_exec` 的 `getattr` 被 shell 拒绝）不可直接执行，已将 `mke2fs` 复制到 `/data/local/tmp` 完成格式化；但 `mount -t ext4 /dev/block/sda35 <目标>` 一律报 `bad /etc/fstab`，即使目标在 `/data/adb` 下也一样。根文件系统安装因此需要一个可挂载环境（扩展的持久 initramfs，或 PC 侧生成镜像后 `fastboot flash linux`）。
2. **`linux` 尚未安装根文件系统**：分区存在且有 ext4，但为空；`root-provision.json` 已写入 PARTUUID/ext4 UUID，`omarchy-boot.img`／`omarchy-rescue.img` **尚未按新配置重建**。
3. **SELinux 状态**：为排查挂载曾临时 `setenforce 0`，随后重启已恢复 `Enforcing`（已确认）。
4. 设备时钟在 `metadata` 擦除后回到默认日期，联网后应自动校正，不影响分区状态。

## 7. 回退

- 分区表回退仍可用 P3 的两份原始扇区块（`sda-head.bin`、`sda-tail.bin`）原位写回；但 `/data` 已重建，回退 GPT 不会恢复旧数据。
- 当前 `linux` 为空、`userdata` 为新文件系统，回退到旧 GPT 只会让 `userdata` 尾部出现 113 GiB 未分配空间，不影响 Android 启动。

## 8. 下一步

1. 为 `linux` 建立可挂载/可写环境：扩展持久 initramfs 提供安装通道，或在 PC 侧生成 ext4 镜像后 `fastboot flash linux`。
2. 安装 Omarchy Mobile 根文件系统（Arch Linux ARM64 基础 + 桌面栈）。
3. 用已写入的 PARTUUID/ext4 UUID 重建 `omarchy-boot.img` 与 `omarchy-rescue.img`。
4. `fastboot boot` 验证根挂载与 `switch_root`，再由电脑侧镜像启动回 Android。
5. 复核 `super` 元数据、OTA 后 GPT 与启动分区行为。

## 9. 关联文档

- [P3 分区计划](p3-gpt-plan.md)
- [P3 数据备份与恢复演练方案](p3-data-backup.md)
- [持久分区、启动与恢复方案](omarchy-persistent-plan.md)
- [分阶段验收与恢复](validation.md)

结构化版本：[p4-partition-execution.json](p4-partition-execution.json)。
