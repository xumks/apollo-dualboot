# rotation 修正候选实测

已临时启动 SHA-256 为 `7e7bf215f2179ef50c425da5d773284befe4b6d764d89a4c32cc51cbec65ae01` 的诊断专用 TEST_ONLY 候选。NCM 正常，DRM/DSI 与 KGSL 查询通过，四阶段结果如下：

| 检查 | errno | 结果 |
| --- | --- | --- |
| 原属性基线 | 0 | 通过 |
| connector／模式配置 | 0 | 通过 |
| 完整前向请求 | 22 | EINVAL，仍未通过 |
| 恢复基线 | 0 | 通过 |

rotation 属性 68 的原值为 0、前向请求为 1，恢复基线省略其 setter。实测验证了这次诊断基线修正，不能据此声称真实显示后的恢复已验证。worker 退出码为 1，无超时或输出截断；display_changed=false，没有真实显示提交。

本轮仍使用 connector=29、CRTC=184、plane=58、pitch=4352，模式时序和属性请求与上一轮保持一致。模式单独检查成功，而加入 plane／framebuffer 等属性后的完整请求失败，使排查重点转向这些新增状态及其触发的联合校验；不能完全排除只有 plane 启用后才触发的 CRTC／encoder 资源约束。

固定源码中仍需区分的路径包括：DRM 通用 plane 状态检查、SDE 旋转及 SSPP 校验、scaler／排除区域、continuous-splash SSPP 路由、framebuffer translation 安全属性，以及启用 plane 后的 CRTC／拓扑约束。当前 NCM 结果没有内核拒绝点日志，不能仅凭 errno 唯一定位。后续可离线准备有界内核诊断和更细的 TEST_ONLY 对照，保留所有真实提交禁用保护。本轮未更改或再次启动其他候选。

## 自动退出与完整返回

仅经 NCM 发送 GET，全程返回 POST 次数为 0。倒数最低观察到 3 秒，随后 NCM 消失；在观察开始后约 205.58 秒确认 LineageOS 完整启动，sys.boot_completed=1、bootanim=stopped，Android boot ID 已变化。这是配置为 180 秒的自动退出机制成功返回的证据，不是精确测量重启发生在第 180.000 秒。

返回后只读复核 boot、recovery、dtbo、vbmeta、vbmeta_system、vbmeta_vendor、vbmeta_product 和 vbmeta_odm，八项全部与测试前及原备份一致。最后恢复并确认 ADB uid=2000(shell)。这些散列不覆盖全部 userdata 或设备持久状态。

没有替换 dtbo、真实切换屏幕模式、启动桌面、刷写或修改分区。完整前向检查仍失败，显示验证和持久安装门槛尚未满足。

[结构化实测摘要](kms-rotation-live-validation.json)。本地原始证据：`artifacts/kms-candidate/live-rotation-fix-attempt-1.json`、`rotation-fix-tempboot.log`；前后散列在 `artifacts/live-validation/before-kms-rotation-fix-1.json` 和 `after-kms-rotation-fix-1.json`。离线校验文件保留构建时状态，不覆盖成实测通过。
