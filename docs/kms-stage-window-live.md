# 完整前向 TEST_ONLY 因启动画面占用 SSPP 被拒绝

本次内存临时启动的候选 SHA-256 为 `a17c76744c836bb9da71039d3fc2f737f2a82193c31d186e9b7c58db0a821d29`。NCM 的完整前向窗口捕获了以下原始消息。

    [drm:_sde_plane_validate_shared_crtc:2556] [sde error]plane58 pipe:1 used in cont-splash on crtc:129

| 阶段 | TEST_ONLY 请求 | errno | 读取条数 | 匹配条数 |
| --- | --- | ---: | ---: | ---: |
| 0 | 原基线 | 0 | 2 | 0 |
| 1 | 仅模式 | 0 | 0 | 0 |
| 2 | 未绑定 plane 的几何属性 | 0 | 0 | 0 |
| 3 | 绑定并继承 translation | 22 | 1 | 1 |
| 4 | 完整前向 | 22 | 1 | 1 |
| 5 | 64×64 源与目标 | 22 | 1 | 1 |
| 6 | 恢复基线 | 0 | 3 | 0 |

七个窗口均定位成功，合计读取 8 条共 756 字节。阶段 0 和 6 达到各自条数上限。阶段 4 未受限，摘要完整，读取无错误。程序只保留一条最佳匹配，无法逐字核对阶段 3 和 5 的消息。多次 NCM 采样观察的是同一次测试的缓存结果。

## 拒绝路径

本次请求把 plane 58 绑定到 CRTC 184。固定内核的 sde_plane.c 第 2530 行起检查启动画面的 encoder 所属 CRTC。若目标 CRTC 不同且 SSPP 编号与启动画面占用的管线相同，就打印本次捕获的消息并返回 -EINVAL。未绑定时跳过此路径。该检查在 framebuffer 安全属性检查之前执行，失败后直接返回。诊断已定位本次拒绝点，其他组合能否通过仍未验证。

sde_kms.c 第 2664 行起记录启动画面的 encoder 和 CRTC，随后配置 active 和 mode。第 2546 行起的启动画面 plane 遍历会检查 pipe 和源地址，未在该循环中写入标准 plane 绑定。候选的空闲检查因此无法保证底层 SSPP 空闲。源码散列见 [固定内核索引](kms-plane-source-audit.json)。

plane 58 的 IN_FORMATS 状态为 -1，errno 为 0，完整枚举未找到该属性。该结果不能推断 linear 支持情况。DRM/DSI、KGSL 查询通过，KMS worker 返回 1，无超时或输出截断。实际显示未改变，恢复基线仅检查未启用状态。

下轮可离线准备枚举同一 CRTC 上其他兼容且闲置的 plane，用独立 TEST_ONLY 和逐次日志判断可用性。保留启动画面的占用保护，避免硬编码对象编号或直接改用已占用的 CRTC 129。

## 自动返回与散列

53 份完整采样的结果一致，RAM Linux 报告 0 个块设备。NCM 倒数从 177 秒观察到 1 秒，全程未发送 POST。180 秒自动退出后，主机在观察开始后 208.58 秒确认 LineageOS 24.0-20261107-NIGHTLY-apollon 完整启动，启动动画已停止。前后 Android 和临时 Linux 的启动 ID 各不相同。

boot、recovery、dtbo 和五个 vbmeta 分区的 SHA-256 在测试前后均匹配原备份。已恢复 ADB uid 2000。本轮只临时加载一次，未切换显示模式、启动桌面、刷写或修改分区。详见 [结构化记录](kms-stage-window-live.json)。
