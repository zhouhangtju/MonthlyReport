---
name: calculate-orchestration-timeout-metrics
description: 从已入库的编排专线工单计算自然月售中超时概况、开通和变更超时量及占比，一次生成全省及浙江11个地市结果。适用于售中超时月报、重算和核对。
---

# 编排售中工单超时

在项目根目录执行 `python metrics/opening/timeout_metrics.py --month YYYY-MM`，替换为用户指定的自然月。只读取 MySQL 的 orch_opening，缺少成功入库区间时报告缺口，不自动联网补采。无需资管 CSV 或逐市运行。

按订单结束时间选月，保留集客专线（省内）的开通、变更。排除主题含测试、端到端、割接测试的订单，排除 E企组网、专线卫士、行业视频专线版。已关闭和已完成归竣工，已撤单和已驳回归撤退单。撤退单保留在总量中，修正超时标志为否。

核对命令输出中的批次、清洗计数、未知标志及未归属地市。按本次 metric_run_id 核对 intermediate_orchestration_timeout 与 result_orchestration_timeout，确认省级18条、地市198条。开通和变更单量之和应等于整体，比例用各组分子除以各组分母。重算读取最新成功批次，不累加历史批次。

按 metrics/opening/timeout_metrics.README.md 解释空值。没有月末在途快照时不得报告在途为零。仅在用户确认按撤单重录标志计数时添加 `--rerecord-by-flag`，需标明该数不能证明全程历时超时。无需生成超时历时分布。
