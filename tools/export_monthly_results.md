# 月报结果导出及回导（MySQL 8）

将 tools/export_monthly_results.py 放到线上项目同一位置，从项目根目录执行。复用 storage/database.py 的 MySQL 配置及 PyMySQL。无需 mysqldump，不在源库建表或改数据。请在月报任务全部结束后运行，避免同时改表。

## 线上导出

```powershell
python tools/export_monthly_results.py --month 2026-11 --with-golden --with-manual
```

导出到 exports/results_2026-11_时间戳，也可用 --output 指定不存在的新目录。完整导出以生成 manifest.json 且命令成功退出为准。查看 warnings、各表行数、批次列表和手工文件列表，对照线上运行记录排查空表和缺项。脚本不会补算缺少的指标。

- --month YYYY-MM 选择 period_end 在该月的所有成功批次，含25日、月底、滚动趋势及重复执行的成功版本。按批次完整导出，不对批次内的历史趋势行二次截断。默认排除版本后缀 -range，加 --include-range 可一起导出。
- --all 替代 --month，导出所有月份成功结果，含自定义周期。未关联成功批次的孤立行、失败及运行中批次不导出。
- 结果包括 metric_run、result_*、手工结果表以及月报直接读取的售后投诉、终端利旧当月和累计结果 JSON 表。排除 intermediate_*、ads_metric_detail、旧表 ads_metric_result 以及装机和库存利旧过程审计表。按源库实际存在的表生成 SQL。未关联批次的手工表按 report_month 选择。
- --with-golden 附带年初至目标月点金三类原始数据、周期映射及关联 etl_run。--all 时包含全部点金周期。未选择此项时不包含点金依赖。
- --with-manual 另附 outputs/manual_metrics 中 report_month 匹配且有 metric_set 的 JSON，可用 --manual-dir 指向实际目录。另行指定的企宽文件、PPT 模板等自行随项目同步。脚本不是全库备份，不含全部取数原件、数据库账号或项目程序。
- 结果明细和审计 JSON 可能含业务敏感信息，使用受控渠道传输并限制离线访问。

## 线下回导

把生成目录整体复制到线下。进入包含 import_all.txt 的目录后启动 MySQL 客户端，建议使用新库。请勿在已有数据的库直接执行，原主键和批次号会保留。脚本不清空或覆盖已有行。

```powershell
mysql --default-character-set=utf8mb4 -u root -p
```

在 MySQL 客户端输入以下命令。建库失败时先停下，选择新库名。

```sql
CREATE DATABASE monthly_offline_202611 CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE monthly_offline_202611;
SOURCE import_all.txt
SOURCE verify.sql
```

不使用命令行时，按数字前缀依次执行各表 SQL，最后执行 verify.sql。不要在同一个库重复执行。每张表单独提交，若中途失败先查报错，建议修正后用新的空库重试。大 JSON 超过 max_allowed_packet 时请检查线下服务端及客户端的限制。
确认没有 SQL 错误且 check_result 全部为 OK。此处核对行数，不校验所有字段。manifest.json 提供各 SQL 文件的 SHA256。
将附带的 outputs/manual_metrics 放到线下项目对应目录，留意已有同月同指标重名或重复 JSON。将线下 storage/database.py 的 DEFAULT_DATABASE 指向新库。在相同版本项目中读取结果。仅结果库无法替代原始数据重算。
