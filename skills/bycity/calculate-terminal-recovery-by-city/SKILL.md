---
name: calculate-terminal-recovery-by-city
description: 核对省级终端回收批次中的地市、区县及业务类型设备数量，按需导出指定地市 JSON。
---

# 地市终端回收指标准备

地市 PPT 直接读取当月最新成功的省级 terminal_recovery 批次。若缺少 city_business 或源数据有变，按 [省级技能](../../calculate-terminal-recovery/SKILL.md) 对整月运行一次省级入口，使用 database 或 both 模式。无需逐市计算。

仅在需要单市 JSON 时执行以下只读命令。database 模式只校验，both 和 file 模式导出文件，均不写入新批次。

```bash
python3 metrics/terminal_recovery/bycity/terminal_recovery_metrics_by_city.py --month "$REPORT_MONTH" --city "$CITY" --mode file
```
