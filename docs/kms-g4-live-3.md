# G4 诊断候选实测：定位 UDP bind 返回 EADDRNOTAVAIL

诊断候选 `7036ecc58318ed3542005e1bc5c62d1d39825c1c212c5316ebaba1c29574eb81` 已按授权完成一次 `fastboot boot` 临时实机验证，G4 仍未通过，但新增诊断码定位到具体失败分支。

## 实测结果

| 项目 | 结果 |
| --- | --- |
| NCM 采样 | 51 份完成状态，传输错误 0；倒计时 176 → 0 秒；POST 次数 0 |
| 自动返回 | 观察开始后 210.84 秒完整启动 LineageOS；启动 ID 已改变；ADB 恢复 `uid=2000(shell)` |
| 分区散列 | 测试前后八项均与原备份一致 |
| `drm-query` | 退出码 0，输出 517 字节 |
| `kgsl-query` | 退出码 0，输出 147 字节 |
| `kms-colour-bars` | 退出码 1，无超时或截断 |

诊断字段：

```json
{"g4":true,"commits":2,"keys":0,"motions":0,"clicks":0,"gpu_init_error":16,"g4_init_error":20,"g4_init_errno":99,"g4_connect_error":0,"vk_error":0,"vk_line":0,"failure":"gpu-init","plane_id":0,"events":[-1,-1,-1,-1,-1,-1,-1]}
```

- `gpu_init_error=16`：`gpu_init()` 在 `g4_init()` 处失败。
- `g4_init_error=20`：`g4_init()` 在最后一步 `bind()` NCM UDP 8081 时失败。
- `g4_init_errno=99`：`EADDRNOTAVAIL`，目标 `fe80::a11:0:0:2:8081` 在 worker 执行绑定时尚不可用。
- `g4_connect_error=0`、`commits=2`：Wayland 服务端/客户端、两个 `wl_shm` surface 及 keymap/enter 均已成功，前面的初始化码 1–19 均未触发。
- 主机 NCM UDP 8081 发送了 634 个移动、128 个方向键、64 个点击包；worker 收到计数为 0，未进入事件循环。真实显示提交、屏幕切换和桌面均未执行。

## 结论与下一步

此前 `gpu-init` 的模糊失败已收窄为：PID1 在 `setup_ipv6()` 中刚添加 NCM link-local 地址后立即启动 worker，`g4_init()` 在 IPv6 DAD/地址可用之前尝试 `bind()`，得到 `EADDRNOTAVAIL`。主机稍后能连接并完成采样，说明地址随后已变为可用。

下一步可离线在 `g4_init()` 中对 `EADDRNOTAVAIL` 增加**有界**等待重试（并保留 20/99 诊断码），重建并静态校验后再单独请求一次实机启动授权；不应直接重复启动当前镜像。

[结构化实测记录](kms-g4-live-3.json)。原始证据：`artifacts/kms-g4/live-3.json`、`artifacts/kms-g4/fastboot-boot-3.log`、`artifacts/kms-g4/input-3.out`、`artifacts/live-validation/before-g4-3.json`、`after-g4-3.json`、`artifacts/kms-g4/uid-3.txt`。