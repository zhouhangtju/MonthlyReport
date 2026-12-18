---
name: calculate-after-sales-complaint-metrics
description: 按自然月或自定义日期计算售后专线投诉量、处理时长、SLA超时及原因TOP5，支持数据库、本地文件、自定义目录和指定地市。仅月报计算存量及万投比。不用于重复投诉率或新装报障率。
---

# 售后投诉处理情况

统一入口为 `metrics/complaint/after_sales_complaint_metrics.py`，投诉分析、存量递推、标准区县计算及分业务存量保存均在此文件。取数与算数分开执行，算数不访问平台。

## 参数与前置数据

- 月报使用 `--month YYYY-MM`，统计自然月。需要 EOMS 投诉工单、编排专线工单和上月全省存量基数。按月读取上月成功批次或显式提供 `--line-stock-baseline`。仅有文件且不连接数据库时须提供基准表并用 `--mode file`。
- 自定义周期使用 `--start-date YYYY-MM-DD --end-date YYYY-MM-DD`，按派单时间含首尾两天，与 `--month` 互斥。即使恰好覆盖完整自然月，也只读取 EOMS 投诉工单，保留标准区县投诉量。万投比写 NULL，不读开拆、历史存量或历史万投比，不写存量表，不接受存量参数。
- `--source database` 为默认值。自定义周期先核对有效采集批次完整覆盖。缺失时提示缺口，由用户决定是否另行取数。
- `--source file` 默认读取 `data/raw/eoms/eoms_complaint/投诉工单_原始数据_YYYYMMDD-YYYYMMDD.xlsx`。月报还读取 `data/raw/orchestration/orch_opening/专线工单_YYYY-MM-DD_YYYY-MM-DD.xlsx`。支持整段、覆盖范围更大的文件和连续分片。
- `--source-dir` 仅用于 file，填写取数时的 `--output-dir` 根目录。脚本会追加 `eoms_complaint` 或 `orch_opening` 子目录。月报自定义根目录须包含这两个子目录。算数自己的 `--output-dir` 只指定结果目录。
- `--city 杭州` 或 `--city 杭州市` 按实际故障地址核验后筛选，仅输出本市及其标准区县。省级、地市独立运行共用同一入口。未指定地市时计算全省。
- 取数入口仍为 `collector/eoms/fetch_complaints.py` 和 `collector/orchestration/fetch_opening.py`，使用起止日期。算数不自动补取。

```powershell
python metrics/complaint/after_sales_complaint_metrics.py --start-date 2026-10-28 --end-date 2026-11-03 --source database --city 杭州 --mode file
python metrics/complaint/after_sales_complaint_metrics.py --start-date 2026-11-01 --end-date 2026-11-03 --source file --source-dir "D:\test_data" --city 杭州 --mode both
```

## 固定口径

- 先剔除客服流水号为空白的工单，再按“业务类别包含专线专网”关键字筛选，支持多级业务路径，不要求整列精确等于该词。结单时间为空的工单剔除。统计浙江11地市，不额外限定工单状态。
- 录入时间就是现有“派单时间”（接口createTime）。时长为“结单时间－派单时间”，按自然经过小时计算。
- 全省及地市按有效工单加权平均，不对地市平均数求简单平均。时间缺失或倒置保留异常，不作为0小时参与平均。
- 空保障等级按普通，AAA/AA/A/普通标准分别2/4/6/8小时。逐单严格大于标准才标为超时，不能用等级平均时长判断逐单SLA。
- 原因取“完成建议”，只统计非空记录。关键词及12个分类直接维护在脚本，具体类别优先，每单只计入一类，多类命中及未匹配留审计记录。未匹配不能强行塞入“其他”。
- 投诉量、时长、SLA按全省、地市及保障等级统计；原因分类按本次全省或指定地市范围统计。仅自然月计算相应范围的存量及总体万投比；不计算分业务万投比。

## 地市与原因复核

仅从投诉内容的故障地点段提取地址。单一明确地市可修正所属地市，跨市按实际故障地址归属，核对结单意见、附加报结信息、附加说明、处理备注与投诉内容。地址冲突时保留原归属待复核。缺少明确地址时，若当前责任班组地市和最后处理班组区县共同指向同一端，则暂按该端统计并标记待复核，否则保留原归属待复核。经业务确认后可重复传入 `--review-city 工单号 地市简称` 指定 A 端或 Z 端。不要根据汇总数字猜测归属。修正后的区县从对应故障地址匹配。
非集团客户统一展示为非集客业务。完成建议以传输->光缆结尾时纳入光缆故障。非空建议未匹配时再检查结单意见、附加报结信息中的光缆故障证据，保留命中字段与关键词。

## 执行

```bash
python metrics/complaint/after_sales_complaint_metrics.py --month 2026-12 --mode both
```

`file`只生成文件，`database`只保存结果，`both`两者兼有。原始数据不重复入库。

结果表为 `result_after_sales_complaint`，逐单依据在 `after_sales_complaint_audit`；批次状态在 `metric_run`。文件默认 `outputs/after_sales_complaint/售后投诉处理情况_YYYY-MM.json/.xlsx`。

批次编码以 `after_sales_complaint_metrics` 为基础，自定义周期追加 `_custom`，指定地市再追加地市后缀如 `_杭州`。正式月报和存量递推只读取原全省月报编码。自定义周期按 metric_run 的 period_start、period_end 查询，审计月份为结束日期所在月。输出文件以起止日期代替月份，指定地市时追加地市后缀。

自然月数据库或双存储模式下，另将逐业务存量保存到 `result_after_sales_line_stock_city` 和 `result_after_sales_line_stock_county` 两张数据库宽表，业务列对应人工存量表的地市/区县页，包含总计、地市其他专线及融合云PBX。地市视频监控合并行业视频MV，区县将行业视频MV单列、传输列名为电路出租。总计包含融合云PBX，其他专线是派生列，不重复计总计。辅助字段report_month、metric_run_id、row_type、display_order、quality_status用于追溯和查询；区县还保留地市键。按成功批次筛选并按display_order查询。只保存标准区县及其合计，未匹配、中心、省级记录仍在审计中，不能将区县总计强制改成全省总计。

宽表实现已合并到主脚本，建表脚本 `sql/create_after_sales_line_stock_results.sql` 随入库自动执行。旧合计表继续保留；历史批次不会自动补宽表，需重跑本月算数。区县视频/MV明细从原始上月基数及已匹配开拆恢复，不能按比例拆分合计；若旧上月结果没有可追溯明细，需要补原始基数或先重算上月。成功批次将独立业务基数一并保存供后续月份使用。本次只调整数据库保存，不改变Excel导出格式，也不新增分业务万投比。

生成单页PPT：

```bash
python reporting/build_internet_line_ppt.py --month 2026-09 --section 售后投诉处理情况 --output outputs/monthly_report/售后投诉处理情况_2026-09.pptx
```

整份月报或“业务支撑情况”章节会包含此页，读取该月最新成功批次。结果缺失时显示待计算，不借用其他月份。

## 万投比与存量递推

由统一主脚本执行，万投比是必算项，不提供关闭参数。缺少本月原始数据、完整编排采集周期或上月存量基数时直接报错，不发布仅含部分指标的成功结果。

- 投诉总量和万投比分子均要求客服流水号非空、业务类别含专线专网、浙江11地市、结单时间非空。结单时间为空的工单只保留剔除明细。结单时间非空但时长无效、原因空白的工单仍计入投诉总量。
- 本月开拆读取 `orch_opening`，按**订单结束时间**筛选自然月，订单状态为已完成、业务分类为集客专线（省内）、订单类型为开通或拆除。按唯一订单号计单数。
- 存量业务范围剔除E企组网、专线卫视/专线卫士、行业视频专线版、智能组网网络；上月基数、本月开通、本月拆除统一排除上述业务，最终逐产品明细及地市/全省总量也不含上述业务。行业视频MV专线保留。视频监控与行业视频MV专线合并以对应人工地市表。投诉分子继续使用原有专线专网投诉口径。
- 对非标准地市，使用项目已有 `metrics/terminal_recovery/区县信息汇总.xlsx` 从原地市或区县唯一反查所属地市。纠正保留原值和订单号；不能唯一确定则阻止本次结果发布，不能随意丢弃或猜测归属。原始表不被修改。
- 本月存量=上月存量+本月开通-本月拆除；万投比=同月投诉数/本月存量×10000，单位起/万条。全省用数量合计后相除，不平均地市万投比。分母为0时结果为空。
- 检查编排取数批次完整覆盖本月，不允许部分月份当全月。上月存量必须完整覆盖11地市。首次通过人工地市表初始化，文件名需标明上月年月；此后默认读取上月成功批次中相同规则版本的存量结果。

首次计算示例（替换文件实际路径；基数必须包含地市、区县及逐业务数据）：

```bash
python metrics/complaint/after_sales_complaint_metrics.py --month 2026-11 --line-stock-baseline "data/offline_data/2026年10月存量专线数.xlsx" --mode both
```

后续月份：

```bash
python metrics/complaint/after_sales_complaint_metrics.py --month 2026-12 --mode both
```

`--line-stock-compare` 仅检查，不反向覆盖计算值或修改人工表。按产品、地市列出计算减人工的差额。首次仍需基数文件，以后无需重复指定；需更正上月数据时先重算上月，再逐月重算后续月份。

当前存量规则版本为 `line_stock_rollforward_v2`（排除智能组网网络）。上月数据库基数只选相同版本，避免沿用包含该业务的旧版总量；原始订单保留，统计排除原因及基数剔除数量写入审计。

总体指标继续写入 `result_after_sales_complaint`：`complaints_per_10000` 的 `metric_value` 直接存万投比数值，不再乘10000；`numerator` 是投诉数，`denominator` 是月末存量。另保存 `line_stock_previous_stock/openings/removals/closing_stock` 四类数量指标。计算批次同时记录EOMS、编排来源批次，基数文件及地市映射表哈希、筛选逐单依据、地市纠正与人工差异在 `after_sales_complaint_audit.result_json.complaint_ratio`。JSON/Excel导出增加万投比和开拆审计表。

1.6.2 起同时保存四档 sla_standard_hours。第36页仅从 metric_run 与 result_after_sales_complaint 读取五张图表所需结果，含上月地市对比和近13个月全省万投比。

## 标准区县结果

标准区县计算已合并到统一主脚本，自然月随总体万投比一同执行，自定义周期仅统计标准区县投诉量并将万投比留空。

- 默认读取项目 `metrics/terminal_recovery/区县信息汇总.xlsx`，以“地市+标准区县”为键。按映射表合并南湖/秀洲至嘉禾；历史县/市名称、钱塘新区等仅在能唯一匹配时规范化，不覆盖原始数据。
- 上月基数及本月人工比对表需要区县数据。支持常规“地市/区县”两页格式，也支持编排明细工作簿中“存量专线数（地市）”及“月份区县存量”页的最终存量区块。禁止把开拆明细笔数当成月末存量。
- 基数每个标准区县必须有明确数量，不能将缺失区县按0补齐。别名映射到同一标准区县时合并逐产品数量。非标准的中心、省级、无法归属记录单独保留审计，不编造区县。
- 本月开拆先采用与地市相同的自然月、状态、业务分类及业务剔除条件，再按区县名称直接映射；直接映射失败时，尝试原地市中携带的区县名、业务接入标准地址、工单主题关键词。所有匹配均限制在该工单地市内，多个区县同时命中时保留歧义，不强行选择。
- 区县投诉数使用原售后投诉范围内工单，优先映射“所属区县”，其次工单主题。不得把下一环节处理组织当作客户所属区县；未匹配投诉不分摊。
- 区县存量=上月该区县存量+本月该区县开通-拆除；区县万投比=可归属该区县的投诉数/该区县存量×10000。分母非正时返回空值。各区县结果带映射完整性及待核对标记，有未匹配投诉时不能宣称完整口径。
- 人工表仅含存量时，只能比对分母，不能声称区县投诉数及万投比也已经人工核验。逐区县合计与逐产品差异分别输出；地市与区县差额独立保存，不能强制抹平。
- 区县规则版本 `standard_county_v1`，区县月末基数随成功批次保存，后续月份从上月结果读取。若上月旧批次没有区县基数，需提供含区县的上月人工表或先重算上月。

区县结果继续写入 `result_after_sales_complaint`，`dimension_type='county'`，`dimension_value` 中包含 `month/city/county`；区县可通过 `JSON_UNQUOTE(JSON_EXTRACT(dimension_value,'$.county'))` 查询，不依赖既有表新增物理列。每个区县新增上月存量、开通、拆除、本月存量、投诉数、万投比六项结果。审计JSON中的 `complaint_ratio.county_*` 保留逐单映射、未匹配、人工差异及地市对账，Excel导出同样提供区县结果与审计表。
