# 离线临时启动候选

候选已经封装并完成静态校验，**未启动、未实机验证、禁止部署**。没有双启动菜单，不是可直接刷入替代 LineageOS 的发行版。

先在 Linux/WSL 主机运行原配对与早期路径检查：

```text
python3 boot/check_pairs.py
python3 boot/audit_early_writes.py
```

然后在工程根目录的电脑 Python 环境封装和检查：

```text
python boot/build_candidate.py
python boot/build_candidate.py --output-name candidate-b
python boot/check_candidate.py artifacts/boot-review/candidate-a/apollo-ram-review-UNTESTED.img --report artifacts/boot-review/candidate-a/independent-check.json
```

检查器预期返回 2：格式/组件合格，但部署门槛未满足。任何上述命令都不调用设备工具或执行目标镜像。AOSP 工具源码必须匹配 mkbootimg-lock.json，输入必须匹配已有备份与构建报告。

原有 dtbo 分区不动；使用原三个 DTB bundle，不内嵌 recovery_dtbo，不采用重新生成的 overlay。PID 1 的 NCM 启用文件仍缺失。

[完整审查与未决条件](../docs/temporary-boot-candidate.md)
