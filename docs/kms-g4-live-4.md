# G4 绑定重试候选实测：全部自动化检查通过

候选 `fd9808b9c0c549a3f962359d61507be22f244133fea1faac1f19bc96bfa60f95` 已按授权完成一次 `fastboot boot` 临时实机验证，G4 自动化检查全部通过。没有启动桌面、刷写或修改分区。

## 实测结果

| 项目 | 结果 |
| --- | --- |
| NCM 采样 | 49 份状态采样、46 份 complete，传输错误 0；倒计时 176 → 2 秒；POST 次数 0 |
| 自动返回 | 观察开始后 212.2 秒完整启动 LineageOS；启动 ID 已改变；ADB 恢复 `uid=2000(shell)` |
| 分区散列 | 测试前后 boot、recovery、dtbo、vbmeta 等八项均与原备份一致 |
| `drm-query` / `kgsl-query` | 退出码均为 0，输出分别为 517 / 147 字节 |
| `kms-colour-bars` | 退出码 0，无超时、无截断，失败字段为 `"none"` |

`kms-colour-bars` 输出：

```json
{"g4":true,"commits":2,"keys":47,"motions":253,"clicks":24,"gpu_init_error":0,"g4_init_error":0,"g4_init_errno":0,"g4_connect_error":0,"g3":true,"vendor":20803,"gpu650":true,"rendered":240,"presented":240,"elapsed_ms":11957,"max_gap_ms":56,"flip_error":0,"vk_error":0,"vk_line":0,"stage":"kms-colour-bars","profile":"short-display","passed":true,"test_only_passed":true,"display_changed":true,"restored":true,"active_seen":true,"rotation_omitted":1,"failure":"none","crtc_id":184,"plane_id":80,"events":[0,0,0,0,0,-1,-1],"log":[0,""]}
```

- 图形检查 `drm-query`、`kgsl-query`、`wayland_gpu`、`ncm_keyboard`、`ncm_pointer`、`kms-colour-bars` 六项全为 true。
- `display_modeset_tested=true`、`shader_pipeline_tested=true`；使用 primary plane 80 / CRTC 184，提交 240 帧、240 次呈现，耗时 11957 ms，最大帧间隔 56 ms，7 个像素检查点共 1680 次校验通过，平均 19.988 FPS。
- 两个 Wayland `wl_shm` surface 提交完成（`commits=2`）；NCM 输入经 UDP 8081 到达并被 Wayland 客户端处理：主机发送 630 个移动、128 个方向键、64 个点击，worker 收到 253 个移动、47 个按键、24 个点击。
- 显示提交后 `restored=true`，DRM 状态已恢复。
- 诊断字段全部为 0，说明 2 秒有界等待重试解决了此前的 `bind() EADDRNOTAVAIL` 问题。
- 结构化记录中的 `visual` 为 `not-observed`：画面内容由 1680 次像素校验验证，本次没有额外的人眼观察记录。

[结构化实测记录](kms-g4-live-4.json)。原始证据：`artifacts/kms-g4/live-4.json`、`artifacts/kms-g4/fastboot-boot-4.log`、`artifacts/kms-g4/input-4.out`、`artifacts/live-validation/before-g4-4.json`、`after-g4-4.json`、`artifacts/kms-g4/uid-4.txt`。

G4 使用的是临时 RAM-only Wayland 双窗口验证，并非完整桌面；尚未启动桌面、刷写、修改分区或建立持久双启动。