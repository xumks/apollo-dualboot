# G4 初始化诊断码候选

针对 `4b31b357…` 实测停在 `gpu-init` 且 `vk_error=0`、`vk_line=0`、`commits=2` 的问题，已增加独立诊断码并在 WSL 中重建新候选。原候选保留在 `artifacts/kms-g4/short-display-4b31b357.img`，原离线报告保留在 `docs/kms-g4-validation-4b31b357.json`。

## 新候选

- 路径：`artifacts/kms-g4/short-display/apollo-kms-short-display-UNTESTED.img`
- SHA-256：`7036ecc58318ed3542005e1bc5c62d1d39825c1c212c5316ebaba1c29574eb81`
- 大小：61698048 字节；ramdisk：6876056 字节；worker SHA-256：`2a17e1f0a7dec31dfe46a14cf8a287bb014e624f6e8d42f3eab9fe0e1fe782f6`
- PID1 `init` 与 `4b31b357…` 相同（`4534d95850fa63ed672ca5dade2b70576f05c4abdd33f353d75af195b230de08`），因此 NCM、180 秒自动退出及现有 dtbo 保留策略未变。

## 诊断字段与编码

`kms-colour-bars` 的 G4 JSON 新增 `gpu_init_error`、`g4_init_error`、`g4_init_errno`、`g4_connect_error` 四项。

### `gpu_init_error`

| 值 | 失败位置 |
| --- | --- |
| 0 | 成功 |
| 1 | `vkCreateInstance` |
| 2 | 首次物理设备枚举/数量非法 |
| 3 | 物理设备列表枚举 |
| 4 | 未找到 `Turnip Adreno (TM) 650` |
| 5 | 队列族数量非法 |
| 6 | 无计算队列族 |
| 7 | `vkCreateDevice` |
| 8 | `maxStorageBufferRange < BUFFER_BYTES` |
| 9 | `vkCreateBuffer` |
| 10 | 内存需求超过 16 MiB |
| 11 | 无匹配的 host-visible coherent 内存类型 |
| 12 | `vkAllocateMemory` |
| 13 | `vkBindBufferMemory` |
| 14 | `vkMapMemory` |
| 15 | `vkCreateDescriptorSetLayout` |
| 16 | `g4_init()` 失败（或无设备 host mock 的 surfaces 读取失败） |
| 17 | `vkCreatePipelineLayout` |
| 18 | `vkCreateShaderModule` |
| 19 | `vkCreateComputePipelines` |
| 20 | `vkCreateDescriptorPool` |
| 21 | `vkAllocateDescriptorSets` |
| 22 | `vkCreateCommandPool` |
| 23 | `vkAllocateCommandBuffers` |
| 24 | `vkCreateFence` |

任一 `CHECK` 失败时旧的 `vk_error`、`vk_line` 仍保留。

### `g4_init_error`

| 值 | 失败位置 |
| --- | --- |
| 0 | 成功 |
| 1 | `wl_display_create` |
| 2 | `wl_display_init_shm` |
| 3 | `wl_compositor` global |
| 4 | `wl_seat` global |
| 5 | `socketpair` |
| 6 | `wl_client_create` |
| 7 | `g4_connect` |
| 8 | 两次 surface commit 未完成 |
| 9 | `wl_keyboard` 资源缺失 |
| 10 | `wl_pointer` 资源缺失 |
| 11 | `open("/dev/null")` |
| 12 | 发送 keymap/enter 后 `g4_flush` |
| 13 | 模拟输入事件失败 |
| 14 | 非法模拟事件未被拒绝 |
| 15 | 模拟结束 flush 或计数不符 |
| 16 | `if_nametoindex("apncm0")` |
| 17 | `inet_pton(fe80::a11:0:0:2)` |
| 18 | UDP `socket` |
| 19 | `SO_BINDTODEVICE` |
| 20 | UDP `bind` 8081 |

### `g4_connect_error`

1 连接 fd，2 第一次 flush，3 全局对象缺失，4 第二次 flush，5 pool fstat/类型/大小，6 pool mmap，7 最终 flush。`g4_init_errno` 在 socketpair、打开 `/dev/null`、接口查找、地址转换、UDP socket、绑定设备和 `bind` 失败时记录 `errno`。

## 静态校验

- 两次独立 `python3 graphics/build_kms.py --g4` 生成相同镜像散列 `7036ecc5…`。
- 严格 initramfs 白名单、AOSP 独立解包、ELF 依赖闭包与 `vulkan-offscreen` 基线校验通过。
- Wayland 主机模拟（`RLIMIT_FSIZE=0`）通过；240 帧主机着色器、显示流程 mock、PID1 guard 及既有全部自测通过。
- 71 项 Python 回归测试通过。
- 本候选仍为 `target_executed=false`、`hardware_validated=false`、`flash_allowed=false`；未访问手机、未启动桌面、未切换屏幕模式、未刷写或修改分区。

已按授权完成一次 `fastboot boot` 实测，结果见 [G4 诊断候选实测](kms-g4-live-3.md)：`gpu_init_error=16`、`g4_init_error=20`、`g4_init_errno=99`（`EADDRNOTAVAIL`），定位到 NCM link-local 地址尚未就绪时 `bind()` 失败。该候选未通过，下一步需离线增加有界等待重试后再请求启动授权。