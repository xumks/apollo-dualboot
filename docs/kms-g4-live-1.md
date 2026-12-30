# G4 首轮实测：Wayland worker 被信号终止，未进入显示

首轮 G4 候选 `c8662f62a756363bf5169da338b5c7bcef351d98287f6d76470806c580ff2f59` 已完成一次临时实测，结果未通过。没有启动桌面、切换屏幕模式、刷写或修改分区。

## 实测结果

| 项目 | 结果 |
| --- | --- |
| NCM 采样 | 49 份完成状态，传输错误 0；RAM 根文件系统、块设备 0；倒计时 176 → 2 秒 |
| `drm-query` | 退出码 0，输出 517 字节 |
| `kgsl-query` | 退出码 0，输出 147 字节 |
| `kms-colour-bars` | 退出码 153，stdout 为空，无超时或截断 |
| 图形检查 | `wayland_gpu`、`ncm_keyboard`、`ncm_pointer`、`kms-colour-bars` 均为 false |
| 显示/着色器 | `display_modeset_tested=false`、`shader_pipeline_tested=false` |

监督器按 `128 + 信号号` 记录未正常退出的子进程，退出码 153 对应信号 25（SIGXFSZ），与 worker 被文件大小限制终止相符。首轮候选没有 `zero_file_limit_test` 标记，也没有首轮构建的 G4 pool 准备记录，worker 未输出任何 JSON，不能把本轮记为 Wayland/GPU/显示通过。

## 自动返回与散列

全程只发送 GET，未请求提前返回（POST 次数 0）。180 秒计时器触发后，主机在观察开始后 207.33 秒确认 LineageOS `24.0-20261107-NIGHTLY-apollon` 完整启动，`boot_completed=1`、`bootanim=stopped`，启动 ID 已改变。返回后 ADB 恢复普通权限 `uid=2000(shell)`。boot、recovery、dtbo、vbmeta、vbmeta_system、vbmeta_vendor、vbmeta_product、vbmeta_odm 八项分区散列在测试前后均与原备份一致。

## 后续离线状态

后续离线重新构建的 G4 候选位于 `docs/kms-g4-validation.json`（镜像 SHA-256 `4b31b357b3247971e3c55fcd09d725f736e61cc037a726188ce95c461b374388`）：把 memfd pool 的准备前移到 PID1 应用 `RLIMIT_FSIZE=0` 之前，并补充了 `zero_file_limit_test` 与 Wayland 依赖记录。该修复候选只完成离线构建和静态校验，`target_executed=false`、`hardware_validated=false`，尚未实机验证，不能作为 G4 通过证据。

[结构化实测记录](kms-g4-live-1.json) · [首轮离线候选报告](kms-g4-first-validation.json) · [后续离线候选报告](kms-g4-validation.json)。原始证据：`artifacts/kms-g4/live-1.json`、`artifacts/live-validation/before-g4-1.json`、`after-g4-1.json`、`artifacts/kms-g4/uid-1.txt`。