"""按订单结束时间清洗编排售中工单，保留原始状态供核查。"""
from collections import Counter
import unicodedata

TABLE = "intermediate_orchestration_timeout"
RAW = ("订单号", "主题", "地市", "区县名称", "业务分类", "业务类型", "订单类型",
       "订单状态", "是否超时", "是否撤单重录", "首次考核超时时限", "考核超时时限",
       "工单报结时间", "订单结束时间")
FIELDS = RAW + ("订单状态-2", "是否超时-2")
STATUS = {"已关闭": "竣工", "已完成": "竣工", "已撤单": "撤退单", "已驳回": "撤退单"}
CITIES = "杭州 宁波 温州 嘉兴 湖州 绍兴 金华 衢州 舟山 台州 丽水".split()


def norm(value):
    return unicodedata.normalize("NFKC", str(value or "")).strip()


def clean(row, audit):
    if norm(row["业务分类"]) != "集客专线(省内)":
        audit["排除业务分类"] += 1
    elif any(word in norm(row["主题"]) for word in ("测试", "端到端", "割接测试")):
        audit["排除主题"] += 1
    elif norm(row["订单类型"]) not in ("开通", "变更"):
        audit["排除订单类型"] += 1
    elif norm(row["业务类型"]) in ("E企组网", "专线卫士", "行业视频专线版"):
        audit["排除业务类型"] += 1
    else:
        status = norm(row["订单状态"])
        mapped = STATUS.get(status, status)
        flag = "否" if mapped == "撤退单" else row["是否超时"]
        if status not in STATUS:
            audit["其他状态"] += 1
        if norm(flag) not in ("是", "否"):
            audit["超时标志未知"] += 1
        audit["保留"] += 1
        return {**row, "订单状态-2": mapped, "是否超时-2": flag}


def columns(fields):
    return ",".join(f"`{key}`" for key in fields)


def build(db, run, start, stop):
    cursor = db.execute(f"SELECT {columns(RAW)} FROM orch_opening "
                        "WHERE TRIM(`订单结束时间`) >= ? AND TRIM(`订单结束时间`) < ?",
                        (start, stop))
    sql = (f"INSERT INTO {TABLE} (metric_run_id,{columns(FIELDS)}) "
           f"VALUES (?{',?' * len(FIELDS)})")
    audit = Counter()
    while batch := cursor.fetchmany(1000):
        audit["原始"] += len(batch)
        values = []
        for row in batch:
            item = clean(dict(row), audit)
            if item:
                values.append((run, *(item[k] for k in FIELDS)))
        if values:
            db.executemany(sql, values)
    if not audit["保留"]:
        raise ValueError(f"当月没有符合条件的售中工单，请核对取数范围和字段。{dict(audit)}")
    return audit
