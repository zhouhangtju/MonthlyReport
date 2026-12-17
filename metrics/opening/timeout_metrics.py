"""从编排专线工单计算自然月省、市售中超时指标。"""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sys
import uuid

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from metrics.opening.timeout_intermediate import CITIES, TABLE, build, norm
from storage.database import connect, initialize, _covered_by_intervals
from storage.metric_results import insert_results

OWNER = "orchestration_timeout_metrics"


def bounds(month):
    first = date.fromisoformat(month + "-01")
    stop = (first + timedelta(days=31)).replace(day=1)
    return first.isoformat(), (stop - timedelta(days=1)).isoformat(), stop.isoformat()


def aggregate(rows, start, end, audit, rerecord_by_flag=False):
    groups = defaultdict(Counter)
    for row in rows:
        city = norm(row["地市"]).removeprefix("浙江省").removeprefix("浙江").removesuffix("市")
        if city not in CITIES:
            audit["未归属地市（仅计全省）"] += 1
        flag = norm(row["是否超时-2"])
        repeat = norm(row["是否撤单重录"])
        for area in (["全省", city] if city in CITIES else ["全省"]):
            for kind in ("整体", norm(row["订单类型"])):
                c = groups[area, kind]
                c["total"] += 1
                c["timeout"] += flag == "是"
                c["unknown"] += flag not in ("是", "否")
                c["completed"] += flag == "是" and row["订单状态-2"] == "竣工"
                c["repeat"] += repeat == "是"
                c["repeat_unknown"] += repeat not in ("是", "否")

    results = []
    for area in ["全省", *CITIES]:
        for kind in ("整体", "开通", "变更"):
            c = groups[area, kind]
            total = c["total"]
            timeout = None if c["unknown"] else c["timeout"]
            rate = timeout / total if total and timeout is not None else None
            values = {
                "order_count": total,
                "timeout_count": timeout,
                "timeout_rate": rate,
                "completed_timeout_count": None if c["unknown"] else c["completed"],
                # 完结时间窗口无法证明月末在途数量为零。
                "in_transit_timeout_count": None,
                "rerecord_timeout_count": c["repeat"] if rerecord_by_flag and not c["repeat_unknown"] else None,
            }
            for code, value in values.items():
                results.append(dict(
                    metric_code=code, dimension_type="province" if area == "全省" else "city",
                    dimension=dict(month=start[:7], period_start=start, period_end=end,
                                   city=area, order_type=kind),
                    metric_value=value, numerator=timeout if code == "timeout_rate" else value,
                    denominator=total if code == "timeout_rate" else None))
    audit["撤单重录标志为是（待核实）"] = groups["全省", "整体"]["repeat"]
    return results


def calculate(db, month, rerecord_by_flag=False):
    start, end, stop = bounds(month)
    sources = db.execute("""SELECT run_id, period_start, period_end FROM etl_run
        WHERE dataset_code='orch_opening' AND status='success' AND rows_failed=0
        AND period_start<=? AND period_end>=?
        AND NOT EXISTS (SELECT 1 FROM data_retention_purge p
            WHERE p.dataset_code=etl_run.dataset_code AND p.purged_at>=etl_run.started_at
            AND p.period_end>=etl_run.period_start AND p.period_start<=etl_run.period_end)
        """, (end, start)).fetchall()
    if not _covered_by_intervals(sources, start, end):
        raise ValueError(f"orch_opening 成功入库批次未覆盖 {start} 至 {end}，请核查采集记录")
    run = "orch_timeout_" + uuid.uuid4().hex
    version = "1.0-flag" if rerecord_by_flag else "1.0"
    db.execute("""INSERT INTO metric_run (metric_run_id,metric_code,metric_version,
        period_start,period_end,started_at,status,source_runs) VALUES (?,?,?,?,?,?,?,?)""",
        (run, OWNER, version, start, end, datetime.now().isoformat(), "running",
         json.dumps([r["run_id"] for r in sources])))
    audit = build(db, run, start, stop)
    rows = db.execute(f"""SELECT 地市,订单类型,`是否超时-2`,`订单状态-2`,是否撤单重录
        FROM {TABLE} WHERE metric_run_id=?""", (run,))
    results = aggregate(rows, start, end, audit, rerecord_by_flag)
    if results[0]["metric_value"] != audit["保留"] or len(results) != 216:
        raise RuntimeError("中间表或省市结果数量校验失败")
    insert_results(db, OWNER, run, results)
    db.execute("UPDATE metric_run SET status='success',finished_at=? WHERE metric_run_id=?",
               (datetime.now().isoformat(), run))
    return dict(metric_run_id=run, month=month, version=version, audit=audit,
                result_count=len(results), null_count=sum(r["metric_value"] is None for r in results),
                note="在途缺少快照，留空。撤单重录" + ("仅按标志统计" if rerecord_by_flag else "口径待确认，留空"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", required=True, help="YYYY-MM")
    parser.add_argument("--rerecord-by-flag", action="store_true", help="仅在确认按是否撤单重录=是计数时启用")
    args = parser.parse_args()
    bounds(args.month)
    initialize(None, dataset_codes=("orch_opening",))
    with connect(None) as db:
        report = calculate(db, args.month, args.rerecord_by_flag)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
