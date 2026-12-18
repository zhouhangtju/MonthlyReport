"""计算专线/专网重复投诉率。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from metrics.complaint.repeat_rate import run_line as run, monthly_period
from metrics.installation.common import city as normalize_city


def main() -> None:
    parser = argparse.ArgumentParser(description="计算专线/专网重复投诉率")
    parser.add_argument("--database", type=Path, help="兼容旧命令；始终使用 database.py 中的 MySQL 配置")
    parser.add_argument("--month", help="月报月份 YYYY-MM，含当月及前两个月")
    parser.add_argument("--start-date")
    parser.add_argument("--end-date")
    parser.add_argument("--source", choices=("database", "file"), default="database")
    parser.add_argument("--source-dir", type=Path, help="EOMS 取数时的 --output-dir")
    parser.add_argument("--city", help="杭州或杭州市")
    parser.add_argument("--review-city", nargs=2, action="append", default=[], metavar=("工单号", "地市"))
    parser.add_argument("--mode", choices=("file", "database", "both"), default="both")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    options = vars(args)
    pairs = options.pop("review_city")
    if len(dict(pairs)) != len(pairs):
        parser.error("复核工单号不能重复")
    try:
        report = run(**options, city_reviews={k:normalize_city(v) for k,v in pairs})
    except (ValueError, FileNotFoundError) as exc:
        parser.error(str(exc))
    print(json.dumps({key: report[key] for key in ("metric_run_id", "quality", "results", "output_file")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
