# 内核日志逐阶段预算、筛选核对与 IN_FORMATS 状态区分

本轮只做离线改进、源码核对、候选重建与静态校验；没有访问手机、启动镜像、切换屏幕模式、执行真实显示提交、启动桌面、刷写或修改分区。NCM、180 秒父进程退出、8 秒 worker 限时和现有 dtbo 均保持原要求，完整前向 EINVAL 仍未解决。

## 上轮观测与改进目标

上轮七阶段 TEST_ONLY 结果为 `[0,0,0,22,22,22,0]`，只读 kmsg 输出为 `klog=[0,0,0,32,1974,1,-1,0,""]`：读取在 32 条记录上限处耗尽，未留下可匹配消息，也无法判断记录被哪一阶段消耗，或完整前向阶段是否还有预算。本轮针对这一限制改进采集，不开启全局 DRM 调试，也不扩大日志类型。

## 逐阶段计数与前向预算预留

- 总预算保持 64 KiB、32 条记录，单次读取循环 20 毫秒，七阶段累计仍最多 140 毫秒。
- 新增常量对应七个固定阶段：`KLOG_PHASES=7`、`KLOG_FORWARD_PHASE=4`；在编译期断言与 `STEP_COUNT`、`FULL_FORWARD` 一致。
- 在完整前向阶段之前（阶段 0–3），采集停在 16 条记录或 32 KiB，为完整前向阶段至少保留 16 条记录与 32 KiB 预算；阶段 4 可使用完整总预算，阶段 5–6 在阶段 4 之后仍可使用剩余预算。
- 新增输出字段：
  - `klog_stages[7]`：各阶段实际读取的记录数；
  - `klog_matches[7]`：各阶段通过筛选条件的记录数（即使最后未成为选中消息）；
  - `klog_reserve_hit`：早期阶段因预留上限而停止；
  - `klog_budget_phase`：首次触发预算、预留或 20 毫秒时限的阶段。
- `budget_hit` 保留原含义（总记录／字节上限或单次时限触发）；`klog` 原九项布局不变，`phase` 仍为选中消息的采集阶段。记录采集阶段只表示上下文，不等同于异步 printk 的调用因果。
- 上轮 32 条未匹配记录将可由 `klog_stages` 定位来源阶段；若完整前向仍无匹配，也会留下阶段 4 的读取数与筛选匹配数，而不是仅剩“预算耗尽且无消息”。

## 日志筛选条件核对

逐字节核对固定归档中的 14 个内核文件，提交仍为 `6b34d24765327d746074c8e53b5ad0d24a51acc7`；行号和散列见 [源码索引](kms-plane-source-audit.json) 的 `log_filter_audit`。

| 源码路径 | 实际格式与级别 | 当前筛选 |
| --- | --- | --- |
| `sde_plane.c` 的 `pr_fmt` | 所有 `pr_*` 前加 `[drm:func:line] ` | 作为前缀证据；要求级别不高于 warning 的 `[drm:` 才接受 |
| `sde_kms.h` `SDE_ERROR` | `pr_err("[sde error]" fmt, ...)`，级别 KERN_ERR=3；实际文本为 `[drm:func:line] [sde error]...` | 显式匹配 `[sde error]` |
| `SDE_ERROR_PLANE` | `[sde error]plane%d ...` | 匹配并优先（阶段 4 再优先） |
| `SDE_ERROR_ENC` / `SDE_ERROR_PHYS` | `[sde error]enc%d ...` / `[sde error]enc%d intf%d pp%d ...` | 匹配 `[sde error]` |
| `drm_print.c` `drm_err`（`DRM_ERROR`） | `printk(KERN_ERR "[" DRM_NAME ":%ps] *ERROR* " ...)`，级别 3 | 显式匹配 `*ERROR*`，并由 `[drm:` 级别筛选覆盖 |
| sde 文件中的直接 `pr_err` | `[drm:func:line] ...`，级别 3 | 以 `[drm:` 且级别 ≤4 接受 |
| `DRM_DEBUG_ATOMIC` / `DRM_DEBUG_KMS` | `drm_dbg`，仅当 `drm_debug & category`；`drm_drv.c` 默认 `drm_debug = 0` | 默认不产生日志，筛选无法替代 |
| `SDE_DEBUG` | `drm_debug` 未置位时走 `pr_debug`；动态调试默认关闭 | 默认不产生日志 |
| sde 目录中的 `dev_err` | 该目录无 `dev_err` 调用；`msm_fb` 的 `dev_err` 位于 AddFB2／初始化，不在原子检查路径 | 不纳入有界筛选 |

筛选实现改为先解析 `/dev/kmsg` 扩展头 `priority,seq,usec,flags;` 的首字段优先级（`priority & 7`），再只接受 `[sde error]`、`*ERROR*`，或级别 ≤4 的 `[drm:`／`[drm]` 行；由此排除 `pr_info` 级别的 `[drm:...]` 噪声。读取仍为单条记录缓冲 8192 字节、仅取第一条 `;` 后的正文并清理控制字符、截短至 112 字节。结论：上轮 filter 能匹配固定源码中的 SDE／DRM 错误格式，但 debug-only 拒绝点默认没有 printk；若本轮仍无匹配，必须结合 `klog_stages[4]` 与各阶段匹配数判断是预算、权限还是默认静默路径，不能把空日志当作驱动未拒绝的证明。

## IN_FORMATS：区分不存在与读取失败

`linear_in_formats` 保留 1（宣告 XRGB8888／linear）与 0（blob 合法但未宣告该组合），负值细分为：

| 值 | 含义 | `in_formats_errno` |
| --- | --- | --- |
| -1 | plane 属性列表中不存在 IN_FORMATS（属性确实缺失） | 0 |
| -2 | 枚举 plane 属性失败（`drmModeObjectGetProperties` 返回空） | 失败 errno |
| -3 | IN_FORMATS 存在但 blob id 为 0 或超出 u32 | 0 |
| -4 | 第一次 `GETPROPBLOB` 查询长度失败 | 失败 errno |
| -5 | blob 长度非法（0 或大于 8192） | 0 |
| -6 | 第二次 `GETPROPBLOB` 读取数据失败 | 失败 errno |
| -7 | 两次 `GETPROPBLOB` 之间长度变化 | 0 |
| -8 | blob 结构异常（版本／偏移／数量／长度不符） | 0 |

源码顺序核对显示：`sde_kms.c` 在 `_sde_kms_hw_init_blocks` 内第 3797 行调用 `_sde_kms_drm_obj_init` 创建 plane，随后第 3855 行返回，到第 3873 行才设置 `allow_fb_modifiers = true`；`drm_plane.c` 只在 plane 初始化且 `allow_fb_modifiers` 为真时调用 `create_in_format_blob` 挂接 `IN_FORMATS` 属性，且 `sde_plane_init` 传入 NULL modifier 列表、plane funcs 无 `format_mod_supported`。因此该内核在现有初始化顺序下，plane 上缺少 IN_FORMATS 属性是可解释的；上轮 `-1` 同时覆盖了“不存在、blob id 0、查询或 ioctl 失败”，本轮将以 `-1` 与 `-2/-4/-6`、`in_formats_errno` 明确区分。该属性是元数据证据，不能替代 TEST_ONLY。

## 继续定位 EINVAL

在没有新运行时日志的前提下，只能继续收窄源码范围，不能确认唯一根因：

- DRM core plane check：现有请求同时设置 CRTC 与 FB、CRTC 在 `possible_crtcs` 内、XRGB8888 在 plane 格式表内、modifier 为 0 且 `modifier_count` 为 0 时 `drm_plane_check_pixel_format` 放行、Q16 与源／目标尺寸在 1080×2400 边界内、旧 CRTC 为空不触发直接切换 CRTC。相关 EINVAL 分支的日志是默认关闭的 `DRM_DEBUG_ATOMIC`，因此不能凭其静默排除，但当前条件未直接命中这些分支。
- `_sde_plane_validate_fb`：无 `import_attach` 时 `msm_fb_obj_get_attrs` 返回 EINVAL，但该函数只在返回 0 时比较安全属性冲突，所以这个返回值被跳过，不能当作拒绝原因；其相关提示也是 debug 日志。
- rotation：`rotation=1`（ROTATE_0）不触发 90／180 度翻转拒绝；几何、非 YUV、无显式缩放／decimation／排除区域时未见到直接冲突断言，scaler v2 检查因新状态 `scaler_check_state` 默认为 0（NONE）而不会进入。
- 仍可产生 EINVAL 的可见候选包括 `_sde_plane_validate_shared_crtc`（若 continuous-splash 占用另一 CRTC 且 pipe 属于 splash，将经 `SDE_ERROR_PLANE` 输出 `[sde error]plane58 pipe...`），以及 encoder/resource 等经 `SDE_ERROR_ENC` 输出的检查。此前阶段 3 已失败且 32 条记录预算在早期阶段耗尽，可能使阶段 4 的匹配消息未被读取；本轮预留阶段 4 预算后可直接验证这一假设。
- CRTC 联合检查：安全会话由 `fb_translation_mode=non_sec` 推导为非安全；SMMU translation 拒绝需要旧 CRTC `plane_mask` 非零，而当前基线 CRTC 未启用；单 plane 不触发 source split 顺序拒绝；ROI 检查依赖 connector ROI 能力／属性；performance 检查失败码为 E2BIG 而非 EINVAL。若下轮阶段 4 仍无任何可见错误且返回 EINVAL，就需要考虑默认静默的 debug 路径，而不是继续放宽日志采集。

## 重建候选与静态校验

新镜像：`artifacts/kms-candidate/test-only/apollo-kms-test-only-UNTESTED.img`。

SHA-256：`cf14a72c11fe730f241fa0ffcf5e10057f5157d0a5af1574b90cacb8ace562da`；大小 61612032 字节，ramdisk 6788503 字节。两次独立构建散列一致；上一轮候选镜像、源码与报告保存在 `artifacts/kms-candidate/before-log-budget`（镜像 SHA-256 `252365d686ccc2677f9d56453d9b2553fcfd5c60938ef6e5a9b0f300439e1863`），更早一轮保留在 `before-plane-diagnostics`。

校验覆盖：固定内核归档散列与 14 个核对文件；内嵌 kernel／dtb 与上一候选逐字节相同；init 二进制 SHA-256 保持 `457e11e82d596e512a759864f6b97a5fdf4ea58c4cc894dcab5f34b25be15133`（NCM、HTTP 返回、监督器与 180 秒退出机制未改）；严格 initramfs 白名单与恢复包大小限制；AOSP 独立解包；ELF 闭包／NX／RPATH；QEMU 用户态自测覆盖逐阶段计数、预留门控、实际前缀筛选、级别过滤、文本清理与截短；内存 mock 测试验证七次请求均带 TEST_ONLY、请求快照独立、完整请求失败后仍恢复基线；`--display` 在设备访问前返回 64，真实显示提交分支编译移除；68 项 Python 回归通过。代表性完整诊断 stdout 为 880 字节，低于 1024 字节上限，截断仍必须按失败处理。

详见 [离线综合校验](kms-log-budget-offline-validation.json)、[构建记录](kms-candidate-validation.json) 与 [源码索引](kms-plane-source-audit.json)。本轮未启动候选、未切换屏幕模式、未启动桌面、未执行真实提交、未刷写或修改分区；完整前向 EINVAL 与真实显示验证仍待后续明确授权。