# KMS TEST_ONLY 实测：前向配置受阻，恢复检查通过

本阶段已完成实测，但**前向原子配置未通过**，不能据此启动色条显示。
NCM、DRM/DSI 和 KGSL 查询正常；诊断版独立执行两个 TEST_ONLY 后，前向配置
返回 EINVAL（22），恢复配置返回 0。全过程未提交真实模式配置、未执行真实恢复，
未启动显示色条候选或桌面，没有刷写或修改分区。

两个 TEST_ONLY 运行均未发送 POST /return，均等待 PID1 的 180 秒计时器自动返回
原 LineageOS。前后共四次八分区散列采集全部匹配原始备份，包含 dtbo。
最终 sys.boot_completed=1、bootanim=stopped，ADB 已恢复 uid=2000(shell)。

机器可读结果：[kms-test-only-live-validation.json](kms-test-only-live-validation.json)。

## 独立检查结果

| 项目 | 实测 |
| --- | --- |
| NCM /status、/graphics | 正常；RAM 根，0 个块设备 |
| DRM/DSI、KGSL | 查询通过，仍识别 1080×2400 模式及 GPU ID 650 |
| 前向 atomic TEST_ONLY | 失败，errno=22（EINVAL） |
| 恢复配置 atomic TEST_ONLY | 成功，errno=0 |
| 实际显示提交／恢复 | 均未执行 |
| connector / CRTC / plane | 29 / 184 / 58 |
| dumb framebuffer pitch | 4352 字节 |
| worker | 退出码 1，无超时、无截断，准确报告配置失败 |
| 自动返回与八分区散列 | 两轮均通过 |

执行到 TEST_ONLY 表明本候选的未占用管线前提、模式选择、buffer／framebuffer
创建、映射、属性查找及请求组装已完成。该结果不证明所有属性组合或驱动的扫描输出
约束正确；EINVAL 本身也不能定位具体拒绝原因。

恢复检查验证的是原配置快照的原子合法性，**不是实际显示后的恢复测试**。
`restored=false` 符合本轮没有真实提交的行为。复合字段 `test_only_passed=false`
是因为前向失败，不应将单独的恢复检查成功误读为整体通过。

## 两轮与诊断补充

首轮使用已准备镜像，仅报告前向 TEST_ONLY=EINVAL，并在失败处退出，未执行恢复检查。
本轮随后只离线补充诊断：分别保存前向、恢复的错误码以及所选管线和 pitch，
即使前向失败也独立执行恢复 TEST_ONLY；真实提交仍要求两项均成功。

诊断镜像 `artifacts/kms-candidate/test-only/apollo-kms-test-only-UNTESTED.img`
SHA-256 为 `47e1d731aa1c41e152d3c22a43353ec505b4ee7e3d864d570047a7e5e75c03df`。
68 项主机回归通过，诊断候选重复打包散列一致。色条显示候选只进行了离线重建，
没有启动；不曾通过修改参数或跳过驱动检查来强行提交。

## 后续门槛

下一步是离线审查 SDE atomic 属性、mode、plane 和 framebuffer 兼容性，必要时
另行准备固定、只读的驱动诊断采集。当前证据不足以归因于某一个属性或硬件限制，
因此不调整时序、不抢占管线、不推进实际色条提交或桌面。

八个启动分区散列一致不覆盖所有 userdata、固件或 PMIC 状态；父计时器也无法保证
从全局内核死锁恢复。原始样本、快照和 Fastboot 日志保留在本地忽略目录。
