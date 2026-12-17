#!/usr/bin/env python3
"""从省级终端回收成功批次提取指定地市及其标准区县指标。"""

from __future__ import annotations

import argparse
import calendar
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from storage.database import connect
from metrics.terminal_recovery.city_business import read_city


def normalize_city(value: object) -> str:
    city = "" if value is None else str(value).strip()
    return city.removesuffix("市")


def display_city(value: object) -> str:
    return f"{normalize_city(value)}市"


def month_bounds(month: str) -> tuple[str, str]:
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        raise ValueError("月份格式应为 YYYY-MM")
    year, number = map(int, month.split("-"))
    if not 1 <= number <= 12:
        raise ValueError("月份格式应为 YYYY-MM")
    return f"{month}-01", f"{month}-{calendar.monthrange(year, number)[1]:02d}"


def calculate(database: Path | None, month: str, city: str) -> dict:
    city_short = normalize_city(city)
    if not city_short:
        raise ValueError("--city 不能为空")
    period_start, period_end = month_bounds(month)
    with connect(database) as connection:
        source_run, results = read_city(connection, period_start, period_end, city_short)
    return {
        "metric_code": "terminal_recovery",
        "metric_version": source_run["metric_version"],
        "month": month,
        "city": display_city(city_short),
        "period_start": period_start,
        "period_end": period_end,
        "source_metric_run_id": source_run["metric_run_id"],
        "quality": {"selected_result_count": len(results)},
        "results": results,
    }


def run(database: Path | None, month: str, city: str, mode: str = "both",
        output: Path | None = None) -> dict:
    report = calculate(database, month, city)
    report["metric_run_id"] = report["source_metric_run_id"]
    if mode in {"file", "both"}:
        target = output or Path(
            f"outputs/终端回收地市指标_{normalize_city(city)}_{month}.json"
        )
        target = target.expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        report["output_file"] = str(target)
    print(
        f"完成 {display_city(city)} {month} 终端回收指标："
        f"{report['metric_run_id'] or '仅文件'}",
        flush=True,
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="只读省级批次，按地市校验或导出 JSON，不新增批次")
    parser.add_argument("--month", required=True, help="月报月份，格式 YYYY-MM")
    parser.add_argument("--city", required=True, help="目标地市，例如 杭州 或 杭州市")
    parser.add_argument("--mode", choices=("file", "database", "both"), default="both")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--database", type=Path)
    args = parser.parse_args()
    run(args.database, args.month, args.city, args.mode, args.output)


if __name__ == "__main__":
    main()

