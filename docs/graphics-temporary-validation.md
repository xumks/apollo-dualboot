# Linux 显示与 Adreno 650 临时验证准备

后续更新：Mesa/Turnip 运行库、独立图形 supervisor 和 NCM `/graphics` 已构建接入，
查询／离屏两个候选已完成离线打包。当前证据见
[graphics-build-validation.json](graphics-build-validation.json)。下文保留上一阶段的
准备记录，其中“尚未构建／接入”的描述是该阶段的历史状态。后续查询实测已完成，
见 [查询实测](graphics-query-live-validation.md)；离屏渲染仍未启动。

本阶段完成源码／接口审查、现有 Android 的只读采集和电脑上的离线构建。没有启动新的 Linux 镜像，没有刷写、挂载 Linux 内部存储或修改手机分区；最终 ADB 已恢复普通 shell 权限。现有 dtbo、内核及已经实测通过 NCM 和 180 秒退出的候选镜像均保持不变。

机器可读结果见 [graphics-review.json](graphics-review.json)，详细分阶段约束见 [validation-plan.json](../graphics/validation-plan.json)。这些产物是验证准备，不是已经完成的硬件加速结果或可部署的图形镜像。

## 本机与源码证据

| 项目 | 已确认的证据 | 结论边界 |
| --- | --- | --- |
| GPU | Android 报告 Adreno650v3，驱动 kgsl-3d，节点 /dev/kgsl-3d0 | 不是上游 msm DRM GPU 接口；不能把 renderD128 存在当成 GPU 加速成功 |
| 显示 | msm_drm / qcom,sde-kms，DSI-1 connected | SDE 显示与 KGSL 渲染是两个接口，仍需分别验证 |
| 面板 | Android 列出 1080×2400 的 60/90/120/144 Hz 模式 | 临时显示测试优先选择实际枚举的 60 Hz 模式；不手写时序 |
| 面板选择 | `msm_drm.dsi_display0=qcom,mdss_dsi_j3s_37_02_0a_dsc_video:` | 原 Recovery 的运行参数也含此项；新 RAM Linux 须再观测，不能假定一定由引导器追加 |
| 原 DTB/DTBO | 原 Recovery 实测应用后的树中存在唯一选定面板、KGSL GPU 和 a650_zap 节点 | 保留原配对，不生成或替换 overlay |
| 显示配置 | 固定源码的 konadisp 配置启用 SDE/DSI；驱动提供 atomic、dumb buffer 和 PRIME 回调 | `.config` 中 DRM_MSM=n 不代表 techpack 未编译；回调存在仍不能证明实际分配／扫描输出可用 |
| fbdev | Android 无 /dev/graphics/fb0，候选 CONFIG_FB=n | 不采用 framebuffer 控制台或向 fb0 写像素的方案 |

内核仍固定为提交 `6b34d24765327d746074c8e53b5ad0d24a51acc7`。已核验原始归档，并提取 17 个相关源码／UAPI 文件到本地忽略目录；各文件散列记录在 [kernel-source-lock.json](../graphics/kernel-source-lock.json)。

## GPU 用户空间路线

固定审查的 Mesa 提交为 `e24dc5bd1e7fe6101bdc866fb16a15a8fcae1aae`，不是持续跟随 main。审查文件及散列见 [mesa-source-lock.json](../graphics/mesa-source-lock.json)。

该提交包含 Adreno 650 设备表和 Turnip KGSL 后端。其构建选项明确说明普通 Freedreno Gallium 不支持 KGSL；OpenGL 路线需后续评估 Zink over Turnip。因此先准备无窗口的 Vulkan 验证，不直接启动桌面或套用普通 GBM/EGL 示例。

已在不会访问设备的主机测试中编译比较 4 个属性值和 7 个核心 ioctl 编码，两套头文件一致；诊断工具也固定断言 64 位 KGSL 结构大小。这只覆盖选定的编译期 ABI。运行时的属性支持、上下文、内存分配、提交与同步仍必须实测，不能只凭头文件断言完整兼容。

KGSL 后端会拒绝启用 VK_KHR_display 的实例。离屏程序不请求该扩展，也不创建 surface。KGSL 渲染与 SDE 扫描输出之间的线性 DMA-BUF 共享及同步是后续单独工作；先不尝试零拷贝合成。源码还会探测 /dev/dma_heap/system 或 /dev/ion 以支持外部内存；当前尚未验证其 heap、分配和导出能力，不因 CONFIG_ION=y 就假定可用。

固定源码入口：[Mesa 构建选项](https://github.com/mirror/mesa/blob/e24dc5bd1e7fe6101bdc866fb16a15a8fcae1aae/meson.options)、[KGSL 后端](https://github.com/mirror/mesa/blob/e24dc5bd1e7fe6101bdc866fb16a15a8fcae1aae/src/freedreno/vulkan/tu_knl_kgsl.cc)、[设备表](https://github.com/mirror/mesa/blob/e24dc5bd1e7fe6101bdc866fb16a15a8fcae1aae/src/freedreno/common/freedreno_devices.py)。

## 固件与 RAM 边界

已从本机现有 `/vendor/firmware` 只读复制 7 个 a650 文件，共 102540 字节；复制前后手机端 SHA-256 与电脑副本逐个一致。文件包括 GMU、SQE、ZAP MDT／分段及 ELF 参考副本；原内容不修改、不补齐、不替换验证流程。原始文件只留在 artifacts，不进入公开仓库。

驱动同步请求 `a650_gmu.bin`、`a650_sqe.fw`，ZAP 通过既有 subsystem/PIL 路径请求相应固件。候选内核的默认查找路径包含 `/lib/firmware`；准备的固件 cpio 片段将原文件放到这个 RAM 路径，压缩后 47500 字节。它不是完整 initramfs 或启动镜像，也没有与已通过验证的候选合并。

固件必须在访问 GPU 之前、必要时在早期驱动请求之前就位，不能依靠先挂载 vendor/userdata 再取文件。缺失固件时，当前用户辅助回退配置可能导致等待，故 GPU open/ioctl 不得在 PID1 的 NCM 处理循环内执行。保留现有固件认证及加载机制，失败即报告并返回，不改变信任链。

## 准备好的工具

- [probe.c](../graphics/probe.c)：静态 AArch64 诊断程序，固定 DRM 查询或 KGSL 设备信息查询两种模式。校验字符节点和 sysfs 设备号，不设置显示模式、不提交 GPU 命令。主机版本编译时禁用设备入口，ABI／参数测试已通过。
- [vk_smoke.c](../graphics/vk_smoke.c)：已编译成 AArch64 目标文件的离屏测试源码。限定 Qualcomm Adreno 650，拒绝 CPU 设备；向 8×8 RGBA 图像清红色，复制到可读缓冲区，有限等待 fence 后逐像素核对。不请求显示扩展、不改变屏幕。
- `firmware-fragment-NOT-A-BOOT-IMAGE.cpio.gz`：仅包含固定固件白名单的本地 RAM 片段。
- [mesa-offscreen-options.txt](../graphics/mesa-offscreen-options.txt)：拟议的 KGSL-only 无窗口构建选项，关闭 shader 磁盘缓存；尚未完成目标 sysroot、loader 和全部依赖的构建锁定。

清屏／复制读回只验证最小 GPU 命令路径，不是着色器管线、OpenGL、屏幕合成或性能测试。当前 Vulkan 程序没有链接成可运行文件，尚无 Mesa 运行库包；不应把目标文件或编译成功写成硬件验证成功。

## 临时验证顺序与退出机制

1. **G0：接口发现。** 在独立图形 profile 中保留已验证 PID1，先建立 NCM；只创建固定白名单中的 RAM 字符节点。分别运行有限时诊断子进程，经 NCM 返回缓存 JSON。
2. **G1：离屏 GPU。** 完整固定并构建 AArch64 Linux 的 Vulkan loader、Turnip 及依赖，检查 ELF 解释器和 DT_NEEDED 闭包。所有库放 RAM，ICD 固定单一路径，不带软件渲染器；再执行离屏测试。
3. **G2：物理显示。** 根据枚举结果选择 60 Hz 模式及 plane 格式，审查 atomic 属性。先做 TEST_ONLY，再短暂显示 CPU 填充的色条；使用驱动返回的 pitch，不能假定 framebuffer 行跨度。该阶段的 modeset 程序尚未实现。
4. **G3：着色器与合成。** 前三步通过后，再验证 shader 绘制、跨 KGSL/SDE 的缓冲区与显式同步，最后评估 Zink／桌面。

图形代码必须在固定子进程运行；父 PID1 继续处理 NCM、`POST /return` 和原来的 180 秒 deadline，图形工作不重置计时。拟定单个 worker 8 秒限时、8192 字节结果上限，剩余不足 45 秒不启动新 worker。父进程用非阻塞 pipe 与 waitpid(WNOHANG)，避免等 GPU 阻塞返回机制。拟新增的 `GET /graphics` 只读取 RAM 中已完成的结果，不提供任意命令执行。

这套 supervisor／NCM 图形端点尚未接入，完整图形候选也未打包。接入时须新增严格的图形 initramfs 白名单，不能放宽现有 NCM-only 校验器。无论子进程限时还是 PID1 deadline，都无法保证从全局内核死锁恢复，物理电源键仍是救援手段。

后续每一次临时启动都使用 `fastboot boot`，校验候选散列，前后复核原八个启动相关分区、确认完整返回 LineageOS 并恢复普通 ADB。当前不开展刷写、分区、DTBO 替换或持久启动菜单工作。
