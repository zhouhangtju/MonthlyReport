---
name: collect-qikuan-acceptance-orders
description: 从编排系统的企业宽带业务统计报表导出企宽全部受理明细，按起止时间拆成两批、合并并保存 MySQL，生成原企宽退单率及撤退单原因算数脚本可直接读取的标准 Excel。用户需要企宽开通退单数据统计表、企宽受理明细或为企宽撤退指标准备数据时使用；不用于有数企宽装机量或装机明细取数。
---

# 企宽全部受理明细取数

在项目根目录调用 `collector/orchestration/fetch_qikuan_acceptance.py`。本技能只取数、适配输入和保存原始数据，不自动执行算数。

## 日期与执行

- 必须明确 `start_time`、`end_time`，按“工单受理时间”筛选。用户日期包含首尾，脚本自动均分为连续的两批，单日范围只导出一批。
- 例如 11 月报告使用 2026-10-26 至 2026-11-25：业务批次为 10/26～11/10、11/11～11/25。
- 样本提示平台 `end_time` 不包含当天，默认 `--end-boundary exclusive`，两批实际请求为 `[2026-10-26,2026-11-11)`、`[2026-11-11,2026-11-26)`。这是基于样本的默认适配，正式运行会校验明细日期；如已核实平台包含结束日，显式传 `--end-boundary inclusive`，不要手动给用户参数再加一天。
- 沿用现有有效登录态，认证优先级为 `--token`、`GDDL_TOKEN`、`GDDL_ZYTOKEN`；Cookie 为 `--cookie`、`GDDL_COOKIE`。Token 同时放在 `authorization` 和 `token` 请求头。不要回显凭证或将凭证写入代码、清单。认证失效时停止，更新本机登录态后重跑，不调用流程日志子系统的短信登录脚本。

```bash
python collector/orchestration/fetch_qikuan_acceptance.py --start-time 2026-10-26 --end-time 2026-11-25 --mode both
```

支持 `--start_time`/`--end_time` 和 `--start-date`/`--end-date` 别名。依赖项目已有的 requests、openpyxl、xlrd、pymysql。

## 输出与数据库

- 每次运行创建独立批次目录：默认 `data/raw/orchestration/qikuan_acceptance/起始日期_结束日期/批次号/`，不覆盖历史采集。
- `file` 只生成文件，不连接数据库；`both` 保留两批原始 XLS、标准 XLSX、manifest 并入库；`database` 入库成功后清理两批下载 XLS，仍保留标准 XLSX 和 manifest，供原算数脚本读取。
- 标准文件第一行为表头，工作表 `Sheet1`，保留原有 20 列，加上 `CITY`（地市）、`CELL`（用户地址）、`OP_REMARK`、`FIRST_LEVEL_PROBLEM`（退单一级原因）。`已退单→退单完成`、`已撤单→撤单完成`；其他状态保留，全部明细进入原算数分母。
- 两个算数入口支持默认数据库读取，qikuan_common.py、计算公式和结果表口径保持不变。后续算数只需显式指定报告 `--month`，默认读取数据库中上月26日至本月25日的最新成功完整批次；原 `--input` 文件方式继续兼容。原算数脚本月份只作结果标签，日期过滤由本取数脚本完成。
- 区县仍按原脚本的 `CELL` 地址规则定位，不改为直接使用平台区县列。算数入口默认使用项目内 `metrics/terminal_recovery/区县信息汇总.xlsx`，正常无需传入 `--county-map`。
- 新表 `qikuan_acceptance_batch` 保存完整周期、采集时间、行数、文件哈希、分片清单；`qikuan_acceptance_order` 保存地市、区县、工单号、受理时间、状态、兼容状态、一级原因、地址和完整原始 20 字段 JSON。由 storage/database.py 的现有连接配置建表和写入；不改动现有结果表。
- 每次采集保留独立快照。同一工单在不同采集批次可能状态不同，查询时必须指定 batch_id；不可将多个批次直接拼成当月分母。manifest 记录的是采集时最新状态，不冒充统计期末冻结状态。

## 完整性检查与失败处理

- 每批查询总数、导出、核对日期和固定表头、复查总数。两批全部通过后才生成标准文件并在同一事务保存批次和明细。
- 旧版 XLS 最多 65,534 条明细，超限立即停止；缩短本次起止范围后重跑，不能截断或直接取消校验。
- 两批之间出现同一工单号时停止核对边界；不静默去重。同批重复明细保留并记录额外行数，以保持原算数“每行一单”的口径。
- 17 位 CRM 工单号在平台 XLS 中可能已为数字。保留其读到的值并记录精度风险，不能恢复平台已损失的数字，不将 CRM 号当主键。
- 表头、日期、浙江 11 地市、撤退单五类一级原因、导出条数异常，均停止且不发布半批数据。失败 manifest 保留；认证/网络错误不循环重试。
- 查看 stdout 的 standard_file、manifest、batch_id、row_count；进度写 stderr。文件模式可先用于线上验证，确认两批时间覆盖、条数和原因分类后再运行 both。
