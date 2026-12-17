"""Read-only MySQL export for monthly report results. Run in the project root."""
import argparse
import hashlib
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

import pymysql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from storage.database import _config
from storage.metric_results import TABLES

GOLD = ("orch_golden_cloud", "orch_golden_transport", "orch_golden_internet")
# 终端利旧仍使用这两张审计表。
AUDITS = {"terminal_reuse_result_audit",
          "terminal_reuse_cumulative_audit"}
EXPECTED = set(TABLES.values()) | AUDITS | {
    "result_orchestration_city", "result_after_sales_line_stock_city",
    "result_after_sales_line_stock_county", "result_terminal_reuse",
    "manual_metric_result"}


def ident(s):
    return "`" + s.replace("`", "``") + "`"


def literal(value):
    if value is None:
        return "NULL"
    if isinstance(value, bytes):
        return "X'" + value.hex() + "'"
    if isinstance(value, (int, float)):
        return str(value)
    # Independent of the destination's NO_BACKSLASH_ESCAPES setting.
    return "CONVERT(X'" + str(value).encode("utf8").hex() + "' USING utf8mb4)"


def write_table(db, folder, index, name, where, args):
    table = ident(name)
    with db.cursor() as c:
        c.execute("SHOW CREATE TABLE " + table)
        ddl = c.fetchone()[1]
        c.execute("SHOW COLUMNS FROM " + table)
        fields = [r[0] for r in c if not re.search(r"(VIRTUAL|STORED) GENERATED", r[5], re.I)]
    cols = ",".join(map(ident, fields))
    path = folder / f"{index:02d}_{name}.sql"
    digest = hashlib.sha256()
    count = 0
    with path.open("wb") as file, db.cursor(pymysql.cursors.SSCursor) as c:
        def emit(s):
            data = (s + "\n").encode("utf8")
            digest.update(data)
            file.write(data)
        emit("SET NAMES utf8mb4;")
        emit("SET time_zone='+00:00';")
        emit(ddl.replace("CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ", 1) + ";")
        emit("START TRANSACTION;")
        query = f"SELECT {cols} FROM {table}"
        c.execute((query.replace("%", "%%") if args else query) + " WHERE " + where, args or None)
        prefix = f"INSERT INTO {table} ({cols}) VALUES\n"
        batch, size = [], 0
        for row in c:
            item = "(" + ",".join(map(literal, row)) + ")"
            if batch and (size + len(item) > 512000 or len(batch) >= 500):
                emit(prefix + ",\n".join(batch) + ";")
                batch, size = [], 0
            batch.append(item)
            size += len(item)
            count += 1
        if batch:
            emit(prefix + ",\n".join(batch) + ";")
        emit("COMMIT;")
    print(path.name, count, flush=True)
    return dict(file=path.name, table=name, rows=count, sha256=digest.hexdigest())


def export(db, folder, month, golden=False, manual=None, include_range=False):
    with db.cursor() as c:
        c.execute("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        c.execute("SET time_zone='+00:00'")
        c.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
        c.execute("SHOW FULL TABLES WHERE Table_type='BASE TABLE'")
        tables = {r[0] for r in c}
        if "metric_run" not in tables:
            raise ValueError("缺少 metric_run，请检查数据库配置")
        names = tables & EXPECTED
        names.update(t for t in tables if re.fullmatch("result_[a-zA-Z0-9_]+", t))
        rule = "status='success'"
        args = ()
        if month:
            rule += " AND LEFT(period_end,7)=%s"
            args = (month,)
            if not include_range:
                rule += " AND RIGHT(metric_version,6)<>'-range'"
        # Include the 12 preceding months for the after-sales trend, without expanding other metrics.
        current_rule, current_args = rule, args
        if month and "result_after_sales_complaint" in tables:
            rule = ("(" + rule + ") OR (status='success' AND metric_code IN "
                    "('after_sales_complaint_metrics','after_sales_ratio_history') "
                    "AND period_start>=%s AND period_end<%s)")
            args += (str(int(month[:4])-1) + month[4:] + "-01", month+"-01")
        c.execute("SELECT metric_run_id,metric_code,metric_version,period_start,period_end FROM metric_run WHERE "
                  + rule + " ORDER BY metric_code,started_at,metric_run_id", args or None)
        runs = c.fetchall()
        if not runs:
            raise ValueError("没有符合条件的成功指标批次")
        queries = [("metric_run", rule, args)]
        warnings = ["未找到表 " + t for t in sorted(EXPECTED - tables)]
        for name in sorted(names):
            c.execute("SHOW COLUMNS FROM " + ident(name))
            fields = {r[0] for r in c}
            if "metric_run_id" in fields:
                scope, params = (rule, args) if name == "result_after_sales_complaint" else (current_rule, current_args)
                queries.append((name, "BINARY metric_run_id IN (SELECT BINARY metric_run_id FROM metric_run WHERE "
                                + scope + ")", params))
            elif "report_month" in fields or not month:
                queries.append((name, "report_month=%s" if month else "1", current_args))
            else:
                warnings.append("无批次或月份字段，已跳过 " + name)
        if golden:
            required = set(GOLD) | {"etl_run", "raw_period_batch", "raw_period_row"}
            if required - tables:
                raise ValueError("缺少点金依赖表 " + str(sorted(required - tables)))
            scope = "dataset_code IN (%s,%s,%s)"
            params = GOLD
            if month:
                scope += " AND period_end BETWEEN %s AND %s"
                params += (month[:4] + "-01-25", month + "-25")
            queries.append(("etl_run", "run_id IN (SELECT run_id FROM raw_period_batch WHERE "
                            + scope + ")", params))
            queries.append(("raw_period_batch", scope, params))
            for code in GOLD:
                queries.append((code, "id IN (SELECT row_id FROM raw_period_row WHERE " + scope
                                + " AND dataset_code=%s)", params + (code,)))
            queries.append(("raw_period_row", scope, params))
    folder.mkdir(parents=True, exist_ok=False)
    entries = [write_table(db, folder, i, *q) for i, q in enumerate(queries, 1)]
    db.rollback()
    (folder/"import_all.txt").write_text("".join("SOURCE " + f["file"] + ";\n" for f in entries), encoding="utf8")
    checks = [
        f"SELECT '{f['file']}' AS sql_file, {f['rows']} AS expected_rows, "
        f"COUNT(*) AS actual_rows FROM {ident(f['table'])}"
        for f in entries
    ]
    verify = "SELECT *,IF(actual_rows=expected_rows,'OK','MISMATCH') AS check_result FROM (\n"
    verify += "\nUNION ALL\n".join(checks) + "\n) AS counts;\n"
    (folder/"verify.sql").write_text(verify, encoding="utf8")
    copied = []
    if manual:
        if not manual.is_dir():
            warnings.append("手工结果目录不存在 " + str(manual))
        for path in sorted(manual.glob("*.json")):
            doc = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(doc, dict) and doc.get("metric_set") and (not month or doc.get("report_month")==month):
                dest = folder / "outputs" / "manual_metrics" / path.name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, dest)
                copied.append(path.name)
        if not copied:
            warnings.append("没有匹配的手工 JSON")
    manifest = dict(month=month or "all", batches=runs, files=entries, manual=copied, warnings=warnings)
    (folder/"manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2, default=str), encoding="utf8")
    for message in warnings:
        print("注意", message)
    print(f"完成 {len(runs)} 个成功批次，{len(entries)} 张表，{sum(x['rows'] for x in entries)} 行", folder)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--month", help="YYYY-MM")
    scope.add_argument("--all", action="store_true", help="所有时间的成功批次，含自定义周期")
    parser.add_argument("--include-range", action="store_true", help="月度导出同时包含自定义周期")
    parser.add_argument("--with-golden", action="store_true", help="包含点金年初至当月的相关源数据")
    parser.add_argument("--with-manual", action="store_true", help="附带手工 JSON 文件")
    parser.add_argument("--manual-dir", type=Path, default=ROOT/"outputs"/"manual_metrics")
    parser.add_argument("--output", type=Path, help="指定尚不存在的输出目录")
    args = parser.parse_args()
    if args.month and not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", args.month):
        parser.error("--month 格式应为 YYYY-MM")
    target = args.output or ROOT/"exports"/f"results_{args.month or 'all'}_{datetime.now():%Y%m%d_%H%M%S}"
    with pymysql.connect(**_config()) as db:
        export(db, target, args.month, args.with_golden, args.manual_dir if args.with_manual else None,
               args.include_range)


if __name__ == "__main__":
    main()
