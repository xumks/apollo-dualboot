# P2 实机演练：`fastboot boot` 持久镜像与有界返回

日期：2026-12-29。**本轮只执行 `fastboot boot`，没有 `flash`、`erase`、`format` 或任何分区写入。** 共 4 次临时启动，每次都在约 3 分钟后自行回到原 LineageOS，八个启动相关分区散列前后完全一致。

## 授权与范围

用户明确授权 P2「只 fastboot boot 验证」。因此本轮只做：

- `adb reboot bootloader`（已验证的软件入口）→ `fastboot boot <img>`；
- 只读采集（`getprop`、`sha256sum /dev/block/by-name/...`）；
- 结束后仍为原 `boot` 分区启动的正常 Android。

未执行：`fastboot flash`、`fastboot erase`、`fastboot format`、`fastboot oem`、GPT 读写、`/data` 挂载或修改。

## 使用镜像

| 代号 | 内容 | 镜像 SHA-256（rescue / root） |
| --- | --- | --- |
| B | `omarchy-rescue.img`（含 `/dev/kmsg` 镜像输出） | `0d3a2e57…c308db` |
| C | 修正 `wait_window` 后的正式产物 | `72e032dc…779166` / `bf32b1db…dd130` |
| D | 对照实验：仅把编译期窗口改为 45 s | `b2230ada…e3d0a3` |

四次运行的镜像均为持久内核（启用 UFS/SCSI/ext4）+ 原 DTB bundle + 未 provision 的 PID 1。

## 结果

计时统一从「fastboot 命令开始」到「adb 重新可见」；`uptime` 为该时刻 Android 开机时长，用于推算内核实际启动时间。

| # | 镜像 | 发送 → adb 可见 | 可见时 uptime | 推算 Android 内核启动 | 八个分区 |
| --- | --- | --- | --- | --- | --- |
| 1 | B（rescue，180 s） | 207.4 s | 未采集 | ≈ 193 s | 8/8 不变 |
| 2 | C（rescue，180 s） | 205.9 s | 14.24 s | **191.7 s** | 8/8 不变 |
| 3 | C（root 模式，未 provision） | 205.2 s | 13.20 s | **192.0 s** | 8/8 不变 |
| 4 | D（rescue，**45 s** 对照） | 65.9 s | 8.84 s | **57.1 s** | 8/8 不变 |

第 2、3 次相差 0.3 s，说明 180 s 窗口是稳定可复现的；第 4 次把编译期窗口改成 45 s 后，内核启动时间同步减少 **134.6 s**（配置差 135 s，误差 0.4 s）。

**这是因果证据，不只是相关性**：保持时长严格跟随我们编译进 PID 1 的常量，因此该时长由我们的 initramfs 控制，而不是 Bootloader 超时或其它回退机制。

第 3 次运行的是 `omarchy-boot.img`（`apollo.mode=root`）。由于 `root-provision.json` 仍为空值，PID 1 在 `find_root()` 里第一步就拒绝「本构建没有 provision 根分区标识」，从未打开任何块设备，随后进入同一条有界救援路径。这验证了「未配置时绝不探测/挂载存储」的默认安全行为。

## 分区完整性

四个时间点的 `boot`、`recovery`、`dtbo`、`vbmeta`、`vbmeta_system`、`vbmeta_vendor`、`vbmeta_product`、`vbmeta_odm` 散列全部相同，且与 `backups/20261228T032658Z/manifest.json` 一致。仅列两项代表值：

| 分区 | 实验前 = 实验后 |
| --- | --- |
| `boot` | `3a4f3bd7…81f0fceb` |
| `dtbo` | `d9e1db27…7914843a1` |

每次返回后 `sys.boot_completed=1`，Android 17 正常可用。原始时间线与散列在 `local/20261229-p2-rescue/`（本地，不提交）。

## 一次错误的中间判断（记录以免复述）

第一次运行后我曾根据一次**读取时机偏晚**的 `uptime` 推算窗口被压缩到约 169 s，并据此修改了等待实现。随后按统一口径重新计时发现第 1 次的实际耗时是 207.4 s，与第 2、3 次统计一致：**180 s 窗口当时并没有被缩短**，原先的推断是错的。

`wait_window()`（基于 `CLOCK_MONOTONIC` 的截止时间循环）仍然保留，但它的定位是**防御性加固**：PID 1 会静默丢弃无处理函数的信号，而信号仍会使 `sleep()`/`nanosleep()` 提前返回 `EINTR`。它不是对已观测缺陷的修复。

## 证明了什么

- 持久内核（启用 UFS/SCSI/ext4、`-perf-omarchy`）能通过 ABL `fastboot boot` 正常加载并启动，未因启用存储而立即崩溃。
- 静态 PID 1 能在真机上作为 PID 1 运行：挂 tmpfs、建节点、读 `/proc/cmdline`、按模式决策。
- 未 provision 时不打开任何块设备，直接进入救援。
- 救援路径的有界等待与 `reboot(RB_AUTOBOOT)` 生效，设备能自行回到原 `boot`（LineageOS），且四个分区零变化。
- `root` 与 `rescue` 两种镜像行为一致且可预测。

## 没有证明什么

- **根分区挂载与 `switch_root` 完全未验证**：没有 `linux` 分区，也没有任何 provision，合法路径从未走通。
- **看不到自己的日志**：返回后 `/sys/fs/pstore` 为空，`/data/system/dropbox` 中也没有 `*_LAST_KMSG`，说明本次重启没有留下可读的 pstore 记录（`CONFIG_PSTORE_RAM=y`、`ramoops_memreserve=4M` 存在，但 ABL 重启后记录未保留）。`/dev/kmsg` 镜像输出因此**尚未获得实证收益**；救援原因仍只能靠时长与行为推断。
- 显示、USB、充电、休眠、温控在启用存储后的回归：本轮无串口也无 NCM，画面全程不可观测。
- 救援窗口内的任何内部状态（是否扫描过 sysfs、`block_inventory` 结果）都无法读取。
- `omarchy-boot.img` 的「找到根并启动」路径从未执行。

## 结论与下一步

P2 的目标（**在不动分区的前提下确认镜像能启动并安全返回**）已达成，且分区零写入有散列证据。下一道门槛仍是 P3：`userdata` 填满整个 LUN，必须先完成 `/data` 备份与恢复演练，才能在 P4 缩容并创建 `linux` 分区；之后才能在 **P4 之后的独立授权**里把 `root-provision.json` 填上真实 PARTUUID/UUID 并验证真正的根挂载。

在此之前，任何 `fastboot flash` 仍然禁止：刷 `boot` 会覆盖 LineageOS 内核与现有 Magisk 修改，且本机 EDL 救援不可用。
