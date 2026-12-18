# 专线/专网重复投诉率

## 数据来源

数据库或本地文件中的 `eoms_complaint` 数据集，即EOMS政企投诉工单。统计时根据 `派单时间`截取指定周期。

## 有效工单范围

1. `业务类别`包含连续的“专线专网”；
2. 非自建工单按 `客服流水号非空` 且 `工单状态=正常结束` 判定；不使用 `是否自建/isSelfbuild` 代替这两个条件；
3. 剔除 `工单主题`包含“重置鉴权码”的工单；
4. 客户标识优先使用 `计费号码`，计费号码为空时使用 `手机号码` 补位，两者均为空时不进入分母；取数链路可从附加报结信息和其他工单文本中补全 e55 计费号码；
5. 业务类别取“政企市场”节点之后的完整业务类别路径，不只取某一级节点。

## 分子与分母

重复投诉Key为：

```text
客户标识 + "|" + 政企市场后完整业务类别路径
```

- 分母：有效工单范围内的唯一客户标识数，不按工单数或重复投诉 Key 数统计；
- 仅分子剔除：同时满足 `退单原因非空`、`最后处理班组包含“政企头部客户重保组”` 且 `退单原因不包含“售中催单”` 的工单；这些工单仍保留在分母中；
- 1小时重复派单：同一Key按派单时间排序，相邻时间差小于或等于1小时的后一单从分子候选剔除；
- 分子：处理后仍出现至少2次的重复投诉Key数；
- 专线/专网重复投诉率 = 重复投诉Key数 / 唯一客户标识数。

一个客户可能在多条完整业务路径上分别形成重复 Key，因此分子重复 Key 数可能大于重复客户数。

本指标口径以 `export/EOMS-投诉工单工具包-精简版/scripts/政企投诉工单统计_客服流水号口径.py` 为准；不带“客服流水号口径”后缀的脚本属于历史入口。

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
