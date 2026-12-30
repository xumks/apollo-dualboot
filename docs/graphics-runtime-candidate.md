# Mesa/Turnip 运行库与图形候选：离线构建结果

最新实机结果：查询与最小离屏 GPU 测试均已完成，自动返回和前后分区散列复核通过。
见 [离屏实测](graphics-offscreen-live-validation.md)。本页保留构建阶段的静态证据，
其中“未启动”是当时状态，不代替单独实测记录。

后续查询实测发现并修复了 cpio 父目录顺序和 Bionic/Scudo 子进程地址空间问题。
本页表格已更新为修正后的候选；查询程序改为 GNU 静态运行库，512 MiB 限制保留。
原静态构建阶段的“未启动”状态描述见下，实机结果单独记录。

本阶段已完成 Mesa/Turnip 构建、NCM 图形结果接口、两个候选打包及静态／主机回归。
没有启动手机镜像，没有执行刷写或分区修改。现有 dtbo 和已通过实机验证的
NCM-only 镜像保持不变。静态通过后继续完成的是主机装载、隔离和重复打包验证，
没有把“继续下一阶段”解释为解除本轮明确的禁止启动限制。

当前结果见 [完整摘要](graphics-build-validation.json)、[运行库清单](graphics-runtime-build.json)、
[查询候选检查](graphics-query-candidate.json)、[离屏候选检查](graphics-offscreen-candidate.json)。

## 产物

| 候选 | 本地位置（artifacts/graphics-candidate 下） | 内容 | 大小 |
| --- | --- | --- | --- |
| 查询 | query/apollo-graphics-query-UNTESTED.img | DRM/DSI 枚举、KGSL 设备信息查询，不提交 GPU 命令 | 61571072 字节 |
| 离屏 | offscreen/apollo-graphics-offscreen-UNTESTED.img | 上述查询，加 8×8 清屏／复制／64 像素读回 | 61571072 字节 |

查询候选 SHA-256：`4f4ef995968e9e2bcd5c7e8f971b9004cffd780a706889b8410de82e0c60abf8`。

离屏候选 SHA-256：`35d4d8b305ed3856f2fa9d196cd098d3a67ad243e338bc420eb02722fa4d4011`。

两个候选均没有 modeset、窗口系统、着色器绘制管线或桌面，不是持久安装镜像。
未来应先单独临启查询候选；查询、返回和散列复核通过后，再安排离屏候选。

## 固定构建输入与运行库

Mesa 仍使用上一阶段固定提交 `e24dc5bd1e7fe6101bdc866fb16a15a8fcae1aae`，
源码报告版本为 **26.2.0-devel**；没有换成其他分支，也没有打源码补丁。
完整源码归档 SHA-256 为 `b69bee86b1fb6110392ec33155ef6535d1e7345e051edf4f8380e02e01b3e973`。
交叉构建仅启用 Turnip 的 KGSL 后端，无软件 Vulkan 驱动、Gallium、EGL、GBM 或窗口平台。
shader 磁盘缓存在构建配置及子进程环境中均禁用。

Turnip 从源码构建；Vulkan loader、glibc、libstdc++ 等依赖使用固定版本和散列的
Ubuntu arm64 二进制包，未将它们声称为本地源码构建。目标包只解压到隔离 sysroot，
没有安装到手机。Meson 1.7.2 的 wheel 和主机交叉工具版本／散列也已记录。

运行库包包含 12 个 AArch64 ELF，共 22690504 字节，覆盖解释器及所有 DT_NEEDED。
逐个检查了架构、文件边界、NX 栈、W+X 段及 RPATH；不包含构建主机路径的运行库搜索项。
glibc ELF 解释器随 RAM 包提供，不依赖 Android linker 或磁盘上的 Android 库。
7 个原机 GPU 固件按之前校验的散列放入 RAM 的 /lib/firmware，内容不变。

## NCM 与退出机制

保留原 USB NCM 描述符、固定 IPv6 链路本地地址和 8080 端口。

- `GET /status`：仍返回 RAM 根、块设备数量、内核、boot ID 与剩余退出时间，profile 变为 temporary-graphics-validation。
- `GET /graphics`：返回父进程在 RAM 中缓存的各阶段结果、退出码、超时和截断标志；不执行远程命令。
- `POST /return`：保留完整 HTTP 响应、TCP FIN 和有限等待，再清理测试子进程并请求普通重启。

GPU 和显示 ioctl 只在固定子进程执行。父 PID1 不阻塞等待子进程，使用非阻塞 pipe 和
waitpid(WNOHANG)，每个 worker 最多 8 秒，stdout 最多保留 1024 字节；超量会明确标记，
不能当作成功。剩余不足 45 秒不启动新任务。查询与 GPU 阶段相互独立，某个设备不可用时
由对应 worker 报错，而不阻断全部结果。

**180 秒从 PID1 启动计算，不因图形任务重置。** 父计时器保留原实现，退出前仅增加非阻塞
的子进程终止／回收操作。子进程限制 core、文件大小、文件描述符和地址空间；环境固定
到 RAM 缓存路径及单一 ICD，并禁用 Vulkan 隐式层。不存在任意 shell、命令上传或文件访问接口。

新主机读取器为 `graphics/monitor_results.py`。原 NCM-only 读取器不接受新 profile，
不应继续用它判定图形候选成功。新读取器默认只读；可选返回参数也只调用固定返回端点。

## 已完成的验证

- 67 项 Python 测试通过，包含未知文件／块设备／固件替换／提权位／阶段门槛替换拒绝，
  ELF 缺失依赖、错误架构、执行栈、RPATH，以及结果超时／截断／CPU 冒充拒绝。
- 主机原生 HTTP／监督器测试通过：完整与分段请求、/graphics、返回确认、子进程完成及超时、
  非阻塞回收、输出溢出、JSON 转义与边界，父 deadline 不重置及到期退出分支。
  此测试将真实 reboot、设备创建和目标 exec 编译禁用。
- 仅在主机执行 AArch64 用户态装载检查，确认 Vulkan loader 真实装入 Turnip，并从系统调用
  跟踪确认到达 `/dev/kgsl-3d0` 的预期 ENOENT。主机没有该 GPU，所以离屏程序按预期失败；
  此结果验证装载闭包，不是 GPU 通过。未启动任何内核或手机镜像。
- 两个静态 AArch64 PID1 在普通进程中均返回 64，确认未进入挂载／设备初始化分支。
- 独立 boot-v2 解析与 AOSP 解包结果一致；原内核、DTB、加载字段和 Android OS 元数据保留，
  不嵌入替代 DTBO。使用同一锁定运行库重建 PID1、initramfs 和镜像，两个候选的散列分别一致。

## 大小与验证边界

新 initramfs 压缩后约 6.44 MiB，文件展开总量约 23.86 MiB，超过原 Android boot 中
约 1.26 MiB 的压缩 ramdisk。没有放宽原 NCM-only 检查器来掩盖这一差异；图形候选使用
独立校验器，比较已实测原 Recovery 的 15353275 字节压缩体积及 35481600 字节展开归档。
两个候选均在该范围内，也在原 128 MiB 镜像大小范围内。

这些静态大小限制不能证明 ABL 对新 ramdisk 的实际重定位／运行时内存布局。
原面板参数在新镜像头中显式保留，固件加载路径限定为 RAM；仍需未来实机观测是否生效。
实际 GPU 固件激活、KGSL 内存分配／同步、手机上的 loader 行为以及修改后的 PID1 返回闭环
都未验证。8 秒 worker 限时和 180 秒父计时器不能保证从全局内核卡死恢复。

本轮到此完成离线阶段；后续实机启动仍须遵守“先查询，再离屏，前后散列复核”的顺序。
