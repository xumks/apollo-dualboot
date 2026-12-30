# Apollo 两秒色条候选与恢复检查

仅离线构建，未访问手机。独立候选位于 `artifacts/kms-short-display/short-display/apollo-kms-short-display-UNTESTED.img`。SHA-256 为 `142affcff12ca24aaeaed0eb0b0c8a9a833ed955003512cca91ff5df4bac899e`，大小 61612032 字节。构建入口为 `python3 graphics/build_kms.py --short-display`。默认构建仍为 TEST_ONLY。

**此候选一旦启动，PID1 会自动运行具有真实提交能力的 worker。** 无需 NCM 命令触发。不得当作仅查询镜像使用。原多 plane TEST_ONLY 镜像保留在独立目录。

## 管线约束

[上轮实测](kms-plane-scan-live.md) 的 primary 80 通过七项检查。新候选重新枚举 DSI 1080×2400 60 Hz，使用 XRGB8888 和实测 pitch 4352。继续排除首个 primary、历史冲突项 58、虚拟项、光标、忙碌或不兼容的 plane。只允许 connector 29、CRTC 184、primary 80 的组合，编号变化即停止显示。拒绝查询异常、前向日志错误或受限、冲突、任一对照失败。其他 plane 只可参与 TEST_ONLY，禁止自动切换到 overlay。该策略保守依赖本机编号，无法从标准属性直接识别所有 SSPP 的占用。

## 一次提交与恢复

1. 预分配前向、完整恢复和最小停用三个独立请求。保存并核对原始属性。DRM rotation setter 不接受 0，若未启用时读到 0，则真实前向与恢复都不提交此属性。对这组实际请求重新执行恢复基线和前向 TEST_ONLY。旧版显式 rotation=1 的实测无法保证省略属性的版本通过。
2. 再次核对原值。worker 已运行 3 秒或以上时不开始真实提交。仅尝试一次阻塞前向提交，回读全部已保存属性，再从活动状态检查恢复请求。仅在回读和恢复预检通过且时间充足时等待 2 秒。等待被打断时立即尝试恢复。色条由 CPU 写入，未启动桌面。
3. 若提交报错但原值无法确认，仍尝试恢复。完整恢复成功后逐项回读。如果恢复预检、提交或回读失败，先 TEST_ONLY 检查最小停用，再尝试清除目标 connector 的 CRTC_ID、目标 CRTC 的 MODE_ID 和 ACTIVE、所选 plane 的 FB_ID 和 CRTC_ID。即使备用停用成功，整轮仍记失败。无法确认恢复时报告失败并退出，避免主动移除可能仍在使用的 framebuffer。
4. NCM 的 /graphics 返回 events 数组，依次为恢复基线预检、实际前向预检、前向提交、活动态恢复预检、恢复提交、备用停用预检、备用停用提交。-1 表示未执行。正常值为 [0,0,0,0,0,-1,-1]。观察器还要求 active_seen、display_changed、restored 和 passed 均为真。

## 验证范围

固定内核 sde_kms.c 的 _sde_kms_release_splash_resource 在匹配活动 CRTC 时能释放启动画面资源。原 DRM 属性回读一致只证明所检查的管线状态恢复，不能证明启动画面像素、面板供电或厂商私有资源完全恢复。2 秒为程序等待时间，提交阻塞、8 秒 worker 超时或内核卡死可能妨碍恢复。180 秒父进程重启路径保持原样。

两次构建散列一致。AOSP 独立解包、ELF 依赖、归档白名单和 NCM/监督器测试通过。与上轮实测镜像相比，内核、DTB、PID1 和运行库相同，仅替换 worker 和策略。保留手机现有 dtbo。AArch64 用户态模拟覆盖正常恢复、预检拒绝、提交失败且状态变化、活动回读失败、完整恢复失败及备用停用失败。70 项 Python 回归通过。未启动内核或真实提交，物理色条与恢复均待验证。

[构建校验报告](kms-short-display-validation.json)
