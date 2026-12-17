import json
import runpy
import sys
from unittest.mock import MagicMock
from types import SimpleNamespace
import pytest
from metrics.terminal_reuse import terminal_reuse_metrics as m


def records(values):
    return [dict(row_data=json.dumps(v)) for v in values]


def test_monthly(monkeypatch):
    c = MagicMock()
    monkeypatch.setattr(m, 'connect', lambda: c)
    db = c.__enter__.return_value
    cursor = db.execute.return_value
    ih = ['地市','标准区县','物料名称匹配','关联单据号匹配','型号匹配','业务类别',
          '新物资数量有SN','返修物资数量有SN','回收物资数量有SN']
    vh = {'物料仓库库存统计':['地市','区县','可利旧数量','不可利旧设备型号']}
    vh['sheet1'] = vh['sheet2'] = ['地市','物料分类','可利旧数量']
    city, _, county = sorted(m.load_mapping(m.ROOT/'metrics/terminal_recovery/区县信息汇总.xlsx').entries)[0]
    stock = [dict(sheet_name=name, row_data=json.dumps([city]+values)) for name,values in [
        ('物料仓库库存统计',[county,4,None]), ('物料仓库库存统计',[county,8,'禁用型号']),
        ('物料仓库库存统计',['',2,None]), ('sheet1',['ONU',14]), ('sheet2',['ONU',8])]]
    def calc():
        cursor.fetchone.side_effect = [
            dict(metric_run_id='i',sheet_headers=json.dumps({'匹配':ih})),
            dict(report_month='2026-11',sheet_headers=json.dumps(vh))]
        cursor.fetchall.side_effect = [records([[city,county,1,1,'ONU','互联网专线',7,1,2],
                                                 [city,county,1,1,'摄像头','其他',0,2,0]]),stock]
        return m.calculate('2026-11','stock')
    r=calc()
    r['metric_run_id']='test'
    m.save(r,'now')
    saved=db.executemany.call_args.args[1]
    def find(code,level,**filters):
        return [v[-3:] for v in saved if v[1:3]==(code,level)
                and filters.items() <= json.loads(v[3]).items()]
    assert find('overall_utilization','province')==[(5,6,5/6)]
    assert find('overall_utilization','county',city=city,county=county)==[(5,4,1.25)]
    assert find('overall_utilization','county',city=city,county='未匹配区县')==[(0,2,0)]
    assert find('onu_business_consumption','province',business='互联网专线')==[(3,10,.3)]
    assert find('onu_business_consumption','city',business='视频监控')==[(0,0,None)]*11
    assert len(find('onu_consumption','city'))==11
    assert find('device_consumption','city',device='摄像头',city=city,business='全部业务')==[(2,2,1)]
    assert find('device_consumption','province',device='摄像头',business='视频监控')==[(0,0,None)]
    stock.pop()
    with pytest.raises(ValueError,match='不一致'):
        calc()


def test_cumulative(tmp_path,monkeypatch):
    import storage.database
    db=MagicMock()
    monkeypatch.setattr(storage.database,'connect',lambda:db)
    conn=db.__enter__.return_value
    cursor=conn.execute.return_value
    fields=['统计层级','地市','区县','新物资数量有SN','返修物资数量有SN','回收物资数量有SN']
    cursor.fetchone.side_effect=[dict(metric_run_id='i'),dict(metric_run_id='r'),dict(sheet_headers=json.dumps({'sheet5':fields}))]
    cursor.fetchall.side_effect=[records([['地市','杭州','',3,1,0],['地市','宁波','',1,1,0]]),[],[],[]]
    sheet=SimpleNamespace(cell_value=lambda i,j:'杭州' if j==0 else 0)
    monkeypatch.setitem(sys.modules,'xlrd',SimpleNamespace(open_workbook=lambda _:SimpleNamespace(sheet_by_name=lambda _:sheet)))
    monkeypatch.setattr(sys,'argv',['test','--month','2026-11','--output-dir',str(tmp_path)])
    runpy.run_path(str(m.Path(m.__file__).with_name('recalculate_cumulative.py')))
    rows=[call.args[1] for call in conn.execute.call_args_list if 'INSERT INTO result_terminal_reuse' in call.args[0]]
    assert [r[-3:] for r in rows if r[2]=='province']==[(2,6,2/6),(2,0,None)]
