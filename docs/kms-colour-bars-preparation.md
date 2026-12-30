# DRM/KMS 色条验证：离线准备

当前构建入口已收紧为只生成 TEST_ONLY 诊断版，真实显示分支编译移除。
见 [SDE 离线修订](sde-einval-offline-review.md)。下文两个候选是先前阶段的历史设计，
当前不据此生成或执行显示候选。

后续 TEST_ONLY 实测已完成：前向配置返回 EINVAL，恢复配置检查通过，自动返回与
散列复核正常。详见 [实测记录](kms-test-only-live-validation.md)。下文保留构建阶段
状态，不能将静态通过当作实际显示许可或硬件验证通过。

已完成源码审查、色条程序、两个独立候选及静态校验。本轮没有连接手机、启动镜像、
切换屏幕模式、启动桌面、刷写或修改分区。已通过实测的查询／离屏候选未被覆盖。
完整散列与检查结果见 [kms-candidate-validation.json](kms-candidate-validation.json)。

## 两个候选

文件位于 `artifacts/kms-candidate`：

| 目录／镜像 | 日后临时启动时的行为 |
| --- | --- |
| test-only/apollo-kms-test-only-UNTESTED.img | 查询 DRM/DSI、KGSL，分配并填充色条缓冲区，仅验证前向和恢复 atomic TEST_ONLY，不实际提交模式 |
| display/apollo-kms-display-UNTESTED.img | 同样先验证两个 TEST_ONLY，再短时实际提交，显示约 3 秒并恢复 |

两者均保留原内核、DTB、现有 dtbo 配对和镜像加载字段，使用同一 NCM 参数，
父 PID1 在启动后 180 秒自动退出。原 NDK 静态父进程构建方式保留，仅将第三个固定
worker 替换为 `kms-colour-bars`；不执行 Vulkan 离屏负载。色条 worker 使用 GNU
arm64 用户空间及锁定 sysroot 的 libdrm，新增依赖已纳入精确归档检查和 ELF 闭包。

## 显示与恢复设计

- 从真实连接的 DSI connector 枚举完整模式，精确选取 1080×2400、60 Hz；不编造时序。
- 要求 connector 尚未绑定 CRTC，目标 CRTC 的 ACTIVE 与 MODE_ID 均为 0，没有 plane 已绑定它。
- 选择支持目标 CRTC、XRGB8888 的空闲 primary plane，要求 FB_ID、CRTC_ID 均为 0。
- 使用驱动 dumb-create／map 回调与返回的 pitch、size；检查尺寸、至少所需跨度及 64 MiB 分配上限。
- CPU 填充白、黄、青、绿、品红、红、蓝、黑色条。此测试不依赖 GPU 渲染，不证明桌面合成。
- 枚举并快照 connector、CRTC、plane 将修改的属性；同时准备恢复请求。
- 前向配置及恢复配置均先通过 TEST_ONLY。display 候选才执行真实提交、等待 3 秒、恢复快照。
- 恢复成功后释放 FB、mode blob、映射和 GEM handle；若实际提交后恢复失败，明确报告并退出，
  不把它记为成功，也不主动销毁仍可能扫描输出的资源。内核文件释放行为与实际恢复仍需实测。

严格的未占用前提避免接管继承的启动画面，但也意味着候选可能在该前提处拒绝继续。
若拒绝，应先审查当时的管线状态；本工具不会强制解绑或抢占现有输出。SDE 可能有额外的
atomic 属性约束，或不接受该线性缓冲区格式；遇到 TEST_ONLY 失败同样停止。

## NCM、退出与失败记录

沿用 `/status`、`/graphics` 和 `/return`。KMS 只在受限子进程执行，父进程继续服务 NCM
和原 180 秒 deadline；worker 最长 8 秒，不重置父计时。`/graphics` 第三项名称变为
`kms-colour-bars`，返回 TEST_ONLY、实际提交、恢复、错误阶段及 errno 等结果。

新的 `graphics/monitor_kms.py` 读取器默认按 test-only 结果判定；未来使用 display 候选时
需显式选择 `--kms-mode display`，且只有实际提交和恢复都成功才判为通过。
其余只读／自动返回参数沿用原观察器。读取器不启动镜像，也不提供任意命令执行。

8 秒限时可能在驱动调用或显示过程中终止 worker，不能保证替它完成恢复；原 180 秒退出
是后续返回路径，也无法保证从全局内核死锁恢复。当前没有实际显示或恢复成功的保证。

## 已完成的主机检查

68 项 Python 回归通过；主机 NCM／监督器测试将真实 reboot、设备创建和 worker exec
编译禁用。AArch64 色条自检仅操作内存，检查 pitch 填充不会覆盖行尾 padding；PID1
普通进程拒绝检查返回 64。没有向任何真实 DRM 设备发送 ioctl。

两个候选均通过精确文件白名单、cpio 父目录顺序、ELF 架构／NX／RPATH／依赖闭包、
boot-v2 字段、组件及 AOSP 独立解包检查。ramdisk 保持在已审查的 Recovery 压缩大小
范围和 32 MiB 展开上限内，整镜像低于原 128 MiB 范围。重复构建的镜像散列一致。
静态大小范围不是运行时 ABL 重定位或真实硬件兼容性的证明。

构建入口：在既有 WSL 编译环境中运行 `python3 graphics/build_kms.py`，只写本地候选目录。
实际启动仍暂停。未来应先单独验证 TEST_ONLY 的 NCM、管线状态和返回闭环，再按明确的
实机任务安排短时显示，前后复核原八个启动分区散列。
