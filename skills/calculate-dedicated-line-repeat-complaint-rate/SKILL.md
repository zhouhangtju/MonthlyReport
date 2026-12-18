---
name: calculate-dedicated-line-repeat-complaint-rate
description: 从 EOMS 政企投诉工单计算专线或专网重复投诉率，支持月报、指定日期、数据库或本地文件、地市独立输出及故障地市核验。用户提到专线重复投诉率、专网重复投诉率或1小时重复派单规则时使用。
---

# 专线/专网重复投诉率

使用统一算数入口，不自动采集。指定地市时仍须提供全省工单。按业务类别含“专线专网”、客服流水号非空、工单状态正常结束筛选，剔除重置鉴权码主题。分母按客户去重。全省分子按客户标识和政企市场后完整业务路径组成的重复 Key 计数。重保退单规则和相邻派单间隔不超过1小时的后一单仅影响分子。具体规则见 `metrics/complaint/dedicated_line_repeat_complaint_rate.README.md`。

## 执行与核验

```powershell
python metrics/complaint/dedicated_line_repeat_complaint_rate.py --month 2026-11 --mode both
python metrics/complaint/dedicated_line_repeat_complaint_rate.py --start-date 2026-10-28 --end-date 2026-11-03 --city 杭州 --source file --source-dir "D:\test_data" --mode file
```

- 月报按当月及前两个月，11月对应9月1日至11月30日。起止日期须成对传入且与月份互斥，按派单时间含首尾日。仅在周期内判重。为兼容旧命令，完整连续三个自然月的起止日期也作为正式月报。
- 默认 `--source database` 检查 EOMS 成功批次完整覆盖。使用 `--source file` 时，从取数的输出根目录（默认 data/raw/eoms）下的 `eoms_complaint/投诉工单_原始数据_YYYYMMDD-YYYYMMDD.xlsx` 读取全省原始工单。支持覆盖指定范围的文件或连续分片，缺口报错。仅文件来源允许指定 `--source-dir`。
- 保留原有空地市补全。有效工单按售后投诉共用规则核验故障地点、A/Z端及实际故障地址。地址冲突时保留原归属并标记待复核。可重复指定 `--review-city 工单号 地市` 复核跨市工单，目标须为该工单的一端。
- 全省统一判定重复 Key，再按核验地市分别对分子和分母的客户标识去重。指定 `--city 杭州` 或 `--city 杭州市` 后只保存本市结果和明细。地市分母为零时比率为空。
- `--mode` 支持 file、database 和默认 both。默认 JSON 写入 `outputs/专线专网重复投诉率_开始日期_结束日期[后缀].json`，可用 `--output` 指定文件。JSON 含汇总与核验数量，逐单审计保存在数据库。
- `metric_run.metric_code` 基础编码为 `dedicated_line_repeat_complaint_rate`，自定义周期追加 `_custom`，指定地市再追加如 `_杭州`。结果统一写入 `result_dedicated_line_repeat_complaint`，按 metric_run_id 关联 `ads_metric_detail`。分母明细保留所属地市、核验后地市、地市核验依据和地市待复核标记。
