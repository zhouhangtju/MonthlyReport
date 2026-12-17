-- MySQL 8. 修改月份后整体执行。只读，按 PPT 口径选取当月成功批次。
SET @month = '2026-11';
SET @rid = (SELECT m.metric_run_id FROM metric_run m
 JOIN terminal_reuse_result_audit a ON BINARY a.metric_run_id=BINARY m.metric_run_id
 WHERE a.report_month=@month AND m.metric_code='terminal_reuse' AND m.status='success'
 ORDER BY m.started_at DESC,m.metric_run_id DESC LIMIT 1);
SELECT @rid AS selected_run, metric_run_id, metric_version, started_at
FROM metric_run WHERE metric_code='terminal_reuse' AND status='success'
 AND LEFT(period_end,7)=@month ORDER BY started_at DESC,metric_run_id DESC;
WITH targets AS (
 SELECT 'overall_consumption' code, '全部业务' biz UNION ALL
 SELECT 'onu_consumption','全部业务' UNION ALL
 SELECT 'onu_business_consumption','MPLS VPN专线' UNION ALL
 SELECT 'onu_business_consumption','互联网专线' UNION ALL
 SELECT 'onu_business_consumption','视频监控'
), levels AS (
 SELECT 'province' lvl UNION ALL SELECT 'city' UNION ALL SELECT 'county'
)
SELECT @rid AS selected_run,t.code,t.biz,l.lvl,COUNT(r.result_id) AS stored_rows,
 COUNT(r.metric_value) AS valid_rates, COUNT(CASE WHEN r.denominator=0 THEN 1 END) AS zero_denominators,
 CASE WHEN l.lvl='province' THEN ROUND(MAX(r.metric_value)*100,2) END AS province_pct,
 CASE WHEN l.lvl='city' THEN GROUP_CONCAT(DISTINCT CASE WHEN r.metric_value IS NOT NULL THEN
 JSON_UNQUOTE(JSON_EXTRACT(r.dimension_value,'$.city')) END) END AS cities_with_rate
FROM targets t CROSS JOIN levels l LEFT JOIN result_terminal_reuse r
 ON BINARY r.metric_run_id=BINARY @rid AND BINARY r.metric_code=BINARY t.code AND BINARY r.dimension_type=BINARY l.lvl
 AND (t.code<>'onu_business_consumption' OR BINARY JSON_UNQUOTE(JSON_EXTRACT(r.dimension_value,'$.business'))=BINARY t.biz)
GROUP BY t.code,t.biz,l.lvl ORDER BY t.code,t.biz,FIELD(l.lvl,'province','city','county');
