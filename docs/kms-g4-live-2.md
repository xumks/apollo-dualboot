# G4 修复候选实测：SIGXFSZ 消除，但 GPU 初始化提前失败

修复候选 `4b31b357b3247971e3c55fcd09d725f736e61cc037a726188ce95c461b374388` 已通过 `fastboot boot` 完成一次临时实机验证，G4 仍未通过。没有启动桌面、切换屏幕模式、刷写或修改分区。

## 实测结果

| 项目 | 结果 |
| --- | --- |
| NCM 采样 | 53 份完成状态，传输错误 0；倒计时 176 → 1 秒；POST 次数 0 |
| 自动返回 | 观察开始后 211.5 秒完整启动 LineageOS；启动 ID 已改变；ADB 恢复 `uid=2000(shell)` |
| 分区散列 | 测试前后 boot、recovery、dtbo、vbmeta 等八项均与原备份一致 |
| `drm-query` | 退出码 0，输出 517 字节 |
| `kgsl-query` | 退出码 0，输出 147 字节 |
| `kms-colour-bars` | 退出码 1（正常退出，不再是 153/SIGXFSZ），无超时或截断 |

`kms-colour-bars` 输出：

```json
{"g4":true,"commits":2,"keys":0,"motions":0,"clicks":0,"g3":true,"vendor":20803,"gpu650":false,"rendered":0,"presented":0,"elapsed_ms":0,"max_gap_ms":0,"flip_error":0,"vk_error":0,"vk_line":0,"stage":"kms-colour-bars","profile":"short-display","passed":false,"test_only_passed":false,"display_changed":false,"restored":false,"active_seen":false,"rotation_omitted":0,"failure":"gpu-init","crtc_id":184,"plane_id":0,"events":[-1,-1,-1,-1,-1,-1,-1],"log":[0,""]}
```

- 图形检查 `drm-query`、`kgsl-query` 为 true；`wayland_gpu`、`ncm_keyboard`、`ncm_pointer`、`kms-colour-bars` 均为 false。
- `display_modeset_tested=false`、`shader_pipeline_tested=false`；没有执行真实显示提交、屏幕模式切换或桌面启动。
- 主机经 NCM UDP 8081 实际发送了 634 个移动、128 个方向键、64 个点击包；worker 收到的计数仍为 0，因为它在事件循环开始前已失败退出。

## 失败位置分析

- 首轮的 `SIGXFSZ` 已消除：worker 以退出码 1 正常结束，而不是 153（`128+25`）。
- `vk_error=0`、`vk_line=0` 表明 `gpu_init()` 中没有 Vulkan `CHECK` 失败；`commits=2` 表明 Wayland 客户端/服务端的两个 `wl_shm` surface 已成功提交。
- 结合源码顺序，`gpu_init()` 在调用 `g4_init()` 之后的路径只有 `CHECK` 失败会返回 0，因此当前证据指向 `g4_init()` 本身返回 0。主机 mock 测试只覆盖 `simulate` 分支，未覆盖设备上 `g4_init()` 尾部的 NCM UDP 8081 socket 配置、`if_nametoindex("apncm0")`、`SO_BINDTODEVICE` 和 `bind()` 路径；现有产物不能进一步区分具体分支。
- 下一步应离线为 `gpu_init()`/`g4_init()` 各失败分支补充无歧义的诊断码，重新构建并静态校验后，再单独请求一次实机启动授权；不建议直接重复启动同一镜像。

[结构化实测记录](kms-g4-live-2.json)。原始证据：`artifacts/kms-g4/live-2.json`、`artifacts/kms-g4/fastboot-boot-2.log`、`artifacts/kms-g4/input-2.out`、`artifacts/live-validation/before-g4-2.json`、`after-g4-2.json`、`artifacts/kms-g4/uid-2.txt`。