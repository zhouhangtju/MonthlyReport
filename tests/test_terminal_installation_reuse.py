import importlib.util
import os
from pathlib import Path
import unittest

os.environ['OPENPYXL_LXML'] = 'False'
ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('installation_reuse', ROOT / 'metrics/terminal_installation_reuse/terminal_installation_reuse.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class InstallationReuseTests(unittest.TestCase):
    def inputs(self):
        return [
            (['工单号', '业务类型'], [['1', '互联网专线'], ['1', '互联网专线'], ['2', '行业视频-小微版'], ['3', '行业视频行业版平台基础'], ['4', '未知业务']]),
            (['工单号', '服务类别'], [['5', 'E企组网'], ['6', '其他服务']]),
            (['关联单据号', '物料名称', '地市', '区县', *m.QUANTITIES, '确认时间'],
             [['1', ' 终端 ', '甲市', '同名区', 2, 1, 3, '2026-10-11'],
              ['1', '终端', '甲市', '同名区', 4, None, 2, '2026-09-01'],
              ['不存在', '终端', '乙市', '同名区', 1, 2, 3, '2026-09-02'],
              ['5', '未匹配物料', '甲市', '同名区', 99, 99, 99, '2026-09-03']]),
            (['物料名称', '划分类型'], [['终端', '路由器'], ['终端', '其他']]),
            (['物料名称', '分类'], [['终端', '设备']]),
        ]

    def test_rules_no_join_multiplication_and_cross_month_retained(self):
        sheets, audit = m.calculate(*self.inputs())
        self.assertEqual(len(sheets[0][1]), 4)
        self.assertEqual(sheets[0][1][-1], ['5', 'E企组网', '服务类'])
        self.assertEqual(len(sheets[2][1]), 2)
        self.assertTrue(all(r[-2] for r in sheets[2][1]))
        self.assertEqual(audit['unmatched_order_rows'], 1)
        self.assertEqual(sheets[1][1][0][-3:], ['终端', '路由器', '设备'])
        self.assertEqual(audit['matched_totals'], dict(zip(m.QUANTITIES, [6, 1, 5])))
        self.assertEqual(audit['matched_totals'], audit['city_totals'])
        self.assertEqual(audit['matched_totals'], audit['county_totals'])
        self.assertEqual(len([r for r in sheets[3][1] if r[0] == '区县']), 1)

    def test_conflicting_order_fails(self):
        args = self.inputs(); args[1][1].append(['1', 'E企组网'])
        with self.assertRaisesRegex(ValueError, '工单号业务类别冲突'):
            m.calculate(*args)

    def test_api_sn_fields_and_legacy_not_used(self):
        args = self.inputs()
        args[2] = (['关联单据号', '物料名称', '地市', '区县', *m.API_QUANTITIES, '回收物资数量'],
                   [['1', '终端', '甲', '乙', 1, 2, 3, 999]])
        _, audit = m.calculate(*args)
        self.assertEqual(list(audit['matched_totals'].values()), [1, 2, 3])
        args[2] = (['关联单据号', '物料名称', '地市', '区县', '回收物资数量'], [])
        with self.assertRaisesRegex(ValueError, '不能使用旧版'):
            m.calculate(*args)

    def test_invalid_quantity_and_all_categories(self):
        args = self.inputs(); args[2][1][0][4] = '非数字'
        with self.assertRaisesRegex(ValueError, '第 2 行'):
            m.calculate(*args)
        args = self.inputs()
        args[0] = (['工单号', '业务类型'], [[str(i), k] for i, k in enumerate(m.CATEGORIES)])
        args[1] = (['工单号', '服务类别'], [['service-1', 'E企组网']])
        sheets, _ = m.calculate(*args)
        self.assertEqual([r[2] for r in sheets[0][1][:-1]], list(m.CATEGORIES.values()))


if __name__ == '__main__':
    unittest.main()
