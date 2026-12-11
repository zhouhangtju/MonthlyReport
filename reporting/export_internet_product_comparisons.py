"""Export stored city/county internet product comparisons without recomputing."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from storage.database import connect
from metrics.opening.daily.split_evidence import workbook


def comparison_rows(records):
    output = []
    for record in records:
        dim = json.loads(record["dimension_value"])
        suffix = record["metric_code"].rsplit("_", 1)[-1]
        status = dim.get("calculation_status")
        if not status:
            status = ("数据缺失" if record["denominator"] is None else
                      "基期为零" if record["denominator"] == 0 else "正常")
        output.append({
            "指标": "互联网专线产品开通量" + ("同比" if suffix == "yoy" else "环比"),
            "地市": record["city"], "区县": record["county"] or "本市合计",
            "月份": dim["month"], "产品": dim["product"],
            "对比月份": dim["comparison_month"],
            "分子（本期减基期）": record["numerator"],
            "分母（基期开通量）": record["denominator"],
            "变化率（小数）": record["metric_value"], "计算状态": status,
        })
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", required=True, help="报告月份 YYYY-MM")
    parser.add_argument("--city", help="地市名称，如杭州或杭州市；省略导出全部地市")
    parser.add_argument("--run-id", help="指定地市批次；省略选择该月最新成功批次")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    from metrics.opening.bycity.dedicated_line_metrics_by_city import month_dates
    end = month_dates(args.month)[1]
    with connect(None) as connection:
        sql = """SELECT metric_run_id FROM metric_run
                 WHERE metric_code='orchestration_city_metrics' AND status='success' AND period_end=?"""
        params = [end]
        if args.run_id:
            sql += " AND metric_run_id=?"
            params.append(args.run_id)
        run = connection.execute(sql + " ORDER BY finished_at DESC,metric_run_id DESC LIMIT 1", params).fetchone()
        if not run:
            raise RuntimeError("该月没有匹配的地市成功批次，请先运行省级算数")
        sql = """SELECT * FROM result_orchestration_city WHERE metric_run_id=? AND report_month=?
                 AND indicator_month=? AND metric_code IN ('internet_product_opening_yoy',
                 'internet_product_opening_mom') AND dimension_type IN
                 ('month_city_product_comparison','month_city_county_product_comparison')"""
        params = [run["metric_run_id"], args.month, args.month]
        if args.city:
            sql += " AND city=?"
            params.append(args.city if args.city.endswith("市") else args.city + "市")
        records = connection.execute(sql + " ORDER BY city,county,metric_code,result_id", params).fetchall()
    if not records:
        raise RuntimeError("该批次没有产品比较结果")
    missing = [r for r in records if r["dimension_type"] == "month_city_county_product_comparison"]
    if not missing:
        raise RuntimeError("该批次尚未生成区县分产品比较结果，请重跑升级后的省级算数入口")
    workbook(args.output, comparison_rows(records))
    print(f"已导出 {len(records)} 条，批次 {run['metric_run_id']}，文件 {args.output}")


if __name__ == "__main__":
    main()
