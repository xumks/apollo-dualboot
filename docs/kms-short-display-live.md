# Plane 80 两秒色条实测

本次仅通过 Fastboot 临时启动一次[短时色条候选](kms-short-display.md)，保留原 dtbo。未启动桌面、刷写或调整分区。

## DRM/KMS 结果

DSI 29、CRTC 184、primary plane 80，1080 × 2400，60 Hz，XRGB8888。原 rotation 值为 0，提交和恢复时均省略该属性。

| 操作 | 返回值 |
| --- | --- |
| 初始恢复配置 TEST_ONLY | 0 |
| 完整前向 TEST_ONLY | 0 |
| 真实前向提交 | 0 |
| 激活状态下的恢复 TEST_ONLY | 0 |
| 真实恢复 | 0 |

两项备用操作均未执行（-1）。探针回读确认激活状态符合请求，恢复后受检属性与原快照一致。NCM 返回比对结果，未传输逐项属性原值。程序完成了 2 秒等待，观察者未看清屏幕，无法确认色条可见时长、颜色或面板恢复情况。G2 目视验证仍待完成。

## 自动返回与完整性

NCM 取得 49 份完成状态样本，传输错误 0 次。180 秒自动退出倒计时观测范围为 176 秒至 1 秒，未发送返回请求。监测开始后 207.28 秒确认 LineageOS 24.0-20261107-NIGHTLY-apollon 完整启动，启动 ID 已改变。

启动前后 boot、recovery、dtbo、vbmeta、vbmeta_system、vbmeta_vendor、vbmeta_product、vbmeta_odm 的 SHA-256 均与备份一致。已恢复普通 ADB shell（UID 2000）。

[实测数据与镜像散列](kms-short-display-live.json) · [本地证据校验脚本](../graphics/record_short_display.py)
