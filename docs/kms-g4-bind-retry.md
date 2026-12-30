# G4 NCM UDP 绑定重试候选

针对诊断候选实测得到的 `g4_init_error=20`、`g4_init_errno=99`（`EADDRNOTAVAIL`），已在 `g4_init()` 的最后一步 UDP `bind()` 增加有界重试并离线重建镜像。未访问手机。

## 修改内容

- 仅在 `bind()` 返回 `errno==EADDRNOTAVAIL` 时重试，等待 NCM link-local 地址完成 DAD/变为可绑定。
- 最多等待 2 秒：首次绑定失败后，以 50 ms 为步长最多再尝试 40 次；其他 `errno` 立即失败。
- 超时或非 `EADDRNOTAVAIL` 错误仍返回 `g4_init_error=20`，并保留最后一次失败 `errno` 到 `g4_init_errno`；成功时诊断字段保持 0。
- 其余 Wayland/GPU/显示/日志采集逻辑和 PID1 均未改动。

## 新候选

- 路径：`artifacts/kms-g4/short-display/apollo-kms-short-display-UNTESTED.img`
- SHA-256：`fd9808b9c0c549a3f962359d61507be22f244133fea1faac1f19bc96bfa60f95`
- 大小：61698048 字节；ramdisk：6876102 字节；worker SHA-256：`9ca5beddbf0f9e3d8ce17697ae5aee6215f495dc8b993b9c6d4d7617282c0697`
- PID1 `init` 仍为 `4534d95850fa63ed672ca5dade2b70576f05c4abdd33f353d75af195b230de08`；NCM、180 秒自动退出与现有 dtbo 保留要求未变。
- 前两个候选保留于 `artifacts/kms-g4/short-display-7036ecc5.img`、`short-display-4b31b357.img`，对应离线报告保留于 `docs/kms-g4-validation-7036ecc5.json`、`docs/kms-g4-validation-4b31b357.json`。

## 静态校验

- 两次独立 `python3 graphics/build_kms.py --g4` 生成相同散列 `fd9808b9…`。
- Wayland 主机模拟（`RLIMIT_FSIZE=0`）、240 帧主机着色器、显示流程 mock、PID1 guard、严格白名单/AOSP 解包/ELF 闭包及既有全部自测通过。
- 71 项 Python 回归测试通过。
- 候选仍为 `target_executed=false`、`hardware_validated=false`、`flash_allowed=false`；未访问手机、未启动桌面、未切换屏幕模式、未刷写或修改分区。

已按授权完成一次 `fastboot boot` 临时实机启动，结果见 [G4 绑定重试候选实测](kms-g4-live-4.md)：`kms-colour-bars` 退出码 0，`g4_init_error=0`、`g4_connect_error=0`，六项自动化检查全部通过，显示提交与恢复、NCM 输入及自动返回均成功；未刷写或修改分区。