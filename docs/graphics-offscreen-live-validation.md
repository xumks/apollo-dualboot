# Adreno 650 离屏清屏、复制与读回实测

本轮一次通过。通过 `fastboot boot` 临时运行离屏候选，Mesa/Turnip 使用手机原生
Adreno 650 完成清屏、图像复制到缓冲区和 64 个像素的逐项核对。NCM 持续可读，
没有发送返回请求；PID1 的 180 秒计时器自行触发重启，原 LineageOS 完整启动。

返回后八个启动相关分区散列均与原备份一致，包含 dtbo；ADB 已恢复 uid=2000(shell)。
没有刷写、修改分区、切换屏幕模式或启动桌面。

完整机器可读证据：[graphics-offscreen-live-validation.json](graphics-offscreen-live-validation.json)。

## 候选与运行路径

- 镜像：`artifacts/graphics-candidate/offscreen/apollo-graphics-offscreen-UNTESTED.img`。
- 大小：61571072 字节。
- SHA-256：`35d4d8b305ed3856f2fa9d196cd098d3a67ad243e338bc420eb02722fa4d4011`。
- Mesa：固定提交 `e24dc5bd1e7fe6101bdc866fb16a15a8fcae1aae`，构建版本 26.2.0-devel。
- 驱动路径：Turnip KGSL，单一固定 Vulkan ICD，不包含软件 Vulkan 驱动。
- 内核：原 storage-disabled `4.19.325-cip136-st20-perf-apollo-ram-review`。

这是手机上的原生内核和用户空间运行，未使用虚拟机。此前构建阶段的主机用户态
仿真检查不作为本次 GPU 成功的依据，本次结果来自手机 NCM 返回的实际 GPU worker。

## 实测结果

| 项目 | 结果 |
| --- | --- |
| GPU 名称 | Turnip Adreno (TM) 650 |
| Vulkan vendor ID | 0x5143 |
| 图像 | 8×8，R8G8B8A8_UNORM |
| 操作 | GPU 清红色 → GPU image-to-buffer copy → fence 完成 → CPU 映射读回 |
| 预期像素 | RGBA = [255, 0, 0, 255] |
| 核对数量 | 64 个像素全部一致 |
| Vulkan 结果 | VK_SUCCESS（0），failure=none |
| worker | 三个阶段均退出码 0，无超时、无截断 |
| NCM | /status、/graphics 持续可读，USB configured |
| Linux 根／存储 | RAM 根，持续报告 0 个块设备 |
| 屏幕 | 未创建 surface 或 present，未执行 modeset，未启动桌面 |

程序拒绝 CPU 设备，限定 Qualcomm Adreno 650；单一 KGSL-only Turnip ICD 与
成功的 GPU 提交／fence／像素读回共同确认了最小 GPU 命令路径。
KGSL 查询子项自身的 `hardware_acceleration_proven=false` 只表示“查询不能证明加速”；
后续独立的 Vulkan 离屏子项才完成本次 GPU 验证。

## 自动退出及分区复核

观察器仅发送 GET。即使三个阶段已完成，也继续采样等待自动退出，POST /return
次数始终为 0。180 秒从 PID1 启动计时，主机轮询不保证最后恰好采到 0；NCM
断开后继续只读观察 Android，确认新的 boot ID、sys.boot_completed=1 和 bootanim=stopped。

启动前后分别读取 boot、recovery、dtbo 和五个 vbmeta 分区，八个 SHA-256 均匹配
原始备份。最后执行 adb unroot 并只读验证 uid=2000(shell)。原始日志、完整采样及
分区证据保留在本地 artifacts，不公开设备标识。

## 结论边界

本轮通过的是原生 Adreno 650 的**离屏清屏／复制／像素读回**，不是完整图形 API
一致性、显式应用着色器、性能或桌面合成测试。屏幕扫描输出、跨 KGSL/SDE 的缓冲区
共享与同步、键鼠、持久双启动菜单等仍未据此验证。

八个启动分区散列一致不表示 userdata 或所有固件／PMIC 状态逐字节不变。
180 秒退出与 worker 限时也不能保证从全局内核死锁恢复。本轮按要求停止在离屏阶段。
