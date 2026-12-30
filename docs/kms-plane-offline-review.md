# plane／framebuffer EINVAL 离线审查与有界诊断

本轮只操作电脑，没有访问手机、启动镜像、执行真实显示提交、启动桌面、刷写或修改分区。前向 EINVAL 尚未解决，以下是供后续明确授权的临时 TEST_ONLY 实验使用的诊断准备。

## 固定源码审查

10 个内核文件逐字节核对固定归档，提交仍为 `6b34d24765327d746074c8e53b5ad0d24a51acc7`。来源、散列与函数行号见 [源码索引](kms-plane-source-audit.json)。内核二进制、配置和 DTB 没有修改。

| 路径 | 对当前结果的解释与限制 |
| --- | --- |
| DRM core plane check | CRTC 与 FB 必须同时存在；检查 possible_crtcs、format/modifier、坐标及直接切换 CRTC。当前请求同时设置 FB／CRTC，Q16 和尺寸在边界内，不能由此排除其余检查 |
| format/modifier | `AddFB2` 成功只说明创建 framebuffer 成功；`drm_plane_check_pixel_format` 仍可能拒绝对应 plane 的 modifier。新增有界 IN_FORMATS 查询，不擅自换格式或清除约束 |
| SDE rotation／SSPP | plane 启用后进入旋转、缩放／decimation、排除区域、continuous-splash SSPP 所属 CRTC 和 framebuffer translation 检查。先前 inactive 基线没有覆盖全部路径 |
| framebuffer 安全属性 | `msm_fb_obj_get_attrs` 对无 import_attach 的原生 GEM 返回 EINVAL，但 `_sde_plane_validate_fb` 仅在该调用成功时检查安全属性冲突。因此不能把这个内部返回值直接认定为完整前向的根因 |
| CRTC 联合检查 | 加入 plane 后会进入 zpos／blend stage、multirect、secure session、source split、performance、ROI 等相关检查。模式单独通过，不代表这些路径已通过 |
| printk／blob ioctl | 固定源码确认 `/dev/kmsg` 为字符设备 1:11，NONBLOCK 无记录返回 EAGAIN，SEEK_END 只移动独立读游标；GETPROPBLOB 只在请求长度等于实际长度时复制数据 |

没有开启全局 DRM 调试、修改 driver checks、读任意内存、强制释放 splash 或改变面板时序。部分 DRM 拒绝点只用默认未开启的 debug 日志，日志为空不能证明驱动没有拒绝。

## 七个独立 TEST_ONLY 请求

每次重新分配请求，均带 `TEST_ONLY | ALLOW_MODESET`；没有任何真实提交。原属性快照不随对照修改。`steps` 数组按以下固定索引记录 errno：

| 索引 | 对照 | 相对完整请求的差异 |
| --- | --- | --- |
| 0 | 原状态基线 | 写回保存的合法原值，继续省略 inactive rotation=0 setter |
| 1 | 模式配置 | 仅 connector CRTC_ID、CRTC MODE_ID／ACTIVE |
| 2 | 未绑定 plane 的几何属性 | 保留模式、plane 几何、non_sec、rotation=1；省略 FB_ID／CRTC_ID，plane 维持未绑定 |
| 3 | 继承 translation | 绑定完整 plane／framebuffer，省略显式 fb_translation_mode setter，继承原值 |
| 4 | 完整前向 | 保持上一轮完整请求，作为主要拒绝点观察对象 |
| 5 | 64×64 矩形 | 相同 framebuffer／pitch／format／模式；仅将源、目标宽高同时缩为 64，位置仍为 0 |
| 6 | 原状态基线再检 | 与索引 0 相同 |

旧字段 baseline_errno、mode_only_errno、forward_test_errno、restore_test_errno 分别对应 0、1、4、6，兼容原 NCM 观察器。整体通过仍要求原基线、完整前向和末尾基线通过；其他对照是诊断，不作为“所有对照都必须成功”的门槛。

对照 2 可帮助区分属性 setter／未启用状态与实际 plane 启用检查；对照 3 观察显式 setter 与继承状态的差别；对照 5 观察几何尺寸／带宽相关性。单个 errno 变化不能唯一定位，也不保证小矩形在厂商管线上合法。没有增加 CRTC／plane 穷举或自动重试。

## 有界只读内核诊断

worker 在现有 RAM `/dev` 中创建固定 kmsg 字符节点，以只读、NONBLOCK、NOFOLLOW 打开，并将独立游标定位到末尾。没有日志写入、清空 ring、读取 `/proc/kmsg` 或修改调试参数。

总读取上限为 64 KiB、32 条记录，单条缓冲区 8192 字节，每次读取循环另有限时 20 毫秒，七次循环累计预算最多 140 毫秒；worker 的 8 秒限时和父进程 180 秒退出机制均保持不变。调度或内核自身卡死不受这些用户态预算保证。

输出仅保留一条最多 112 字节、已过滤和清理的 SDE／DRM 消息，优先完整前向阶段，其次优先详细 plane 错误，避免只留下外层失败摘要。记录采集阶段，不把异步 printk 的时间邻近关系当作调用因果证明。

`klog` 数组含义依次为：open_errno、seek_errno、read_errno、读取记录数、读取字节数、预算耗尽标志、消息采集阶段、消息截短标志、文本。权限不足、游标覆盖或其他读取错误会明确记录，不尝试提权、扩大日志范围或绕过保护。

新增 `linear_in_formats`：1 表示 IN_FORMATS 宣告 XRGB8888／linear 组合，0 表示未找到该组合，-1 表示不可读取／不存在，-2 表示超限／结构异常。先查询 blob 长度，最大 8192 字节，再读入固定缓冲区；格式数最多 256、modifier 数最多 128，检查偏移和长度。它是元数据证据，不等同于实际 scanout 通过。

## 候选与静态校验

镜像：`artifacts/kms-candidate/test-only/apollo-kms-test-only-UNTESTED.img`。

SHA-256：`252365d686ccc2677f9d56453d9b2553fcfd5c60938ef6e5a9b0f300439e1863`；大小 61612032 字节。上一轮实测镜像及源码保存在 `artifacts/kms-candidate/before-plane-diagnostics`。

校验包含固定来源核对、ELF 依赖闭包、NX／RPATH、严格 initramfs 白名单及父目录顺序、AOSP 独立解包、重复构建散列一致。NDK PID1 二进制与上一轮一致，NCM、HTTP 返回确认、监督器及 180 秒父 deadline 没有改动，现有 dtbo 保持保留要求。

AArch64 用户态自测覆盖 rotation 策略、pitch padding、日志过滤／清理／截短、空读与字节／记录预算、IN_FORMATS 边界。额外内存 mock 测试验证七次提交均带 TEST_ONLY、各阶段关键属性筛选、64×64 取值、请求快照不被改写，以及完整请求失败时仍执行末尾基线。`--display` 在设备访问之前返回 64，真实提交分支编译移除。主机 NCM／监督器测试及 68 项 Python 回归通过。未通过主机 QEMU 启动手机内核，也未访问图形设备。

详见 [构建记录](kms-candidate-validation.json)、[离线综合校验](kms-plane-offline-validation.json)。代表性完整结果低于原 1024 字节 stdout 上限；未来若输出截断，仍按失败处理，不能放宽成通过。

## 距离刷机的实际门槛

本次只完成诊断候选准备，不能声称显示问题已经修复。即使后续 TEST_ONLY 通过，也仍需要明确授权后的短时真实显示与恢复验证；180 秒退出 RAM 镜像不能当作持久 Linux 安装镜像刷入。完整 Linux 存储布局、双启动选择及可恢复安装方案尚未验收。当前继续保留 LineageOS、Recovery、Fastboot 和原 dtbo，不推进刷写或分区。
