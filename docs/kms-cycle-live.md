# Plane 80 的 15 秒变色与恢复验证

## 构建与静态检查

在 WSL 中运行 `python3 graphics/build_kms.py --cycle`。独立输出位于 `artifacts/kms-cycle/short-display/`，原两秒候选保留。镜像 SHA-256 为 `a328b56ec41d641d9c26ee8a592d3937e277d79295699116498ddcdeacad1d98`。

内核与 DTB 保持原样。与两秒版本相比，PID1 仅调整了第三个任务的两处超时判断。KMS 任务限时 25 秒，前两个查询仍各限 8 秒，父进程保留 180 秒退出机制。AOSP 独立解包、归档白名单、ELF 依赖、NCM 和监督进程测试通过。模拟测试验证了两次切换、等待中断、失败恢复和备用停用。Python 回归 70 项通过。详见[静态校验记录](kms-cycle-validation.json)。

## 预期画面与真实提交

固定 DSI 29、CRTC 184、primary plane 80，1080 × 2400，60 Hz。两个 XRGB8888 缓冲区均由 CPU 填充，每行 4352 字节。静态图案依次为八色竖条、蓝白红蓝横条、八色竖条，各等待 5 秒。实际可见时长受提交和面板刷新影响。

NCM 记录显示前向提交成功，活动状态回读一致。两次切换只更新 FB_ID，各自的 TEST_ONLY 和真实提交均返回 0。三次等待全部完成，恢复预检与提交成功，恢复后属性符合原始快照，未执行备用停用。此测试未启动桌面，也未测试 GPU 着色器。

## 实机观察与返回

观察者确认三段画面均可见，随后黑屏。恢复到原来未激活的 DRM 管线与黑屏相符，未重现启动画面。G2 的实屏色条、NCM 证据和自动返回条件均满足。无法据此确认面板私有状态或启动画面资源已完整恢复。

仅临时启动一次。RAM 根目录，块设备数为 0。NCM 取得 47 份完成状态样本，传输错误为 0，180 秒倒计时观测范围为 176 秒至 1 秒。未发送返回请求，监测开始后 206.45 秒确认 LineageOS 完整启动。启动前后 boot、recovery、dtbo 和五个 vbmeta 分区的 SHA-256 均匹配备份。ADB 已恢复至 UID 2000。无刷写或分区调整。

使用 `python graphics/record_short_display.py --cycle --visual sequence-black` 复核[本轮记录](kms-cycle-live.json)。目视结果来自观察者反馈。
