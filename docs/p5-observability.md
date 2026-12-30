# P5 第一步：Linux 侧观测通道与启动诊断

目标：让运行在 `linux` 分区里的系统能把信息带出来。这台设备没有串口、没有 `CONFIG_VT`/fbcon 可用输出、没有 pstore、`adb` 在 Linux 中不可见，因此在 P4 之后，"怎么看到里面发生了什么"是继续任何工作的前提。

**勘误**　下文是早期实验记录。原采集器从内核日志开头读取 120 条即停止，实机最后一条时间戳为 3030 微秒。旧记录只能证明即将调用 exec，无法判定 systemd 是否执行。P6 本地镜像中 /usr/lib/systemd/system/default.target 已链接 graphical.target。Arch ARM 归档包含 systemd 261.2-1，[该版上游内核要求](https://github.com/systemd/systemd/blob/v261/README#L54)为至少 5.10。当前 4.19 内核低于支持基线。

---

## 1. 设计（三层，已实现）

### 1.1 USB NCM gadget

内核只有 `CONFIG_USB_CONFIGFS_NCM=y`（无 ACM、无 RNDIS），所以只做网络。参数直接复用本机临时验证过的 NCM 配置：

| 项 | 值 |
| --- | --- |
| VID / PID | `0x0525` / `0xa4a1` |
| UDC | `a600000.dwc3` |
| 接口名 | `apncm%d`（设备端 MAC `02:41:50:4f:4c:02`，主机端 `…:01`） |
| 地址 | `172.16.42.1/24`，由 gadget 脚本自己用 `ip` 配置 |

绑定逻辑在 `/usr/local/lib/apollo/usb-gadget`：等待 UDC 最多 120 s，`configfs` 建 gadget、写属性、`ln -s` 功能到配置、写 `UDC` 绑上，然后等 `apncm0` 出现并配地址。全过程写进探针（见 1.3）。

### 1.2 systemd 单元（全部放在 `sysinit`）

| 单元 | 作用 |
| --- | --- |
| `apollo-usb-gadget.service` | 调上面的脚本绑 NCM |
| `apollo-status-early.service` | `sysinit` 快照：`systemctl is-system-running`、UDC 列表、接口、地址、失败单元 |
| `apollo-status.service` | `multi-user` 再拍一次 |
| `apollo-sshd.service` | `ssh-keygen -A` + `sshd -D`，只允许公钥登录 root |

之所以全部放 `sysinit`：Arch Linux ARM 的 rootfs 归档**不带 `default.target`**，`multi-user.target` 到不了。曾加过 `default.target → multi-user.target` 的符号链接，结果更糟（见 §3），已撤掉，改为不依赖 `multi-user`。

`journald` 同时设了 `Storage=persistent`（`/etc/systemd/journald.conf.d/10-persistent.conf`），让日志落盘而非只在内存。

### 1.3 固定块探针（唯一可靠的取证手段）

在镜像构建期预分配三个 16 KiB 文件，先用非零占位内容写入，保证 `mke2fs -d` 真正分配块；构建后用 `debugfs -R 'blocks <path>'` 记下块号，运行期只做原位覆盖，因此块号终身不变，可以从 Android 直接 `dd` 回读：

| 文件 | ext4 块 | 分区内 LBA（4096 B/块） | 写入方 |
| --- | --- | --- | --- |
| `/apollo/gadget.bin` | 2247–2250 | 32,523,832 | gadget 脚本（每步一行） |
| `/apollo/status-early.bin` | 2255–2258 | 32,523,896 | `sysinit` 快照；诊断版 initramfs 的阶段日志 |
| `/apollo/status-boot.bin` | 2251–2254 | 32,523,864 | `multi-user` 快照；诊断版抓取的 kmsg |

注意事项：**全零文件会被 `mke2fs -d` 记录成空洞**（`Blockcount: 0`），必须先写非零占位；回读必须二进制安全（`adb pull` 或在 WSL 内重定向），PowerShell 的文本重定向会把二进制块转成 UTF-8 并插入 `\r`。

---

## 2. 内核重建（唯一实质进展）

`artifacts/kernel-persistent/final.config` 原先 `CONFIG_DEVTMPFS`、`CONFIG_FHANDLE` 都是 not set。没有 devtmpfs，systemd 只能把 `/dev` 挂成空 tmpfs，journald/udev 起不来；没有 `FHANDLE`，socket activation 也不可用。这正是用户空间完全静默的合理原因，所以先补内核。

改动：

- `kernel/configs/persistent-fragment.config` 新增（全部 `=y`）：`DEVTMPFS`、`DEVTMPFS_MOUNT`、`FHANDLE`、`CGROUP_PIDS`、`CGROUP_DEVICE`、`PID_NS`、`IPC_NS`、`SYSVIPC`（`IPC_NS` 依赖它）、`VT`、`VT_CONSOLE`、`FB`、`FRAMEBUFFER_CONSOLE`、`DRM_FBDEV_EMULATION`。
- `kernel/prepare_persistent.py`：`DEVTMPFS*` 从 `FORBIDDEN_ENABLED` 移到 `REQUIRED_BUILTIN`（`KEXEC` 仍禁止）；`ALLOWED_CHANGES` 收录新增项；新增 `DERIVED_CHANGES`，把 Kconfig 机械派生的符号（`HW_CONSOLE`、`FONT_*`、`FB_CFB_*` 等）计入 `derived_changes` 而不判为契约违规。
- `boot/candidate-plan.json` 的 cmdline 增加 `console=tty0 fbcon=nodefer firmware_class.path=/lib/firmware msm_drm.dsi_display0=qcom,mdss_dsi_j3s_37_02_0a_dsc_video:`，目标是让启动日志直接显示在手机屏幕上。

构建结果：

| 项 | 值 |
| --- | --- |
| Image | 53,495,832 B，sha256 `f22d8e279e8084e701c1396800fb8e696a3f8ff9f1b2d2c4c189da6435f6e0fe` |
| 版本 | `4.19.325-cip136-st20-perf-omarchy`（`LOCALVERSION` 未变） |
| 契约审计 | `config_contract_passed: true`，`required_missing: {}`，`forbidden_enabled: {}` |
| 打包后的启动镜像 | 55,828,480 B；root `46d3029ba8bfe52e97f9f05505fc74af0f77c059b4dd906cde966ba5a861b567`，rescue `26349a2f61c2d832a09856e75094bcdedb30d76c1272abe2c250ceabee7735de` |

---

## 3. 真机证据（五次启动，全部未建成通道）

| # | 镜像 | 结果 |
| --- | --- | --- |
| 1 | p5（观测层，无 `default.target`） | 探针全空；36 分钟无 NCM 枚举 |
| 2 | p5 + `default.target → multi-user` | 探针全空；无 NCM |
| 3 | p5b（+ P4 探针单元，60 s 后重启） | 探针全空；未按时返回（该轮 adb 判定不可信，见 §4.1） |
| 4 | p6（撤掉 `default.target`，IP/sshd 移到 `sysinit`）+ 新内核 | 探针全空；NCM 未枚举；屏幕全黑 |
| 5 | p6 + 新内核 + 阶段日志 | 见下，**拿到关键证据** |

第 5 轮的阶段日志（`/apollo/status-early.bin`，每次启动覆盖 64 字节一槽）：

| 槽 | 内容 | 含义 |
| --- | --- | --- |
| 0 | 占位符 | 该槽在 `make_directory(ROOT_POINT)` 之前写，此时 root 未挂载，路径不存在，写入失败（预期） |
| 1 | `s1 mounted-and-checked` | 双标识校验 + 挂载 + `os-release`/`sbin/init` 检查都通过 |
| 2 | `s2 writable` | 已转到读写（或脏卷直挂） |
| 3 | `s3 read-bash=1194408` | 从 ext4 连续读出 1.19 MB，**存储 I/O 正常** |
| 4 | `s4 chroot-ok` | chroot 成功 |
| 5 | `s5 about-to-exec` | 即将 `execv("/sbin/init")` |
| 6+ | 空 | exec 之后没有任何痕迹 |

配套的超级块读数（启动后从 Android 读 `linux` 分区）：

```
mnt_count 1        state 0x0001     incompat 0x000002c6     uuid 394bf49f…
```

`incompat` 带 `RECOVER`（0x4）表示文件系统曾被读写挂载且**从未正常卸载**；`s_mtime` 是 `0x0014xxxx`（RTC 未被设置，内核时钟约为 1970 年 + 15.5 天）。

综合起来：

1. initramfs 全部步骤都完成，包括 1.19 MB 的顺序读——**不是存储 I/O 卡死**；
2. `execv` 没有失败（失败会走有界救援：卸载 → 约 180 s 后重启回 Android，而实际从未重启）；
3. exec 之后的进程（systemd，以及此前试过的 bash 诊断脚本）没有执行任何可观测动作；
4. 文件系统停留在"已挂载未卸载"状态 → 进程挂住或 PID 1 死亡后内核按 `panic=0` 挂死。

也就是说：**`exec` 本身成功，但新的用户空间进程一启动就静默挂起**。补 `DEVTMPFS`/`FHANDLE` 并没有改变这一点。

另外，`console=tty0` 没能让日志上屏：屏幕全程全黑。本机此前只有离屏图形渲染验证，屏上控制台从未成功过，这条观测路径暂时不可用。

---

## 4. 工具与流程上的教训

### 4.1 adb 服务会被长时间轮询拖死

多轮后台 `for` 循环反复调用 `adb devices`（每次一个新客户端）后，adb server 进入卡死状态，`adb devices` 恒为空。这导致若干次"设备没有返回 Android"的判断实际上是**假阴性**（重启 adb server 后设备立刻可见）。今后：

- 不要用高频 `adb` 轮询做长时等待；
- 每次判定前 `adb kill-server` + `adb start-server`；
- 更可靠的是不看 adb，改看 USB 设备枚举（`Get-PnpDevice`）或固定块探针。

### 4.2 二进制回读方式

`adb exec-out > file` 在 PowerShell 里会被文本编码破坏（实测 4096 B 的目录块变成 4107 B，且非 ASCII 被替换为 U+FFFD）。正确做法是在 WSL 内调用 `adb.exe` 并用 bash 重定向，或 `adb pull`。

### 4.3 其它

- `debugfs -R 'cat <path>'` 只能看文本；目录内容要用 `debugfs -R 'stat <dir>'` 拿块号再回读解析。
- `mke2fs -d` 对全零文件生成空洞（见 §1.3）。
- 旧文档里"systemd 到 `sysinit.target` 约 420 s"的说法，与本次五轮实测**不一致**，见 §5。

---

## 5. 需要更正的历史结论

`docs/p4-root-install.md` 记载"探针镜像启动后 systemd 到达 `sysinit.target` 并干净重启"。按本次实测（五次启动、三种 root 内容、两版内核，用户空间零活动），这一条**不成立或至少不可复现**：当时看到的"干净卸载"同样可以用有界救援路径解释。P4 中确定成立的是：双标识校验、只读/读写挂载、`chroot`、`execv` 都被执行；用户空间没有验证过。

---

## 6. 下一步（未执行）

已经具备但没有跑完的一条取证路径（代码已在仓库里，默认不编译）：

- `initramfs/persistent.c` 中 `#ifdef APOLLO_STAGE_LOG` 提供：分阶段日志、1.19 MB 读测试、以及 `fork()` 一个只读 `/dev/kmsg` 的子进程，把 exec 之后的 kmsg 每行 128 字节写进 `status-boot.bin`。
- `scripts/prepare_persistent_initramfs.py --define APOLLO_STAGE_LOG` 生成诊断镜像；cmdline 临时加 `systemd.log_target=kmsg systemd.log_level=debug`（当前已恢复为不带该参数的正式 cmdline）。
- 该诊断镜像已构建（`artifacts/persistent-boot-stage`，root sha `8a06e71c…`）并真机启动过一次，抓取窗口 150 s；**尚未回读** `status-boot.bin`。

建议优先顺序：

1. 回读上一次诊断启动抓到的 kmsg，确认 exec 之后进程到底停在哪（若子进程也被 systemd 的 cgroup 清扫掉，则说明 systemd 至少启动了）。
2. 若仍无信息：把 NCM gadget 与地址配置搬进 initramfs（开机数秒内即可枚举），先把通道建起来，再回头解决用户空间。
3. 屏上控制台需要单独排查面板初始化（`msm_drm` + panel 参数是否足够），不要把它当作调试前提。

---

## 7. 复现命令

```bash
# 内核（WSL，非 root 用户以复用缓存）
python3 kernel/prepare_persistent.py --stage configure
python3 kernel/prepare_persistent.py --stage compile --jobs 8

# 根文件系统（含观测层）
bash scripts/build-rootfs-image.sh --tarball rootfs.tar.gz --output rootfs-p6.img \
  --uuid 394bf49f-d4a8-4577-bfef-06407f836dbb \
  --partuuid d94a27d6-877c-2755-af15-ff767edee3d5 --inodes 1048576 \
  --report rootfs-p6-report.json --status-map status-map-p6.json \
  --authorized-key apollo_ed25519.pub

# initramfs 与启动镜像（正式）
python scripts/prepare_persistent_initramfs.py --clang <clang> \
  --kernel-config artifacts/kernel-persistent/final.config
python boot/build_persistent.py --output-name persistent-boot-provisioned

# initramfs 与启动镜像（诊断）
python scripts/prepare_persistent_initramfs.py --clang <clang> \
  --kernel-config artifacts/kernel-persistent/final.config --define APOLLO_STAGE_LOG
python boot/build_persistent.py --output-name persistent-boot-stage

# 回读探针（二进制安全；块号见 §1.3）
wsl.exe -u root -e bash local/tmp/read_probes.sh
```
