---
name: calculate-opening-withdrawal-rate
description: 从一体化售中开通工单计算专线开通撤退单率。用户提到一体化撤退单率、专线开通撤单率、已撤单或已驳回占比时使用。
---

# 一体化专线开通撤退单率

调用 `metrics/opening/withdrawal.py`，默认读取数据库 `integration_opening`，也支持本地原始文件，按 `工单结束时间` 统计。

用于月报时传入`--month YYYY-MM`，默认周期为上月26日至本月25日。例如2026年8月月报统计`2026-07-26`至`2026-08-25`。

## 算数前固定筛选

- 先限定数据来源为二编、工单类型为开通和目标统计周期。
- 从基础数据中强制剔除业务类型精确等于`行业视频行业版平台基础`、`行业视频-行业版`、`5G双域专网`的记录。
- 强制剔除业务类型包含`跨省`或`跨国`关键字的记录。
- 强制剔除业务套餐类型包含`跨省`关键字的记录。
- 上述固定排除必须先于总数、竣工量、撤退单数量和撤退率计算；`--all-business-types`也不能绕过这些排除。
- 未传`--business-type`时，使用固定排除后的全部业务类型；传入时在固定排除后进一步按精确值限定。
- 剔除主题包含“测试”或 `test` 的工单。
- 原始表以工单号为主键，指标阶段不二次去重。
- 分母：周期内筛选并剔除测试单后的正式开通工单数。
- 分子：状态为已撤单或已驳回的工单数。
- 同时统计当月已完成竣工量，并按派单时间拆分为当月受理和当月之前受理；派单时间缺失或晚于结束时间的记录单独审计。

## 原始数据和地市

若采集使用自定义目录，计算时传 `--source file --source-dir "D:\业务数据"`，将示例目录换成采集时的 `--output-dir` 原值。脚本自动追加 integration_opening，缺文件时不回退默认目录。数据库模式省略 --source-dir。

- 不传 `--source` 时读取数据库。使用 `--source file` 时从项目根目录下的 `data/raw/integration/integration_opening/` 自动匹配 `售中开通工单_开始日期_至_结束日期.xlsx` 或 .xls。缺文件时提示运行 collector/integration/fetch_withdrawal_orders.py，不能自行切换数据来源。
- 不传 `--city` 时保持全省统计。仅需一个地市时加 `--city 杭州` 等，支持带市后缀。地市结果写入 outputs/bycity/地市/ 下同名文件，数据库批次编码在原编码后追加下划线和地市简称，结果表不变。
- `--mode` 控制输出，默认 both。完全离线计算同时传 `--source file --mode file`。文件模式按入库规则校验工单号，完全相同的重复行只读一次，同号内容冲突时报错。
- 全省模式核对全省、地市和区县汇总，地市模式仅核对指定城市、区县及市内业务类型。只输出文件时跳过数据库校验。

## 执行

```bash
python3 metrics/opening/withdrawal.py \
  --month 2026-08 \
  --mode both
```

未经用户明确要求，不修改`--business-type`、`--withdrawal-status`或`--test-keyword`。文件默认写入`outputs/专线开通撤退单率_开始日期_结束日期.json`。

## 验证

- `metric_run` 成功，`result_opening_withdrawal` 包含全省、地市和业务类型结果。
- `ads_metric_detail` 能追溯分母、分子及测试单剔除明细。
- 核对`excluded_business`明细和`business_exclusion_reasons`计数，确认固定排除记录未进入分母、竣工量或撤退单数量。
- 核对公式为 `(已撤单+已驳回)/正式开通工单数`。
- 核对竣工总量等于当月受理、当月之前受理和异常派单时间三组之和。
- 按实际输出的 metric_version 核对口径。

详细口径见 `metrics/opening/withdrawal.README.md`。

## Python 解释器

若 `python3` 不可用，改用 `python` 执行本技能中的 Python 命令（包括安装依赖命令）；先确认该命令对应 Python 3.10 及以上且已安装项目依赖。Windows 已提供的 `py -3.11` 示例可保留。


## 区县统计

默认同时计算全省、地市和区县撤退率及竣工量，结果统一写入 MySQL 的 result_opening_withdrawal，区县维度为 city_county，dimension_value 包含 city 和 county。区县数量包含未归属区县，确保汇总闭合。

默认优先使用项目根目录下 data/区县信息汇总.xlsx，缺失时使用 metrics/terminal_recovery/区县信息汇总.xlsx，需包含地市、区县、标准区县三列。可用 --county-map 指定其他路径。匹配顺序为原始区县精确匹配、区县关键词匹配、工单主题关键词回填。

使用 --no-county 关闭区县统计，此时无需映射表，沿用原有统计范围。Python 调用 calculate() 或 run() 可传 include_county=False 关闭。

运行示例：

```bash
python3 metrics/opening/withdrawal.py --month 2026-10 --county-map "/实际路径/区县信息汇总.xlsx"
python3 metrics/opening/withdrawal.py --month 2026-10 --no-county
```
