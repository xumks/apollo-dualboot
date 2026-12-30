# 修订 TEST_ONLY 实测：快照采集完成，检查仍未通过

已仅临时启动修订 TEST_ONLY 候选，NCM、DRM/DSI、KGSL 正常，模式、管线和属性
原值／请求值已采集。前向与恢复 atomic TEST_ONLY 均返回 EINVAL（22），因此
没有进入后续显示流程或刷机；“流程测试无问题”的条件未满足。

未启动显示候选、真实模式提交或桌面，没有刷写或修改分区。全程只发送 GET，
180 秒父计时器自动返回完整 LineageOS，前后八个启动相关分区散列全部匹配原备份，
包含 dtbo；最终 ADB uid=2000(shell)。

证据：[实测摘要](kms-revised-live-validation.json)、[DRM 核心源码索引](kms-revised-core-audit.json)。
镜像 SHA-256 为 `89592f639c0c8e906ed4442467164a33f40c793e8fe873c33935930e5405a861`。

## 实测快照

- connector=29，CRTC=184，plane=58，pitch=4352。
- 模式 clock=160917 kHz，水平 active/start/end/total=1080/1120/1132/1175。
- 垂直 active/start/end/total=2400/5866/5868/5894，flags=0x20000000。
- framebuffer translation 属性 79：原值 0，请求值 0。
- rotation 属性 68：原值 0，请求值 1；恢复请求按原快照写回 0。
- 两项查询退出码为 0，KMS worker 退出码为 1，无超时或输出截断。
- `display_changed=false`、`restored=false`：没有真实提交，也没有实际显示后的恢复。

完整 `props` 数组保存在 JSON；属性对应顺序见上一阶段的离线审查说明。
这些是驱动枚举与程序快照值，不是已经验证有效的面板时序，不能据此擅自改 clock。

## 已定位的恢复错误

固定源码 `drivers/gpu/drm/drm_atomic.c` 的 rotation setter 要求
`is_power_of_2(val & DRM_MODE_ROTATE_MASK)`。0 不满足此条件，会直接返回 EINVAL。
getter 同时直接读取 state->rotation，因此读到的原值 0 并不保证可经 setter 写回。
本次恢复请求包含这样的 0，这是一个确定的非法值，足以解释新增的恢复拒绝。

此前恢复 TEST_ONLY 成功的候选没有显式写 rotation；本次加入零旋转属性后，
恢复快照也加入了原值 0。因此“前次恢复通过”和“本次恢复失败”并不矛盾。
后续应在保持未占用状态的前提下审查恢复策略，不能简单把非法原值写回，或把改写
成 1 宣称为精确恢复；新的策略仍需 TEST_ONLY 验证。

## 前向失败仍待定位

前向请求 rotation=1 满足上述核心检查，但整体依然 EINVAL，说明恢复问题并不能
解释前向失败。显式 non_sec 没有改变其数值，CRTC／plane 选择也与此前一致。
需要继续审查 SDE 的 mode、topology、continuous-splash 资源和 plane 组合。

固定 UAPI 明确允许 bit 29 的 DRM_MODE_FLAG_VID_MODE_PANEL，DRM mode 校验也使用
包含它的 DRM_MODE_FLAG_ALL。没有证据支持简单清除 0x20000000，不能把它当作非法位。
本轮未通过猜属性、清标志、绕过校验或真实提交来试错。

## 后续与持久安装门槛

当前只完成诊断采集和安全返回，不是显示验证通过。由于检查失败，用户的条件式
后续／刷机授权没有触发。现有镜像还是 180 秒退出的 RAM 诊断镜像，不是完整 Linux
安装、存储迁移或双启动菜单；即使后续某次 TEST_ONLY 通过，也不能等同于持久系统
安装与恢复方案已验收。

下一步保持离线：修正恢复请求策略，并依据快照定位前向 SDE 拒绝点。实际显示、桌面
与分区工作保持暂停。八个启动分区散列不覆盖全部 userdata 或固件／PMIC 状态。
