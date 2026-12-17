"""全省终端回收的地市业务交叉表及同批次读取。"""
import json
import math
from collections import Counter
from itertools import product


class CityBusiness:
    def __init__(self, cities, devices, businesses):
        self.cities = cities
        self.devices = devices
        self.businesses = businesses
        self.counts = Counter()
        self.other_business = Counter()
        self.other_city = Counter()
        self.exclusions = Counter()

    def add(self, city, device, business, quantity):
        if not math.isfinite(quantity):
            raise ValueError(f"无效拆回数量 {quantity}")
        known_city = city in self.cities
        known_business = business in self.businesses
        if not known_city:
            self.exclusions["地市"] += 1
        if not known_business:
            self.exclusions["业务类别2"] += 1
        if device not in self.devices:
            self.exclusions["型号匹配"] += 1
        elif known_city and known_business:
            self.counts[city, device, business] += quantity
        elif known_city:
            self.other_business[city, device] += quantity
        elif known_business:
            self.other_city[device, business] += quantity

    def finish(self, sheet, business_totals, city_totals):
        for device, business in product(self.devices, self.businesses):
            total = sum(self.counts[c, device, business] for c in self.cities)
            if not math.isclose(total + self.other_city[device, business], business_totals[device, business]):
                raise ValueError(f"省市业务数量不一致：{device} {business}")
        rows = []
        for city in self.cities:
            for i, device in enumerate(self.devices, 1):
                total = sum(self.counts[city, device, b] for b in self.businesses)
                if not math.isclose(total + self.other_business[city, device], city_totals[device, city]):
                    raise ValueError(f"地市设备数量不一致：{city} {device}")
                for j, business in enumerate(self.businesses, 2):
                    value = self.counts[city, device, business]
                    rows.append({
                        "metric_code": "terminal_recovery_count", "dimension_type": "city_business",
                        "dimension": {"sheet": sheet, "table": "city_business", "row_index": i,
                                      "column_index": j, "label_column": "地市·型号匹配",
                                      "label": f"{city}·{device}", "column": business},
                        "numerator": value, "denominator": 1, "metric_value": value,
                    })
        quality = {
            "city_count": len(self.cities), "device_type_count": len(self.devices),
            "business_type_count": len(self.businesses), "excluded_rows_by_field": dict(self.exclusions),
            "unclassified_business_by_city_device": {"·".join(k): v for k, v in self.other_business.items()},
            "unclassified_city_by_device_business": {"·".join(k): v for k, v in self.other_city.items()},
        }
        return rows, quality


def read_city(connection, start, end, city):
    """只读最新成功省级批次，保留全省对比数据和本市明细。"""
    run = connection.execute(
        """SELECT * FROM metric_run WHERE metric_code='terminal_recovery'
           AND metric_version NOT LIKE '%-range' AND status='success' AND period_start=? AND period_end=?
           ORDER BY started_at DESC, metric_run_id DESC LIMIT 1""", (start, end)
    ).fetchone()
    if not run:
        raise RuntimeError(f"{start[:7]} 缺少成功的省级终端回收批次，请运行省级终端回收计算脚本")
    records = connection.execute(
        """SELECT result_id,metric_run_id,metric_code,dimension_type,dimension_value,
                  numerator,denominator,metric_value FROM result_terminal_recovery
           WHERE metric_run_id=? AND dimension_type IN ('city','city_summary','business',
                 'district_summary','city_business') ORDER BY result_id""", (run["metric_run_id"],)
    ).fetchall()
    city = city.removesuffix("市")
    selected = []
    expected = set()
    actual = Counter()
    for record in records:
        row = dict(record)
        dim = json.loads(row.pop("dimension_value"))
        kind = row["dimension_type"]
        label, column = dim["label"], dim["column"]
        if kind in ("district_summary", "city_business"):
            owner, _, name = label.partition("·")
            if owner.removesuffix("市") != city:
                continue
            dim["label"] = f"{city}·{name}"
            if kind == "city_business":
                if row["metric_value"] is None:
                    raise RuntimeError(f"{city} {name} {column} 数量为空，请重新运行省级终端回收计算脚本")
                actual[name, column] += 1
        elif kind == "business" and "总计" not in (label, column):
            expected.add((label, column))
        selected.append(dict(row, dimension=dim))
    if not expected or actual != Counter(expected):
        raise RuntimeError(f"{start[:7]} {city} 的 city_business 缺失、重复或不完整，请重新运行省级终端回收计算脚本")
    return dict(run), selected
