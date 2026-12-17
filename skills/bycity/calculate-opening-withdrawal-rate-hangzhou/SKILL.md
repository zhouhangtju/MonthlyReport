---
name: calculate-opening-withdrawal-rate-hangzhou
description: 从一体化售中开通工单计算杭州专线开通撤退单率、竣工量和区县结果，支持数据库或本地原始 Excel。适用于杭州单市月报。
---

# 杭州专线开通撤退单率

采集时使用自定义目录的，计算时加 `--source file --source-dir "D:\业务数据"`，目录与采集时的 `--output-dir` 一致。无需追加 integration_opening，缺文件时不回退默认目录。数据库模式省略 --source-dir。

在项目根目录运行共用脚本，固定传入 `--city 杭州`。将示例月份替换成报告月，统计上月26日至本月25日的工单结束时间。

```powershell
python metrics/opening/withdrawal.py --month 2026-11 --city 杭州
```

默认读取 integration_opening 并输出 JSON 和 MySQL。用户指定本地文件时加 `--source file`，完全离线时再加 `--mode file`。自动读取 data/raw/integration/integration_opening/ 下本周期的售中开通工单 Excel，不传文件路径。缺少文件时报告缺失周期，不切换数据源。

沿用共用脚本的二编开通、业务排除及测试单清洗规则。按已撤单和已驳回合计除以有效开通工单数计算撤退率。核对结果只含杭州市、下辖区县和市内业务类型。核对区县分子、分母分别与杭州汇总一致。默认输出目录为 outputs/bycity/杭州/，入库批次编码为 dedicated_line_opening_withdrawal_rate_杭州。
