# 查询候选实测：NCM、DRM/DSI、KGSL 与自动返回

已完成查询阶段：修复后的候选通过 `fastboot boot` 临时运行，NCM `/status`、
`/graphics` 均正常，DRM/DSI 和 KGSL 查询通过；全程不发送返回请求，等待 PID1 的
180 秒计时器自行重启，随后原 LineageOS 完整启动。最终八个启动相关分区散列
全部匹配原备份，包含 dtbo，ADB 恢复 uid=2000(shell)。

没有刷写或修改分区，没有启动离屏候选，也没有提交 GPU 命令或执行 modeset。
机器可读证据见 [graphics-query-live-validation.json](graphics-query-live-validation.json)。

## 成功候选与查询结果

成功镜像为 `artifacts/graphics-candidate/query/apollo-graphics-query-UNTESTED.img`，
61571072 字节，SHA-256：
`4f4ef995968e9e2bcd5c7e8f971b9004cffd780a706889b8410de82e0c60abf8`。
文件名仍保留 UNTESTED，防止将有限查询通过误认为整个图形系统已验证。

| 项目 | 实测结果 |
| --- | --- |
| NCM | USB configured，固定接口读取 /status 与 /graphics 成功 |
| 根文件系统／存储 | RAM 根，状态持续报告 0 个块设备 |
| 父进程 | 原 storage-disabled 4.19.325-cip136-st20-perf-apollo-ram-review 内核，180 秒 deadline 保留 |
| DRM | 驱动版本 1.3.0，2 个 CRTC、2 个 connector |
| DSI | connected，1080×2400，60/90/120/144 Hz 四个模式 |
| KGSL | GPU ID 650，chip_id=100990978，GMEM=1179648 字节 |
| 查询子进程 | 两项均 exit_code=0，无超时、无输出截断 |
| 离屏阶段 | planned_stages=2，第三项始终未运行，无输出 |
| 退出方式 | 只读 GET 观察，POST /return 次数始终为 0，自动返回后 boot_completed=1、bootanim=stopped |

倒计时从 PID1 启动开始，不包含其后的 Android 启动时间。主机采样为离散轮询，
最后可见剩余秒数不必恰好是 0；停止 NCM 后继续观察，确认新的 Android boot ID 和完整启动。

## 本轮修复与三次验证

1. 初始候选的 NCM／父计时器正常，但两项查询都返回 127。审查发现 cpio 将
   /opt、/lib 的父目录排在子程序／固件之后。此前静态校验遗漏了解包顺序约束，
   现已修正父目录优先打包，并在通用解包检查器和测试中明确拒绝子项先于父目录。
2. 修正顺序后，子程序改为 SIGABRT（134）。主机对照复现：Bionic/Scudo 在
   512 MiB 地址空间限制下请求多 GiB 映射失败；GNU 静态版本通过同一限制下的
   自检。查询程序因此改用 GNU 静态运行库，保留原 512 MiB 限制；PID1 仍用原静态构建方式，
   180 秒计时逻辑不变；另外增加 exec errno 报告。
3. GNU 查询候选实测两项均通过，NCM 持续可读，自动返回原 LineageOS，前后散列一致。

三次均只加载查询候选，全部等待自动退出，前后共六次八分区散列采集全部一致。
前两次失败没有被计为查询通过，原始记录保留在本地忽略目录。
修复后的离屏镜像也进行了离线重打包，但本轮没有启动它。

主机回归现有 67 项通过，包含自动返回观察器绝不 POST、查询阶段拒绝离屏活动、
cpio 顺序、资源隔离、严格文件白名单、HTTP 与 ELF 依赖检查。候选重新打包散列一致。

## 已验证与尚未验证的边界

这确认的是当前候选能够在手机运行查询程序，枚举面板和 GPU 信息，并在无人发送
返回命令时通过计时器回到原系统。没有证明 Mesa 实际渲染、着色器执行、屏幕色条、
GPU 性能、跨 KGSL/SDE 缓冲区共享或完整桌面可用。

八个指定分区散列不代表 userdata 或全部固件／PMIC 状态逐字节不变。计时器与
子进程隔离也不保证从全局内核死锁恢复。Recovery、Fastboot、现有 boot/dtbo
未被覆盖，本轮停止在查询验证阶段。
