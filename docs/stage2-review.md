# 第二阶段：临时启动审查与救援验证

日期：2026-12-28。状态：启动相关镜像备份和校验完成；Recovery、Fastboot 软件入口返回 LineageOS 测试通过。Linux 临时启动仍未执行。

## 已观察

- ADB 在线，目标仍为 M2007J3SC / apollo，电量 79%。
- boot、recovery、dtbo 和 vbmeta 分区符号链接可读；普通 shell 无法据此完成镜像备份。
- 本机存在 Magisk 服务及 su。首次 `su -c id` 请求未返回，不能认定 root 已授权。
- 已增加 Python 二进制流备份工具，避免 Windows PowerShell 文本重定向损坏镜像。工具只允许固定启动分区清单；验证大小及读取前后设备散列与本地散列一致，输出在 Git 忽略目录。
- 工具已通过 Python 语法编译检查，尚未通过实机备份验证。

## 临时启动方案审查

社区资料将 Apollo 描述为非 A/B、Android boot header v2、附加 DTB 的启动方式。该信息必须与本机镜像头交叉核对。现成主线方案依赖清除 Android dtbo，因此当前不能用于本项目临时启动。

优先研究可独立携带设备树且保持现有 dtbo 完整的 RAM 镜像；若 Bootloader 无法满足，另行评估经临时载入的兼容 loader 与 kexec。尚无证据证明 Android 4.19 内核可直接安全 kexec 主线 Linux，不能将社区 Linux-to-Linux kexec 结果当作 Android 双启动证明。

社区还报告 warm reboot、显示关闭顺序、USB 角色及 watchdog 限制。后续镜像需针对这些状态审查，不依赖自动 watchdog 恢复；本轮不运行 Linux 镜像。

## 本轮操作顺序

1. root 只读授权成功后备份 boot / recovery / dtbo / vbmeta 系列，验证散列和镜像头。
2. 记录原系统身份与启动完成状态。
3. ADB 请求进入 Recovery；确认 Recovery 身份及 ADB，再请求返回系统；确认原 LineageOS 启动完成。
4. ADB 请求进入 Bootloader；Fastboot 仅做设备识别与 product / unlocked / slot 等只读查询，然后 reboot。
5. 返回 LineageOS 后复核启动状态及关键分区散列。

不执行 flash、erase、format、unlock、set_active、分区操作或 Linux 临时启动。重启测试仅能证明通过软件入口的返回路径，物理按键救援仍需独立验证。正常启动 Android / Recovery 可能产生常规日志，不能声称手机所有存储字节完全不变。

## 来源

- [Apollo packages README](https://github.com/royka1/Xiaomi-Apollo-pmOS-packages)：DTBO 与设备树冲突说明。
- [phone-nodes Apollo](https://github.com/crazynucfan/phone-nodes/blob/main/docs/apollo.md)：镜像格式和 kexec 相关社区报告，非本机验证。

上游 packages 源码已下载到本地忽略目录，固定提交：`4c52c8bc8f8bd23a0e31dcd944a15f838777c3e2`。

## 实际进展

- Magisk su 读取持续无响应，改用本机支持的 `adb root` 成功，实际身份 uid=0；未修改启动镜像。
- 备份位置：`backups/20261228T032658Z/`，仅本地，不提交固件。
- boot / recovery 各 128 MiB；dtbo 32 MiB；vbmeta、vbmeta_system、vbmeta_vendor、vbmeta_product、vbmeta_odm 各 128 KiB。
- 全部八个分区的读取前设备 SHA-256、本地文件 SHA-256、读取后设备 SHA-256 一致。
- boot / recovery 实测 magic 为 ANDROID!、header v2、page size 4096；kernel size 53467160，ramdisk 分别 1317517 / 15353275 字节。
- 原系统启动完成属性为 1，LineageOS 版本与基线相同。
- 执行 `adb reboot recovery` 后设备短暂 unauthorized，随后变为 recovery；ADB 确认 recovery 进程和 LineageOS 24.0 恢复环境，执行普通 reboot 返回原系统，sys.boot_completed=1、bootanim=stopped。
- 随后从 Android 进入 bootloader，Fastboot 识别 product=apollo、unlocked=yes；boot / recovery 均为 0x8000000 字节。current-slot 与 has-slot:boot 返回变量不存在，不能将此当作槽位值。
- 执行 Fastboot reboot 成功返回原 LineageOS 24.0-20261107-NIGHTLY-apollon，sys.boot_completed=1。前后 boot_id 不同，确认实际重启。
- 两轮返回后重新读取八个分区 SHA-256，与备份和本地镜像全部一致，见本地 post-rescue-verification.json。
- 最后执行 adb unroot 恢复普通 shell 权限。没有执行 flash、erase、format、unlock、set_active 或分区写入命令。

## 仍未验证的范围

软件进入 Recovery / Fastboot 及返回系统已验证；物理按键救援、完整数据恢复、GPT 备份、匹配 ROM/固件包准备、Linux RAM 启动能力仍未验证。上述八个镜像不是整机备份，不能据此进入分区阶段。Recovery 画面与交互未通过截图验证，仅验证 ADB 环境及恢复进程。

源码审查补充：deviceinfo 开启 kernel-on-update 刷写，不能直接用于本项目；USB 网络选项被注释，不能预设临时启动后可通过 USB 网络登录。initfs 模块含 remoteproc/DSP 驱动，不符合最小 RAM 启动镜像的既定目标。当前源码没有证明内部存储只读、保留现有 DTBO 或 Android 双启动可用。
