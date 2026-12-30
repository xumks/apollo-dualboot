# rotation 恢复请求修正与分阶段 TEST_ONLY 候选

本轮仅离线操作电脑，没有访问手机、启动手机镜像、切换屏幕模式、启动桌面、刷写或修改分区。前向 EINVAL 的根因仍未确认，新修正尚未实机验证。

## 恢复请求

上次快照的 plane rotation 原值为 0，但固定内核的 DRM 属性 setter 要求旋转掩码内恰有一位；零旋转的合法请求值是 DRM_MODE_ROTATE_0，即 1。getter 能读出 0，并不代表 setter 接受 0。源码来源、散列和拒绝条件见 [核心审查](kms-revised-core-audit.json)。

当前修正仅用于编译时禁止真实提交的诊断程序：已确认 connector 脱离、CRTC inactive 且 MODE_ID=0、plane 未绑定且 FB_ID=0 时，恢复基线请求省略原值为 0 的 rotation setter，让内核复制的原状态保持不变。前向请求仍明确使用 rotation=1。原值和请求值都保留在 props 快照，新增 restore_omitted_rotation 标明省略的属性 ID。

这不是把原值强行改为 1，也不是已经证明真实显示后的恢复可行。有效原值继续原样加入恢复请求；其他非法旋转组合、非诊断构建中遇到零原值均拒绝继续。C 用户态自测覆盖这些策略分支。

## 前向 EINVAL 排查

新候选依次执行四个带 TEST_ONLY | ALLOW_MODESET 的检查，不执行真实提交：

| 检查 | 请求范围 | 诊断用途 |
| --- | --- | --- |
| baseline_errno | 修正后的原属性基线 | 检查原状态请求是否仍被拒绝 |
| mode_only_errno | connector CRTC_ID、CRTC MODE_ID 和 ACTIVE | 与完整请求比较，观察模式／连接配置路径 |
| forward_test_errno | 完整模式、plane、framebuffer、non_sec 和合法 rotation | 检查完整前向请求 |
| restore_test_errno | 再次检查原属性基线 | 与前置基线比较 |

模式检查没有 plane，厂商驱动可能因此拒绝它，所以其 errno 仅作诊断，不能单独认定 mode 或 plane 的根因。整体通过仍要求前置基线、完整前向和末尾基线都成功。

继续保留枚举所得完整模式时序及 bit 29、驱动返回的 4352 pitch、属性原值／请求值和对象 ID。固定源码已允许 mode 的厂商 bit 29，不能据此将其清零。SDE 的 continuous-splash SSPP 路由、encoder／DSC 拓扑资源、plane 安全／缩放／ROI 检查仍是需要实机结果帮助区分的范围，详见 [SDE 离线审查](sde-einval-offline-review.md)。本轮未修改内核、面板时序或私有资源约束。

## 候选与离线证据

- 镜像：`artifacts/kms-candidate/test-only/apollo-kms-test-only-UNTESTED.img`，61607936 字节。
- SHA-256：`7e7bf215f2179ef50c425da5d773284befe4b6d764d89a4c32cc51cbec65ae01`。
- 旧实测镜像及源码保存在 `artifacts/kms-candidate/before-rotation-fix`，旧结果仍对应旧散列。
- [构建校验](kms-candidate-validation.json)：AOSP 独立解包一致、内核／DTB 和启动头不变、严格 initramfs 白名单及父目录顺序、ELF 依赖闭包、PID1 保护、pitch 和 rotation 策略用户态自测、NCM／监督器主机测试通过。
- [复现校验](kms-rotation-offline-validation.json)：两次构建散列一致，旧镜像保持一致，真实显示提交标记不在诊断二进制内，68 项 Python 回归通过。主机 QEMU 只执行用户态内存自测和拒绝路径，没有启动手机内核或访问图形设备。

新字段连同旧实测快照低于现有 1024 字节 stdout 上限；未来快照若截断仍按失败处理。原 NCM 接口、HTTP 返回确认、8 秒 worker 限时和 180 秒父进程退出机制保留，源内核继续禁用内部存储驱动，现有 dtbo 不作替换。

静态校验不证明前向 EINVAL 已消除、恢复检查已通过或实机一定能自动返回。当前候选未启动，不进入显示、桌面或刷写阶段。
