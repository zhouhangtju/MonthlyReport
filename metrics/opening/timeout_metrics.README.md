# 售中工单超时

在项目根目录执行 `python metrics/opening/timeout_metrics.py --month 2026-11`。首次运行调用项目数据库初始化，需具备相应建表权限。既有 orch_opening 无需改列。etl_run 成功且无失败行的批次需覆盖当月，已清理批次不计。覆盖检查只能证明批次日期连续，无法证明上游数据完整。

按订单结束时间取自然月，起日包含，下月一日排除。以原表主键订单号为粒度。保留集客专线（省内）的开通、变更，匹配时统一全半角和首尾空白。排除主题包含测试、端到端、割接测试以及业务类型为 E企组网、专线卫士、行业视频专线版的订单。保留原始状态及超时标志。已完成、已关闭映射竣工，已撤单、已驳回映射撤退单，其余保留。撤退单超时标志修正为否，仍参与分母。

中间表 intermediate_orchestration_timeout 和结果表 result_orchestration_timeout 按批次写入，同一事务失败回滚。重算产生新批次。月报 SQL 导出自动包含最终表和批次，不导出中间表。按 order_type 区分整体、开通、变更。地市去除末尾“市”，未识别地市只计入全省并输出数量。

| metric_code | 解释 |
|---|---|
| order_count | 保留工单总数 |
| timeout_count | 修正后超时为是的单数 |
| timeout_rate | 超时量 / 总量，存小数，分母为零时 NULL |
| completed_timeout_count | 暂以竣工且超时计已报结超时 |
| in_transit_timeout_count | 完结工单不能还原月末在途，暂为 NULL |
| rerecord_timeout_count | 默认 NULL。确认仅按是否撤单重录为是统计后可加 `--rerecord-by-flag`，版本 1.0-flag。标志缺失则该组留空。此数不能直接判定全程历时超时 |

修正后超时标志缺失或不属于是、否时，该组超时量、比例及已报结超时量均留空。216 条是维度记录数，包含空值。不要把 NULL 填零。无有效工单时停止入库。

按命令返回的批次核对本次结果。

```sql
SELECT dimension_type, order_type, COUNT(*) AS n, COUNT(metric_value) AS populated
FROM result_orchestration_timeout
WHERE metric_run_id = '替换为本次批次'
GROUP BY dimension_type, order_type;
```

每种订单分类应有省级 6 条，地市 66 条。省级总量应等于各地市合计加未归属地市数量。
