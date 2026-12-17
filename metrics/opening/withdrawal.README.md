# 一体化专线开通撤退单率

## 1. 指标用途

本模块默认从 MySQL 的 `integration_opening` 读取原始工单，也支持直接读取本地采集文件。

计算脚本：`metrics/opening/withdrawal.py`

## 2. 运行

```bash
python3 metrics/opening/withdrawal.py \
  --month 2026-08 \
  --mode both
```

默认输出：`outputs/专线开通撤退单率_开始日期_结束日期.json`。

### 指定地市和输入来源

在项目根目录执行。以下两条命令分别使用数据库和本地文件，第二条仅输出文件，全程无需连接 MySQL。

```powershell
python metrics/opening/withdrawal.py --month 2026-11 --city 杭州
python metrics/opening/withdrawal.py --month 2026-11 --source file --city 杭州 --mode file
```

- `--source database` 为默认值。`--source file` 读取采集目录 `data/raw/integration/integration_opening/售中开通工单_2026-10-26_至_2026-11-25.xlsx`，也支持 .xls。日期随统计周期变化。缺文件、同一期有两种格式或同工单号内容冲突时停止。重复相同行按入库口径合并。
- `--city` 支持浙江11地市简称或带市后缀。省级命令省略此参数。地市结果仅保留本市、区县和市内业务类型，默认写入 `outputs/bycity/杭州/`。入库时 metric_run.metric_code 追加 `_杭州` 等地市简称，仍写 result_opening_withdrawal，按批次 ID 查询。
- `--mode` 控制结果输出，默认 both。原始文件直接计算时 source_runs 记录文件绝对路径。

### 自定义采集目录

采集和计算使用同一个根目录，脚本会自动追加 `integration_opening`。从项目根目录运行示例命令。

```powershell
python collector/integration/fetch_withdrawal_orders.py --month 2026-11 --mode file --output-dir "D:\业务数据"
python metrics/opening/withdrawal.py --month 2026-11 --source file --source-dir "D:\业务数据" --city 杭州 --mode file
```

两条命令都使用 `D:\业务数据\integration_opening`。省略目录时共用 `config/raw_paths.py` 中的 `INTEGRATION_RAW_DIR`，初始值为 `data/raw/integration`。显式指定目录后只查该目录，找不到文件时停止并提示补取命令。数据库来源不接受 `--source-dir`。结果文件位置仍由 `--output` 控制。

## 3. 默认暂行口径

- 默认周期：月报月的上月26日至本月25日；例如2026年8月月报使用`2026-07-26`至`2026-08-25`；
- 时间字段：`工单结束时间`，起止日期均包含全天；
- 基础条件：`工单数据来源=二编`、`工单类型=开通`；
- 业务范围：默认使用固定排除后的全部业务类型；可用`--business-type`进一步限定；
- 业务类型精确排除：`行业视频行业版平台基础`、`行业视频-行业版`、`5G双域专网`；
- 业务类型关键字排除：包含`跨省`或`跨国`；
- 业务套餐类型关键字排除：包含`跨省`；
- 测试单：工单主题包含“测试”或 `test`时剔除；
- 数据表以`工单号`为主键，指标阶段不再二次去重；
- 分母：周期内筛选并剔除测试单后的正式开通工单总数；
- 分子：其中状态为“已撤单”或“已驳回”的工单数；
- “失败”默认不计入分子；
- 当月竣工量：`工单结束时间`在上月26日至本月25日，且`工单状态=已完成`；
- 当月受理竣工量：上述竣工单中，`派单时间`在本月1日至本月末且不晚于结束时间；
- 当月之前受理竣工量：上述竣工单中，`派单时间`早于当月1日；
- 派单时间缺失或晚于结束时间的竣工单单独审计，不归入以上两个受理分组；
- 口径版本：`1.3.0-provisional`。

公式：

```text
专线开通撤退单率 =（已撤单工单数 + 已驳回工单数）÷ 正式开通工单数
```

`provisional`表示专线范围、测试单识别和“已驳回”等同退单仍需业务确认。

## 4. 可调参数

统计多个专线类型时重复传入 `--business-type`：

```bash
python3 metrics/opening/withdrawal.py \
  --month 2026-08 \
  --business-type 互联网专线 \
  --business-type "MPLS VPN专线"
```

- `--all-business-types`：兼容参数，不额外限定业务类型；固定排除规则仍然生效；
- `--withdrawal-status`：可重复指定，替换默认分子状态；
- `--test-keyword`：可重复指定工单主题测试关键词。

## 5. 结果存储与明细

- `metric_run`：统计周期、口径版本、状态及源ETL批次；
- `result_opening_withdrawal`：全省、地市和业务类型的分子、分母、撤退单率，以及全省当月竣工量和派单月份拆分结果；
- `ads_metric_detail`：全省分母、分子、业务范围剔除、测试单剔除及竣工量拆分明细，可追溯到工单号；
- JSON文件：汇总与质量检查，不包含完整工单明细。

## 6. 核对要求

- 撤退率分母包含周期内筛选并剔除测试单后的全部正式开通工单；
- 当月竣工总量等于当月受理、当月之前受理、派单时间异常三组之和；
- 省级、地市和业务类型撤退率均使用相同公式。


## 区县统计

默认同时计算全省、地市和区县撤退率及竣工量，结果统一写入 MySQL 的 result_opening_withdrawal，区县维度为 city_county，dimension_value 包含 city 和 county。区县数量包含未归属区县，确保汇总闭合。

默认映射文件为项目根目录下 data/区县信息汇总.xlsx，缺失时使用 metrics/terminal_recovery/区县信息汇总.xlsx，需包含地市、区县、标准区县三列。可用 --county-map 指定其他路径。匹配顺序为原始区县精确匹配、区县关键词匹配、工单主题关键词回填。

使用 --no-county 关闭区县统计，此时无需映射表，沿用原有统计范围。Python 调用 calculate() 或 run() 可传 include_county=False 关闭。

运行示例：

```bash
python3 metrics/opening/withdrawal.py --month 2026-10 --county-map "/实际路径/区县信息汇总.xlsx"
python3 metrics/opening/withdrawal.py --month 2026-10 --no-county
```
