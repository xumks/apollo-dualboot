# 七阶段 TEST_ONLY 实测：绑定 plane 后仍返回 EINVAL

已仅从内存临时启动诊断候选，SHA-256 为 `252365d686ccc2677f9d56453d9b2553fcfd5c60938ef6e5a9b0f300439e1863`。NCM、DRM/DSI 与 KGSL 查询正常，三个 worker 均无超时或 stdout 截断。KMS worker 退出码为 1，整体检查没有通过。

| 索引 | TEST_ONLY 对照 | errno |
| --- | --- | --- |
| 0 | 原属性基线 | 0 |
| 1 | connector／模式配置 | 0 |
| 2 | 未绑定 plane 的几何属性 | 0 |
| 3 | 完整绑定、继承 translation | 22 |
| 4 | 完整前向、显式 non_sec | 22 |
| 5 | 相同 framebuffer，源／目标缩为 64×64 | 22 |
| 6 | 恢复基线 | 0 |

模式、plane 选择及属性快照与上一轮一致：connector=29、CRTC=184、plane=58、pitch=4352，rotation 原值为 0、前向为 1，恢复继续省略非法零值 setter。display_changed=false，restored=false；没有真实显示提交，也没有真实显示后的恢复。

## 本轮缩小的范围

设置未绑定 plane 的几何属性、合法 rotation 和 non_sec 不会复现错误；加入 FB_ID／CRTC_ID 后三个请求均失败。省略显式 translation setter，或将矩形缩小到 64×64，都没有使完整请求通过。重点仍是 plane／framebuffer 启用时的校验与由此触发的 CRTC／资源联合路径，不能仅凭这些 errno 区分 core、SSPP、splash 路由、scaler、secure session 或其他联合校验。

`linear_in_formats=-1`，表示属性不存在、blob 为 0 或读取不可用；当前编码没有区分这三者，不能把它解释成“不支持 linear”。固定源码中 SDE plane 初始化传入 NULL modifier 列表，且 funcs 没有 format_mod_supported；DRM core 根据 allow_fb_modifiers 决定是否创建 IN_FORMATS。此初始化路径与缺少该属性相容，但本轮未单独采集属性存在性或读取 errno，不能进一步确定。源码来源仍见 [固定审查索引](kms-plane-source-audit.json)。

## 内核诊断的有效范围

`klog=[0,0,0,32,1974,1,-1,0,""]`：打开、定位和读取均无错误；读取 32 条、1974 字节后耗尽记录预算，没有捕获符合筛选条件的摘要。message_phase=-1，不能确定预算在哪个阶段耗尽，也没有完整前向阶段的有效拒绝点日志。

因此本轮只验证了有界日志读取可用，**没有完成内核拒绝点定位**。空摘要不是“没有内核错误”的证据。下一步宜离线改进逐阶段计数、为完整前向预留采集预算，并审查实际 printk 前缀／级别与筛选条件；在仍有界、只读和不改变显示状态的前提下准备后续诊断。本轮没有临时扩大采集范围、开启全局 debug、修改镜像或追加启动实验。

## 自动退出与分区复核

仅 GET 观察 NCM，全程返回 POST 次数为 0。倒数最低观察到 2 秒，随后连接消失；观察开始后约 203.61 秒确认 LineageOS 24.0-20261107-NIGHTLY-apollon 完整启动，sys.boot_completed=1、bootanim=stopped，boot ID 与测试前及临时 Linux 均不同。这证明配置为 180 秒的自动退出机制成功返回，不是对重启瞬间的精确计时。

返回后只读复核 boot、recovery、dtbo、vbmeta、vbmeta_system、vbmeta_vendor、vbmeta_product、vbmeta_odm，八项全部与测试前和原始备份一致。最终 ADB 恢复并确认 uid=2000(shell)。这些散列不覆盖全部 userdata 或其他持久状态。

现有 dtbo 保持一致。没有真实切换屏幕模式、启动桌面、刷写或修改分区。前向检查仍失败，不能进入显示或持久安装流程。

[结构化实测记录](kms-plane-live-validation.json)。本地原始证据保存在 `artifacts/kms-candidate/live-plane-diagnostic-attempt-1.json`、`plane-diagnostic-tempboot.log` 和 `artifacts/live-validation/before-kms-plane-diagnostic-1.json`／`after-kms-plane-diagnostic-1.json`。离线构建记录保留原构建时状态，不覆盖成实测通过。
