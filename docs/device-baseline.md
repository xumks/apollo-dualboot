# 本机只读基线

采集日期：2026-12-28。以下为实际 ADB 观察，不代表 Linux 验证结果。

| 项目 | 结果 |
| --- | --- |
| 型号 / 代号 | M2007J3SC / apollo；LineageOS 产品 apollon |
| 平台 | kona（SM8250 系列） |
| 当前系统 | LineageOS 24.0-20261107-NIGHTLY-apollon，Android 17 |
| 内核 | 4.19.325-cip136-st20-perf-g6b34d2476532 |
| Verified Boot | orange；解锁状态仍须 Fastboot 只读查询交叉核实 |
| boot | /dev/block/sde50 |
| recovery | /dev/block/sda28 |
| super | /dev/block/sda32，动态分区 |
| userdata | /dev/block/sda34 |
| A/B | 槽位属性为空，未见 boot_a / boot_b；当前证据指向非 A/B |
| /data 容量 | df 报告 237271020 KiB，约 226.28 GiB；不是原始 userdata 容量 |
| /data | F2FS；fstab 指定 fileencryption=ice、wrappedkey、metadata 密钥目录 |

不能使用空白的 flash.locked 属性推断解锁状态。部分 sysfs 读取被拒绝；不自动请求 root。

## 限制

原始 GPT、六个 UFS LUN 边界、逻辑/物理扇区、各分区起止 LBA、空闲区、`super` 元数据与 `/data` 使用量已于 2026-12-29 只读采集完成，见 [P0 只读存储测量](p0-storage-measurement.md)：GPT LBA 单位 4096 B，主存储 LUN `sda` 共 62,201,856 LBA，`userdata`（LBA 2,883,584–62,201,850）写满 LUN 尾部，空闲为 0。仍未备份任何分区以外的新增内容，物理按键进入 Recovery 尚未实测。挂载输出提示当前系统存在 Magisk / Zygisk 相关挂载；备份和恢复必须保留本机修改，官方 boot 镜像不能视为本机 boot 的等价替代。

`/data` 的剩余空间不意味着可直接缩容。加密 F2FS 不预设支持原地缩小；后期应评估完整备份、重建文件系统、恢复数据的迁移路径。保留系统与无损保留全部数据是两个需要分别验证的目标。
