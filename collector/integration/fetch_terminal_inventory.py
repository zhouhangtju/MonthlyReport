"""Collect terminal stock from one platform Excel export, then import its rows."""
import argparse
import calendar
import json
import sys
from time import perf_counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import requests
from collector.integration import integration_dismantle as common
from collector.integration.material_api import FIELDS, write_records
from storage.importer import iter_excel


# Exported stock columns map only to their corresponding API/database fields.
# UI sequence numbers are retained in the original workbook, not used as stock IDs.
EXPORT_COLUMNS = {
    '地市': 'regionName', '区县': 'countyName', '仓库名称': 'warehouseName',
    '项目编码': 'projectCode', '项目名称': 'projectName',
    '物料ID': 'materialsId', '物料名称': 'materialsName', '批次号': 'batchNo',
    '型号': 'model', '计量单位': 'measurementUnit', '厂家': 'manufacturer',
    '分类': 'classification', '单位转换(供应链入库)': 'unitConversionChain',
    '单价': 'unitPrice', '供应链物料编码': 'materialIdChain', '供应链单价': 'priceChain',
    '入库时间': 'gmtCreate',
    '新物资-无SN': 'newNosnNum', '新物资-正常SN': 'newSnNofaultNum',
    '新物资-故障SN': 'newSnFaultNum', '返修物资-无SN': 'repairNosnNum',
    '返修物资-正常SN': 'repairSnNofaultNum', '返修物资-故障SN': 'repairSnFaultNum',
    '回收物资-无SN': 'recoveryNosnNum', '回收物资-正常SN': 'recoverySnNofaultNum',
    '回收物资-故障SN': 'recoverySnFaultNum',
    '预占总数': 'freezeNum', '故障总数': 'faultNum',
    '可用总数': 'availableNum', '库存总数': 'allNum',
}
REQUIRED_EXPORT_COLUMNS = {'地市', '物料名称', '型号', '返修物资-正常SN', '回收物资-正常SN'}


def read_export(path):
    exported = list(iter_excel(path))
    if not exported:
        raise ValueError('库存平台导出没有有效数据，停止入库')
    headers = set(exported[0])
    missing = REQUIRED_EXPORT_COLUMNS - headers
    if missing:
        raise ValueError('库存平台导出缺少必要字段：' + '、'.join(sorted(missing)))
    rows = []
    for source in exported:
        row = {}
        for name, value in source.items():
            if name == '序号':
                continue
            target = EXPORT_COLUMNS.get(name, name)
            if target in row:
                raise ValueError(f'库存平台导出字段映射冲突：{target}')
            row[target] = value
        rows.append(row)
    available = set(rows[0])
    audit = {'source': 'count-all/export', 'export_columns': list(exported[0]),
             'mapped_columns': list(rows[0]), 'ignored_columns': sorted(headers & {'序号'}),
             'unavailable_api_fields': sorted(set(FIELDS['inventory']) - available)}
    return rows, audit

def collect(month, mode="both", output_dir=None):
    started = perf_counter()
    def progress(message):
        print(f'[库存采集 +{perf_counter() - started:.1f}s] {message}', file=sys.stderr, flush=True)
    period = datetime.strptime(month, "%Y-%m")
    if period.strftime("%Y-%m") != month: raise ValueError("Use YYYY-MM")
    start = month + "-01"
    end = month + f"-{calendar.monthrange(period.year, period.month)[1]:02d}"
    output_dir = Path(output_dir or Path(__file__).resolve().parents[2] / "data/raw/integration/terminal_inventory")
    filters = {"regionCode":"","countyCode":"","warehouseName":"","projectName":"",
               "classification":"终端","materialsId":"","materialsName":"","materialsKeys":[],
               "model":"","groupFields":["a.region_name","a.county_name","a.warehouse_name","a.project_name","a.batch_no"]}
    with common.download_directory(mode, output_dir) as target:
        target.mkdir(parents=True, exist_ok=True)
        captured = datetime.now(ZoneInfo("Asia/Shanghai"))
        stamp = captured.strftime("%Y%m%d_%H%M%S_%f")
        normalized = target / f"终端库存明细_{month}_{stamp}.xlsx"
        original = target / f"终端库存平台导出_{month}_{stamp}.xlsx"
        with requests.Session() as session:
            session.verify = False
            session.headers.update({"User-Agent":"Mozilla/5.0","Origin":common.CAS})
            progress('开始登录')
            session = common.login(session, common.DEFAULT_ACCOUNT, common.DEFAULT_PASSWORD)
            token = common.extract_token(session)
            progress('登录完成，开始请求平台Excel导出')
            response = session.post(common.BASE + "/api/materials/materialsmng/materials-warehouse-storage/count-all/export",
                                    json=filters, headers=common.export_headers(token), timeout=180, verify=False)
            response.raise_for_status()
            original.write_bytes(response.content)
            progress(f'下载完成，{len(response.content):,}字节；开始解析Excel')
            rows, field_audit = read_export(original)
            progress(f'解析完成，共{len(rows):,}条；开始流式生成入库文件')
            write_records(normalized, rows, "inventory",
                          progress=lambda done, total: progress(f'写表进度 {done:,}/{total:,}'))
            progress('入库文件已保存')
        progress('开始导入及保存明细快照' if mode != 'file' else '开始整理文件输出')
        result = common.finish_exports({"integration_terminal_inventory":normalized}, start, end, mode, None)
        progress('明细处理完成')
        result.update(captured_at=captured.isoformat(), filters=filters,
                      record_count=len(rows), field_audit=field_audit)
        if mode != "file":
            from storage.terminal_recovery import save_source
            etl = result["etl"]["integration_terminal_inventory"]
            # Same ETL batch, separate source artifact; no second import of exported rows.
            progress('开始保存平台原始Excel快照')
            result["platform_export_snapshot"] = save_source(None, "integration_terminal_inventory_export",
                                                              original, start, end, etl["run_id"])
        if mode != "database":
            result["platform_export"] = str(original)
            (target / f"采集记录_{month}_{stamp}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        result['elapsed_seconds'] = round(perf_counter() - started, 3)
        progress('全部完成')
        return result

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", default=datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m"))
    parser.add_argument("--mode", choices=["file","database","both"], default="both")
    parser.add_argument("--output-dir", type=Path)
    print(json.dumps(collect(**vars(parser.parse_args())), ensure_ascii=False, indent=2))
if __name__ == "__main__": main()
