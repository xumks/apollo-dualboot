# 研究来源

核查日期：2026-12-28。网页及社区声明不等于在本机复现；当前尚未固定源代码提交。

- [LineageOS apollon 安装文档](https://lineageos.github.io/lineage_wiki/devices/apollon/install/variant1/)：设备专用 Recovery / Fastboot 参考；必须对应正确型号变体。
- [Apollo postmarketOS packages](https://github.com/royka1/Xiaomi-Apollo-pmOS-packages)：原生 Linux 设备支持候选；说明涉及 Adreno 650 固件与 DTBO 冲突。独立安装流程不能直接用于保留 Android 的双启动。
- [候选内核](https://gitlab.postmarketos.org/royka1/linux)：上游 packages README 引用 apollo-7.1 分支；尚未构建或审计。
- [phone-nodes Apollo 记录](https://github.com/crazynucfan/phone-nodes/blob/main/docs/apollo.md)：主线 Linux / kexec 的社区实验，涉及设备状态和重启问题；不是可直接采用的 Android 双启动实现。
- [postmarketOS 旧设备页](https://wiki.postmarketos.org/wiki/Xiaomi_Mi_10T_5G_(xiaomi-apollo))：抓取内容仍是 2023 年 not booting，且 GPU 信息与本机平台不符；与新社区仓库存在时间差，不能作为当前可启动性的决定性证据。
- [Omamobile 设备列表](https://omamobile.org/devices/)：本轮未发现 apollo 支持；后续用户空间集成需另行验证。

下一步先固定候选项目提交、检查许可和设备变体支持，并研究保留 Android dtbo 的临时启动方案。
