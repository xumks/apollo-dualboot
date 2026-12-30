# 逐阶段日志预算诊断候选实测

经明确授权，已用 `fastboot boot` 仅从内存临时启动最新诊断候选 `cf14a72c11fe730f241fa0ffcf5e10057f5157d0a5af1574b90cacb8ace562da`。没有刷写或修改分区；NCM、DRM/DSI 与 KGSL 查询正常，KMS worker 退出码为 1，七个 TEST_ONLY 结果仍为 `[0,0,0,22,22,22,0]`，`forward_test_errno=22`、`restore_test_errno=0`，`display_changed=false`、`restored=false`。没有真实显示提交、屏幕模式切换或桌面启动。

## IN_FORMATS 结论

历史观测为 `linear_in_formats=-1`、`in_formats_errno=0`。后续复核发现，旧代码跳过单个属性描述符读取失败，故只能确认没有找到 IN_FORMATS。该属性缺失与固定源码初始化顺序相符，仍需排除部分枚举失败。见 [读取修正](kms-stage-window.md)。

## 逐阶段内核日志结果

`klog=[0,0,0,32,1974,1,-1,0,""]`，打开、定位、读取 errno 均为 0；新增字段为：

| 字段 | 结果 |
| --- | --- |
| `klog_stages` | `[16,0,0,0,16,0,0]` |
| `klog_matches` | `[0,0,0,0,0,0,0]` |
| `klog_reserve_hit` | 1 |
| `klog_budget_phase` | 0 |

阶段 0（基线）触发 16 条预留上限，阶段 1–3 因该上限未再读取；阶段 4（完整前向）确实获得了 16 条专属记录并读取，但仍达到总 32 条记录上限，累计字节数 1974 与上一轮完全相同，七个阶段均无筛选匹配，摘要文本为空。说明预留机制按设计生效，阶段 4 预算没有被早期阶段夺走；但总记录上限仍被耗尽，不能排除匹配错误消息恰好位于未读出的后续记录中，也不能证明驱动没有拒绝。内核拒绝点仍未定位，`forward_einval_root_cause_confirmed=false`。

后续若继续排查，需要先离线改进“只观察本次提交后新消息”的方案（例如每次提交前仅移动独立 `/dev/kmsg` 读游标并重新限定采集窗口），避免基线阶段产生或积压的非匹配记录占满完整前向窗口；该方案需要单独审查并再次获授权后才能实测，本轮未修改镜像、未追加启动。

## 自动退出与分区复核

仅 GET 观察 NCM，全程返回 POST 次数为 0。观察到的倒数最低剩余 2 秒，随后 Linux NCM 连接消失；观察开始后约 210.30 秒确认 LineageOS `24.0-20261107-NIGHTLY-apollon` 完整启动，`sys.boot_completed=1`、`bootanim=stopped`，boot ID 与测试前及临时 RAM Linux 均不同，证明 180 秒自动退出机制成功返回。

返回后只读复核 boot、recovery、dtbo、vbmeta、vbmeta_system、vbmeta_vendor、vbmeta_product、vbmeta_odm 八项，全部与启动前及原始备份一致。最终 ADB 已恢复普通 `uid=2000(shell)`。现有 dtbo 保留，未真实切换屏幕模式、未启动桌面、未刷写、未修改分区。

[结构化实测记录](kms-log-budget-live-validation.json)。本地原始证据保存在 `artifacts/kms-candidate/live-kms-log-budget-attempt-1.json`、`kms-log-budget-tempboot-1.log`、`kms-log-budget-final-adb-uid.txt` 及 `artifacts/live-validation/before-kms-log-budget-1.json`／`after-kms-log-budget-1.json`。离线构建记录保留原构建时状态，不覆盖成实测通过。
