# G3 · Adreno 650 动画与实体屏幕

观察者确认光环连续移动，青色和橙色交替，动画结束后黑屏。DRM 属性回到测试前的未激活状态，开机画面没有重现。黑屏期间 NCM 继续响应。

## 实测

仅通过 Fastboot 临时启动一次，保留设备原有 dtbo。所有 NCM 样本均显示根目录在 RAM，块设备数为 0。取得 46 份完成状态样本，传输错误为 0。180 秒倒计时从剩余 176 秒观察到 2 秒，全程未请求提前返回。监测开始后 209.92 秒确认 LineageOS 完整启动，启动 ID 已改变。

启动前后 boot、recovery、dtbo、vbmeta、vbmeta_system、vbmeta_vendor、vbmeta_product 和 vbmeta_odm 的 SHA-256 均匹配原备份，ADB 已恢复普通权限（UID 2000）。未刷写或调整分区。可运行 `python graphics/record_short_display.py --g3 --visual sequence-black` 复核[本地记录](kms-g3-live.json)。

| 检查 | 结果 |
| --- | --- |
| 设备 | Turnip Adreno (TM) 650，厂商 0x5143 |
| 显示 | DSI 29、CRTC 184、primary plane 80，1080 × 2400，模式 60 Hz |
| Vulkan 计算着色器 | 240 帧，逐帧等待 fence，共 1,200 个像素检查通过 |
| KMS | 首帧完整原子提交，239 次仅切换 FB_ID，每次预检、提交、回读和恢复预检通过 |
| 时间 | 首帧激活检查后至最后一帧检查完成 11,957 毫秒，最长间隔 56 毫秒 |
| 恢复 | 原子恢复和属性回读通过，未触发备用停用 |

239 次更新除以 11.957 秒约为 19.99 帧/秒，目标为 20 帧/秒。该值衡量程序完成提交和检查的速率，未测量每个物理刷新周期。

## 数据路径与边界

[计算着色器](../graphics/g3.comp)按帧号生成光环、斜线背景和进度条。[Vulkan 程序](../graphics/g3_gpu.h)只在指定型号的 Turnip 设备上调度计算任务。每帧先做着色器写入到主机读取的内存屏障，等待最长 500 毫秒的 fence，再检查帧号标记、圆心、环内颜色和进度条两端。CPU 逐行复制 4320 个有效字节到空闲 XRGB8888 显示缓冲区，行跨度 4352 字节。两个缓冲区在阻塞原子提交后交替使用。

测试覆盖 GPU 计算着色器和 KMS 显示。未验证 DMA-BUF 零拷贝、图形光栅化管线、桌面合成器或 60 帧/秒渲染。没有启动桌面。

## 构建与校验

在 WSL 中运行 `python3 graphics/build_kms.py --g3`。镜像位于 `artifacts/kms-g3/short-display/apollo-kms-short-display-UNTESTED.img`，SHA-256 为 `597a017c1645103d59944f1c20ab1d20c1edc5bfb165abd56d05f056fe9017e3`。沿用原有 worker 名称和 short-display 协议，以 g3 字段及独立目录区分。

SPIR-V 校验、主机软件 Vulkan 的 240 帧测试、AArch64 模拟提交与异常恢复、ELF 依赖、归档白名单、AOSP 独立解包及 71 项 Python 测试通过。主机测试程序未打包。内核、DTB 和上一轮 15 秒版本的 PID1 保持不变，KMS 任务超时 25 秒，父进程倒计时 180 秒。详见[构建记录](kms-g3-validation.json)。
