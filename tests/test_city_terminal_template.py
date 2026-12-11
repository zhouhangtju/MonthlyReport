"""Regression coverage for city-only terminal page replacement, without database access."""

import copy
import importlib.util
import re
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / 'reporting/by-city/terminal_recovery_template_by_city.py'
SPEC = importlib.util.spec_from_file_location('city_terminal_template_test', MODULE_PATH)
city_terminal = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(city_terminal)
P = 'http://schemas.openxmlformats.org/presentationml/2006/main'
A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PKG = 'http://schemas.openxmlformats.org/package/2006/relationships'


def terminal_data():
    devices = ['ONU', 'FTTO', '摄像头', 'WIFI路由器', '专线卫士']
    def group(labels):
        return {'labels': labels, 'series': [
            {'name': device, 'values': [index + 1] * len(labels)}
            for index, device in enumerate(devices)]}
    return {
        'targetCity': '杭州', 'targetCityRate': .8, 'targetCityCompletedTotal': 80.0,
        'city': {'labels': ['杭州', '嘉兴'], 'expected': [100, 200], 'completed': [90, 180],
                 'rates': [.9, .9], 'expectedTotal': 300, 'completedTotal': 270,
                 'rate': .9, 'bottomRankNames': ['嘉兴', '杭州']},
        'topInstaller': {'labels': ['临平', '余杭'], 'expected': [10, 20], 'completed': [7, 16],
                         'rates': [.7, .8], 'bottomRankNames': ['临平', '余杭']},
        'topDevices': [{'name': 'ONU', 'value': 50}, {'name': 'FTTO', 'value': 20},
                       {'name': '摄像头', 'value': 10}],
        'business': group(['互联网专线', 'E企组网']),
        'cityDevices': group(['杭州', '嘉兴']),
        'installerDevices': group(['临平', '余杭']),
    }


def create_city_package(path, missing_slide=None):
    entries = {}
    slide_ids = ''.join(f'<p:sldId id="{255+i}" r:id="rId{i}"/>' for i in range(1, 16))
    entries['ppt/presentation.xml'] = (
        f'<p:presentation xmlns:p="{P}" xmlns:r="{R}"><p:sldIdLst>{slide_ids}'
        '</p:sldIdLst></p:presentation>').encode()
    relationships = ''.join(
        f'<Relationship Id="rId{i}" Type="{R}/slide" Target="slides/slide{i}.xml"/>'
        for i in range(1, 16))
    entries['ppt/_rels/presentation.xml.rels'] = (
        f'<Relationships xmlns="{PKG}">{relationships}</Relationships>').encode()
    entries['[Content_Types].xml'] = (
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>').encode()
    for i in range(1, 16):
        if i == missing_slide:
            continue
        label = '业务情况-集团撤退单' if i == 15 else f'原始第{i}页'
        entries[f'ppt/slides/slide{i}.xml'] = (
            f'<p:sld xmlns:p="{P}" xmlns:a="{A}"><p:cSld><p:spTree>'
            f'<p:sp><p:txBody><a:p><a:r><a:t>{label}</a:t></a:r></a:p>'
            '</p:txBody></p:sp></p:spTree></p:cSld></p:sld>').encode()
    with zipfile.ZipFile(path, 'w') as target:
        for name, payload in entries.items():
            target.writestr(name, payload)
    return entries


class CityTerminalTemplateTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / 'outputs')
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'city.pptx'

    def test_real_template_only_replaces_pages_twelve_and_thirteen(self):
        before = create_city_package(self.path)
        data = terminal_data()
        original_data = copy.deepcopy(data)
        city_terminal.replace_city_terminal_recovery_slides_from_template(self.path, data, '2026-09')
        self.assertEqual(data, original_data)
        with zipfile.ZipFile(self.path) as package:
            slides = {name for name in package.namelist()
                      if re.fullmatch(r'ppt/slides/slide\d+\.xml', name)}
            self.assertEqual(slides, {f'ppt/slides/slide{i}.xml' for i in range(1, 16)})
            for i in range(1, 16):
                name = f'ppt/slides/slide{i}.xml'
                if i not in (12, 13):
                    self.assertEqual(package.read(name), before[name], name)
            presentation = ET.fromstring(package.read('ppt/presentation.xml'))
            self.assertEqual(len(presentation.find(f'{{{P}}}sldIdLst')), 15)
            xml12 = ET.fromstring(package.read('ppt/slides/slide12.xml'))
            text12 = ''.join(node.text or '' for node in xml12.iter(f'{{{A}}}t'))
            self.assertIn('全省终端回收率90.00%', text12)
            self.assertIn('杭州终端回收率80.00%', text12)
            self.assertIn('临平、余杭', text12)
            xml13 = ET.fromstring(package.read('ppt/slides/slide13.xml'))
            text13 = ''.join(node.text or '' for node in xml13.iter(f'{{{A}}}t'))
            self.assertIn('9月杭州终端拆回设备80台', text13)
            self.assertNotIn('80.0', text13)
            chart = package.read('ppt/charts/terminal_chart1.xml').decode()
            self.assertIn('<c:v>杭州</c:v>', chart)
            self.assertIn('<c:v>180</c:v>', chart)
            # All imported resources have valid internal relationship targets.
            names = set(package.namelist())
            for name in names:
                if not name.endswith('.rels') or 'terminal_' not in name:
                    continue
                part_path = Path(name)
                parent = part_path.parent.parent
                part = (parent / part_path.name.removesuffix('.rels')).as_posix()
                for rel in ET.fromstring(package.read(name)):
                    if rel.get('TargetMode') != 'External':
                        target = city_terminal._resolve_relationship_target(part, rel.get('Target'))
                        self.assertIn(target, names, (name, target))

    def test_missing_target_page_fails_without_modifying_package(self):
        create_city_package(self.path, missing_slide=13)
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, '目标页面不存在'):
            city_terminal.replace_city_terminal_recovery_slides_from_template(self.path, terminal_data(), '2026-09')
        self.assertEqual(self.path.read_bytes(), before)

    def test_missing_template_fails_without_modifying_package(self):
        create_city_package(self.path)
        before = self.path.read_bytes()
        with self.assertRaises(FileNotFoundError):
            city_terminal.replace_city_terminal_recovery_slides_from_template(
                self.path, terminal_data(), '2026-09', Path(self.directory.name) / 'missing.pptx')
        self.assertEqual(self.path.read_bytes(), before)

    def test_city_entry_has_no_provincial_builder_dependency(self):
        source = (MODULE_PATH.parent / 'build_internet_line_ppt_by_city.py').read_text(encoding='utf-8')
        self.assertNotIn('from reporting.build_internet_line_ppt import', source)
        self.assertIn('replace_city_terminal_recovery_slides_from_template(', source)
        self.assertEqual(city_terminal.CITY_TERMINAL_SLIDES, (12, 13))


if __name__ == '__main__':
    unittest.main()
