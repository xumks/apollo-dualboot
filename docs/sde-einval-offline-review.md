# SDE EINVAL 离线审查与 TEST_ONLY 诊断修订

本轮只操作电脑：没有访问手机、启动镜像、执行显示 ioctl、切换模式、启动桌面、
刷写或修改分区。已完成固定源码审查、兼容性修订、诊断候选构建和静态检查。
**尚不能离线确认上次 EINVAL 的唯一根因，也不声称新候选已在硬件上解决问题。**

源码来源与拒绝点索引见 [sde-einval-source-audit.json](sde-einval-source-audit.json)。
9 个关键文件逐字节核对原内核归档，固定提交仍是
`6b34d24765327d746074c8e53b5ad0d24a51acc7`，没有修改内核驱动。

## 已确认的约束与不能据此确定的原因

| 范围 | 固定源码中的检查 | 审查结论 |
| --- | --- | --- |
| mode／encoder | 物理 encoder 检查、ROI、DSC／mixer topology 资源预留 | 前向启用会进入这些路径，恢复到 inactive 不会完整覆盖它们；恢复 TEST_ONLY=0 不能排除这些错误 |
| plane／CRTC | `_sde_plane_validate_shared_crtc` 检查 continuous-splash 使用的 SSPP 与所属 CRTC | 标准 ACTIVE、FB_ID 等为 0，仍不足以证明启动画面私有资源已释放；旧工具仅按 possible_crtcs 选首个空闲项，缺少 encoder 当前路由优先级 |
| framebuffer | `_sde_plane_validate_fb` 对照实际安全属性与 fb_translation_mode | 原工具依赖默认值；新工具读取实际枚举，按名称选 non_sec，不猜数值、不请求 secure 模式 |
| geometry／scaler | src/dst 边界、旋转、缩放、multirect、ROI 和排除区域检查 | 标准宽高和格式正确并不能排除厂商约束；不盲目写 scaler、LUT 或私有拓扑属性 |
| pitch／分配 | dumb-create 使用驱动 align_pitch 和 SCANOUT、WC 标志 | 实测 4352 字节 pitch 大于 4320 的最低跨度，本身不是错误证据；继续使用驱动返回值 |
| 原子属性／ABI | 请求和恢复均需合法，mode blob 必须匹配 UAPI | 增加 mode blob 结构大小编译期断言；保留完整枚举时序，不手写 clock 或 blanking |

这是源代码支持的候选解释，不是从 errno=22 推导出确定的失败位置。没有通过关闭
驱动检查、抢占启动画面、变更 DTBO 或任意尝试参数来消除错误。

## 修订内容

1. 优先考虑 encoder 当前对应、且仍满足未占用条件的 CRTC，再考虑其他合法空闲 CRTC。
   connector、CRTC、plane 的占用保护全部保留，不强制解绑 continuous-splash。
2. 在属性存在时，显式请求已枚举的 non_sec 和零旋转；这些只加入 TEST_ONLY 请求，
   同时保存原值加入恢复请求。缺失私有属性不编造，枚举无法解析时停止。
3. 保留前向和恢复两次独立 TEST_ONLY 及独立 errno。新增完整关键 mode 时序和
   `props` 数组，每项为 `[property_id, 原值, 请求值]`，用于未来 NCM 只读观察。
   前 13 项依次为 connector CRTC_ID、CRTC MODE_ID/ACTIVE、plane 的 FB_ID、CRTC_ID、
   SRC_X/Y/W/H、CRTC_X/Y/W/H；其后是存在时的 fb_translation_mode、rotation。
4. **真实显示提交分支通过宏编译移除**，`--display` 在访问 DRM 设备之前直接返回 64。
   构建入口现在只生成诊断 TEST_ONLY，不重建或启动显示候选。

快照仅记录本程序读取的属性和准备的请求值，不是完整 SDE 私有状态转储，也不会
为了诊断读取任意文件或开放远程 shell。stdout 仍有 1024 字节上限；若被截断，
观察器必须将它当作失败，不据此推断通过。

## 当前候选与检查

镜像：`artifacts/kms-candidate/test-only/apollo-kms-test-only-UNTESTED.img`。

SHA-256：`89592f639c0c8e906ed4442467164a33f40c793e8fe873c33935930e5405a861`。

大小 61607936 字节。详情见 [kms-candidate-validation.json](kms-candidate-validation.json)。
原失败诊断镜像及源码已保留在 `artifacts/kms-candidate/pre-einval-review`，以前的
实测记录仍对应原 SHA-256，不对应本次新镜像。

检查包含：原归档来源核对、原内核／DTB／dtbo 关系与加载字段、严格 initramfs 白名单、
父目录顺序、ELF 架构／NX／RPATH／依赖闭包、AOSP 独立解包、相同输入重复构建散列一致。
主机 NCM／监督器回归、AArch64 pitch padding 自检、PID1 非 PID1 拒绝检查通过；
诊断二进制不含真实提交分支标记，主机用户态执行 `--display` 验证返回 64。
这些主机检查没有向真实图形设备发送 ioctl。68 项 Python 回归通过。

父进程仍是原 NDK 静态构建方式；NCM、固定 worker、8 秒子进程限时、512 MiB
地址空间限制、180 秒父 deadline 均保留。现有 dtbo 不替换，没有修改源内核配置。

## 后续边界

本次没有产生新的实机通过结果。未来只有在明确的 TEST_ONLY 临时启动任务中才能
采集新增快照，判断路由／默认属性是否相关；若仍返回 EINVAL，再依据实际数据审查
SDE 资源、mode 与 plane 配置。当前不推进真实模式提交或桌面。父计时器不能保证
从全局内核死锁恢复，原大小范围也不是新候选运行时布局的证明。
