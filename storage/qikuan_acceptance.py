"""企宽受理明细按采集批次保存，保留所有源行，不更新其他批次。"""
from __future__ import annotations

import json

from storage.database import connect


SCHEMA = """
CREATE TABLE IF NOT EXISTS qikuan_acceptance_batch (
    batch_id CHAR(32) PRIMARY KEY,
    period_start CHAR(10) NOT NULL,
    period_end CHAR(10) NOT NULL,
    captured_at VARCHAR(40) NOT NULL,
    row_count INT NOT NULL,
    status VARCHAR(16) NOT NULL,
    standard_sha256 CHAR(64) NOT NULL,
    manifest_json LONGTEXT NOT NULL,
    KEY idx_qikuan_acceptance_period (period_start, period_end, status, captured_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS qikuan_acceptance_order (
    batch_id CHAR(32) NOT NULL,
    part_number SMALLINT NOT NULL,
    source_row_number INT NOT NULL,
    networkorder_no VARCHAR(255) NOT NULL,
    city VARCHAR(32) NOT NULL,
    county VARCHAR(128) NULL,
    first_send_time VARCHAR(40) NOT NULL,
    order_status VARCHAR(64) NOT NULL,
    op_remark VARCHAR(64) NOT NULL,
    first_level_problem VARCHAR(255) NULL,
    cell LONGTEXT NULL,
    source_json LONGTEXT NOT NULL,
    PRIMARY KEY (batch_id, part_number, source_row_number),
    KEY idx_qikuan_acceptance_order (networkorder_no),
    KEY idx_qikuan_acceptance_city (batch_id, city),
    FOREIGN KEY (batch_id) REFERENCES qikuan_acceptance_batch(batch_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""


def save_batch(manifest, records):
    """只有全部分片通过校验才调用。DDL 预先完成，批次和源行在同一事务提交。"""
    if manifest["status"] != "success" or not records or manifest["row_count"] != len(records):
        raise ValueError("仅允许保存已完整校验的非空成功批次")
    if sum(part["row_count"] for part in manifest["parts"]) != len(records):
        raise ValueError("分片行数与总行数不一致")
    with connect() as connection:
        connection.executescript(SCHEMA)
    with connect() as connection:
        connection.execute("""INSERT INTO qikuan_acceptance_batch
            (batch_id, period_start, period_end, captured_at, row_count, status, standard_sha256, manifest_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (manifest["batch_id"], manifest["period_start"], manifest["period_end"], manifest["captured_at"],
             len(records), "success", manifest["standard_sha256"], json.dumps(manifest, ensure_ascii=False)))
        sql = """INSERT INTO qikuan_acceptance_order
            (batch_id, part_number, source_row_number, networkorder_no, city, county, first_send_time,
             order_status, op_remark, first_level_problem, cell, source_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""
        for offset in range(0, len(records), 500):
            values = []
            for record in records[offset:offset + 500]:
                raw = record["raw"]
                values.append((manifest["batch_id"], record["part_number"], record["source_row_number"],
                               raw["networkorder_no"], raw["city"], raw["county"], raw["first_send_time"],
                               raw["order_status"], record["OP_REMARK"], record["FIRST_LEVEL_PROBLEM"],
                               raw["cell"], json.dumps(raw, ensure_ascii=False, allow_nan=False)))
            connection.executemany(sql, values)
        actual = connection.execute("SELECT COUNT(*) AS n FROM qikuan_acceptance_order WHERE batch_id=?",
                                    (manifest["batch_id"],)).fetchone()["n"]
        if actual != len(records):
            raise ValueError("入库行数核对失败，将回滚整个采集批次")


def month_period(month):
    """企宽撤退指标固定业务周期：上月26日至本月25日（包含首尾）。"""
    from datetime import date, timedelta
    import re
    if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", month or ""):
        raise ValueError("月份必须为 YYYY-MM")
    first = date.fromisoformat(month + "-01")
    previous = first - timedelta(days=1)
    return previous.replace(day=26).isoformat(), first.replace(day=25).isoformat()


def load_month_batch(month, *, batch_id=None):
    """只读取一个精确完整周期的成功批次，避免跨批次重复计数。"""
    start, end = month_period(month)
    with connect() as connection:
        sql = """SELECT * FROM qikuan_acceptance_batch
                 WHERE period_start=? AND period_end=? AND status='success'"""
        params = [start, end]
        if batch_id:
            sql += " AND batch_id=?"
            params.append(batch_id)
        sql += " ORDER BY captured_at DESC, batch_id DESC LIMIT 1"
        batch = connection.execute(sql, params).fetchone()
        if batch is None:
            raise ValueError(f"{month} 缺少 {start} 至 {end} 的成功企宽受理完整批次，请先完成取数入库")
        rows = connection.execute(
            "SELECT * FROM qikuan_acceptance_order WHERE batch_id=? ORDER BY part_number, source_row_number",
            (batch["batch_id"],)).fetchall()
    if not rows or len(rows) != batch["row_count"]:
        raise ValueError("企宽数据库批次明细数与批次总行数不一致")
    manifest = json.loads(batch["manifest_json"])
    from collections import Counter
    actual = Counter(row["part_number"] for row in rows)
    expected = {part["part_number"]: part["row_count"] for part in manifest["parts"]}
    if any(actual.get(part, 0) != count for part, count in expected.items()) or set(actual) - set(expected):
        raise ValueError("企宽数据库分片明细数与清单不一致")
    from datetime import datetime
    records = []
    for row in rows:
        raw = json.loads(row["source_json"])
        if not isinstance(raw, dict):
            raise ValueError("企宽数据库原始明细格式无效")
        if not start <= datetime.fromisoformat(row["first_send_time"]).date().isoformat() <= end:
            raise ValueError("企宽数据库存在周期范围之外的工单")
        # 采集时已确认的兼容字段，保持原算数语义，不重新分类或去重。
        records.append({"part_number": row["part_number"], "source_row_number": row["source_row_number"],
                        "raw": raw, "CITY": row["city"], "CELL": row["cell"],
                        "OP_REMARK": row["op_remark"], "FIRST_LEVEL_PROBLEM": row["first_level_problem"]})
    return batch, records


def prepare_month_input(month, directory, *, batch_id=None):
    """数据库直接供数；另生成同批源清单，以兼容现有省市证据归档。"""
    from pathlib import Path
    import uuid
    from collector.orchestration.fetch_qikuan_acceptance import write_standard
    batch, records = load_month_batch(month, batch_id=batch_id)
    directory = Path(directory) / month / batch["batch_id"] / uuid.uuid4().hex
    directory.mkdir(parents=True)
    source = directory / "企宽全部受理明细_数据库快照.xlsx"
    write_standard(source, records)
    return source, batch, records
