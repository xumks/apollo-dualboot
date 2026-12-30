# Apollo DualBoot

Xiaomi `apollo`（LineageOS 代号 `apollon`）上的原生 Linux 双启动：开机由 **Anthen's Menu** 在 LineageOS 24 与 Omarchy Mobile（Arch Linux ARM aarch64）之间选择，Linux 跑在独立分区上，不经过虚拟机。

## 当前状态（2026-12-31）

- **菜单已刷入并验证**：`boot` 分区是 Anthen's Menu 镜像（镜像本体 55,832,576 字节，sha256 `b30d784c…`），开机 16 秒倒计时后默认进入 Omarchy。
- **四个入口全部实测**：LineageOS、Omarchy、Fastboot、Recovery。触摸双击、音量键、电源键三种操作都可用。
- **持久系统可用**：4.19.325-cip136-st20-perf-omarchy + 持久 ext4 根，systemd 263 `running`、失败单元 0，Hyprland 0.57.2（llvmpipe 软件渲染）桌面稳定。
- **界面是手机形态**：主屏是图标网格（[Omamobile](https://github.com/derekross/omarchy-mobile) shell），应用全屏运行，顶部状态栏、底部手势条、应用抽屉与屏键都在，触摸点图标即可启动与返回。
- **未改动的分区**：`recovery`（`4c764efb…`）与 `dtbo`（`d9e1db27…`）与备份一致，未重新分区，`vbmeta` 未改。
- **切换代价**：选一次 LineageOS 就会重写 `boot` 分区（约 56 MiB）；LineageOS 侧要用一条命令把菜单写回来。

`EDL/QDL 救援在本机不可用`，所以任何写分区的操作都先在真机验证、再保留可回退镜像（见 [P0 EDL 结论](docs/p0-edl-rescue.md)）。

## 手机界面（Omamobile shell）

Hyprland 只是合成器，界面来自 Omamobile 的 `omamobile-shell`：主屏 4×6 图标网格与时钟、应用抽屉、状态栏、手势条、squeekboard 屏键。桌面形态的 waybar + foot 已经不再启动。

| 项 | 状态 |
| --- | --- |
| 来源 | `pkgs.omamobile.org` 与 `pkgs.omarchy.org` 的 `stable/aarch64`，`omamobile-shell 0.2.189` + `omarchy 4.5.0-3` + `omamobile-omarchy 0.1.68`（42 个上游补丁全部 applied） |
| 跳过 | `sddm`、`networkmanager`、`xdg-desktop-portal-gnome`、桌面主题与安全助手包：本机直接由 systemd 单元起会话，没有显示管理器和无线驱动 |
| 启动桥 | `/usr/local/bin/uwsm-app` shim：会话不是 uwsm 拉起的，`app.slice` 不存在，原版会让每个应用都启动失败 |
| 渲染 | 面板无 GPU 驱动，llvmpipe + `QT_QUICK_BACKEND=software` |
| 配置 | Omarchy 骨架（`~/.config/hypr`）+ `monitors.lua`（DSI-1 scale 2）+ `phone.lua`（窗口规则、状态栏、触摸手势）；主屏布局是 `~/.config/omamobile/home.json` |
| 应用 | 主屏 15 个：电话、短信、联系人、相机、Chromium、地图、图库、Amberol、计算器、时钟、日历、记事、设置、更新、AI 助手；开发工具（终端、vim、qv4l2 等）只留在应用抽屉里 |
| 图标 | 主题把图标主题设成 `Yaru-*`，所以要装 `yaru-icon-theme`，否则更新、AI 助手这类图标是空白方块 |

整套安装固化成 [scripts/install-omamobile-shell.sh](scripts/install-omamobile-shell.sh)，在设备上以 root 运行且幂等；[scripts/build-rootfs-image.sh](scripts/build-rootfs-image.sh) 会把同一批静态文件放进镜像。细节、坑与验证见 [P5 第十二轮](docs/p5-systemd-tail.md#第十二轮手机化界面omamobile-shell)。

## 为什么是“镜像交换”而不是 kexec

这棵 4.19 vendor 内核虽然能编译进 `CONFIG_KEXEC`，但 `relocate_kernel.S` 会清零 `x0`、`machine_kexec.c` 没有 `kimage->arch.dtb`，设备树系统拿不到 DTB；实机表现为 `kexec -e` 后整机复位回菜单，形成循环。按 5.4 的做法补 DTB 传递仍失败，于是菜单改成最稳的路径：**写 `boot` 分区 + 重启**，完全交给官方引导链。细节与失败证据见 [P5 实测与兼容性](docs/p5-systemd-tail.md)。

## 开机菜单（Anthen's Menu）

| 卡片 | 实际动作 |
| --- | --- |
| LineageOS · Android | 把 `/boot/android/boot.img`（当前这份 LineageOS boot）写回 `boot` 分区，`cmp` 读回校验后重启 |
| Omarchy · Mobile Linux | 直接退出，`graphical.target` 继续启动 Hyprland |
| Fastboot · Bootloader | 向 `misc` 写入 `boot-fastboot` 后重启 |
| Recovery · System recovery | 向 `misc` 写入 `boot-recovery` 后重启 |

- 音量加/减移动高亮，电源键确认；触摸屏双击卡片即确认。
- 触摸有 1.5 秒门限与 50 ms 最短按压，避免面板初始化时的幽灵触摸误切系统。
- 等 `keys>=2 && touches>=1` 再进入选择循环，躲开开机期 udev 的输入设备竞争。
- 源码：[menu/apollo-menu.c](menu/apollo-menu.c)、[menu/render.h](menu/render.h)、[menu/art.h](menu/art.h)（由 [menu/make_art.py](menu/make_art.py) 生成）、[menu/touch.h](menu/touch.h)、选项逻辑 [initramfs/chooser.h](initramfs/chooser.h)。

## 日常操作

```sh
# 从 LineageOS 回到菜单（会把当前 boot 存成链式镜像，再写菜单）
adb shell su -c 'sh /data/adb/apollo/apollo-boot-menu.sh'

# 只查看状态，不改任何分区
adb shell su -c 'sh /data/adb/apollo/apollo-boot-menu.sh --status'

# 只保存当前 boot，不写菜单
adb shell su -c 'sh /data/adb/apollo/apollo-boot-menu.sh --stash-only'
```

- **OTA 或 Magisk 修补 boot 之后**：跑上面第一条命令即可。工具先把被覆盖的 boot 转储到 `/data/adb/apollo/lineage-boot.img`，再通过 ext4 挂载写进 Linux 的 `/boot/android/boot.img`，最后写菜单并逐字节校验——菜单的 LineageOS 项因此总是链式启动“最新那份”boot。
- **只更新内核或 initramfs**（在 Omarchy 里）：`apollo-menu-install --image /boot/menu-boot.img`，写入后自动读回校验。
- **菜单丢失且进不了系统**：`tools/restore-menu-fastboot.sh`（默认取 `backups/*/boot-menu.img`，只 `flash boot`）。
- **回退成纯 LineageOS**：`fastboot flash boot backups/20261228T032658Z/boot.img`。

## 备份

`backups/` 只在本地，已被 `.gitignore` 排除：

| 目录 | 内容 |
| --- | --- |
| `backups/20261231T-dual-boot/` | 菜单整分区 `43bf257c…`、原厂 boot `3a4f3bd7…`、recovery `4c764efb…`、dtbo `d9e1db27…`、`manifest.json` |
| `backups/20261228T032658Z/` | 双系统改造前的 boot 原始备份 |
| `backups/20261229T-p0-gpt` | P0 阶段 GPT 转储 |

## 工程结构

```
boot/       启动镜像构建（AOSP boot header 复用原 DTB）
desktop/    手机壳的配置、launcher 桥与主屏种子（omamobile）
initramfs/  持久 initramfs、dispatch、选择逻辑
kernel/     内核配置审计与补丁（挂载接口、spawn、kexec 尝试）
menu/       Anthen's Menu 源码与字体/图形生成
scripts/    根镜像构建、分区与采集工具
tools/      菜单安装与 OTA/Magisk 恢复工具（Linux / Android / fastboot）
tests/      Python 单元测试与 C 选择器测试
docs/       分阶段实测记录
```

## 构建与测试

```sh
# 菜单（在设备上编译，依赖设备 libdrm）
scp -r menu root@<device>:/root/ && scp -r initramfs/chooser.h root@<device>:/root/initramfs/
ssh root@<device> 'sh /root/menu/build.sh'

# 根镜像（WSL2，root）
sudo scripts/build-rootfs-image.sh --tarball <arch-arm-tar> --output <img> \
    --menu-binary <apollo-menu> --android-boot <boot.img>

# 手机壳（在设备上以 root 运行，幂等；需要外网与准确时钟）
scp -r scripts/install-omamobile-shell.sh desktop/omamobile root@<device>:/root/
ssh root@<device> 'sh /root/install-omamobile-shell.sh --assets /root/omamobile'

# 测试
python -m unittest discover -s tests
```

当前 134 项测试通过（含“只写 boot、写后必校验”的工具守护测试与选择器行为测试）。

## 文档索引

**当前阶段**

- [P5 实测与兼容性：systemd 收尾、桌面、菜单与恢复工具](docs/p5-systemd-tail.md)
- [共享 boot 分区的方案与约束](docs/shared-boot.md)
- [Omarchy Mobile 持久分区、启动与恢复方案](docs/omarchy-persistent-plan.md)
- [启动方案与决策门槛](docs/boot-research.md)、[恢复与验收清单](docs/validation.md)、[本机基线](docs/device-baseline.md)、[来源与待核实](docs/sources.md)

**存储与分区（P0–P4）**

- [P0 只读存储测量](docs/p0-storage-measurement.md)、[P0 物理按键入口](docs/p0-physical-rescue.md)、[P0 EDL 救援能力](docs/p0-edl-rescue.md)
- [P1 持久内核](docs/p1-persistent-kernel.md)、[P1 持久 initramfs 与启动镜像](docs/p1-persistent-initramfs.md)、[内核构建入口](kernel/README.md)
- [P2 fastboot 演练与有界返回](docs/p2-rescue-return.md)
- [P3 分区计划](docs/p3-gpt-plan.md)、[P3 数据备份演练](docs/p3-data-backup.md)
- [P4 分区执行记录](docs/p4-partition-execution.md)、[P4 根文件系统安装](docs/p4-root-install.md)
- [P5 观测通道（未打通，根因已定位）](docs/p5-observability.md)

**图形与 KMS 验证（历史）**

- [图形离线构建与固定输入](graphics/README.md)、[Linux 显示与 Adreno 650 准备](docs/graphics-temporary-validation.md)、[Mesa/Turnip 运行库](docs/graphics-runtime-candidate.md)
- [离屏清屏与读回](docs/graphics-offscreen-live-validation.md)、[查询候选实测](docs/graphics-query-live-validation.md)
- [DRM/KMS 色条准备](docs/kms-colour-bars-preparation.md)、[TEST_ONLY 实测](docs/kms-test-only-live-validation.md)、[SDE EINVAL 审查](docs/sde-einval-offline-review.md)
- [rotation 恢复修正](docs/kms-rotation-restore-offline-fix.md)、[rotation 实测](docs/kms-rotation-live-validation.md)
- [plane/framebuffer 审查](docs/kms-plane-offline-review.md)、[七阶段 TEST_ONLY](docs/kms-plane-live-validation.md)、[日志预算](docs/kms-log-budget-offline.md)、[日志预算实测](docs/kms-log-budget-live-validation.md)、[日志窗口](docs/kms-stage-window.md)、[前向 EINVAL 实测](docs/kms-stage-window-live.md)
- [多 plane 筛选](docs/kms-plane-scan.md)、[替代 plane 实测](docs/kms-plane-scan-live.md)、[两秒色条](docs/kms-short-display.md)、[Plane 80 实测](docs/kms-short-display-live.md)、[15 秒变色](docs/kms-cycle-live.md)
- [G3 实测](docs/kms-g3-live.md)、[G4 Wayland 首轮](docs/kms-g4-live-1.md)、[G4 修复候选](docs/kms-g4-live-2.md)、[G4 诊断码](docs/kms-g4-diagnostics.md)、[G4 UDP 绑定](docs/kms-g4-live-3.md)、[G4 绑定重试](docs/kms-g4-bind-retry.md)、[G4 全部通过](docs/kms-g4-live-4.md)
- [临时 Linux 源码审查](docs/temporary-linux-review.md)、[最小 initramfs 与存储禁写](docs/initramfs-review.md)、[禁写内核离线构建](docs/kernel-storage-review.md)、[临时启动候选](docs/temporary-boot-candidate.md)、[无刷写验证状态](docs/live-validation-status.md)、[NCM 通信与退出](docs/ncm-validation.md)、[第二阶段实测](docs/stage2-review.md)

## 约束与风险

- 本机 **无 EDL/QDL 救援**：写坏 `boot` 只能靠 fastboot 回刷备份，写坏低层分区没有退路。
- 不重新分区；`userdata` 缩容已在 P4 完成，之后不再改动分区表。
- `vbmeta` 保持 `orange`（已验证自定义 boot 可启动），不追求绕过校验。
- 每次切到 LineageOS 都会重写 `boot`，这是没有可用 kexec 的固有代价。
- 原始采集、备份、固件、个人数据和密钥不提交仓库。

## 仓库与许可

<https://github.com/xumks/apollo-dualboot>

MIT 许可证仅适用于本项目原创文件；第三方代码、固件保留各自许可。
