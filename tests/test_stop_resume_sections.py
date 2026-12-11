import unittest
from reporting.build_internet_line_ppt import SECTION_SLIDE_MAP


class StopResumeSectionTests(unittest.TestCase):
    def test_stop_resume_pages_are_in_automation_not_terminal(self):
        self.assertEqual(SECTION_SLIDE_MAP['专线自动情况'], [1, 2, *range(12, 26)])
        self.assertEqual(SECTION_SLIDE_MAP['终端回收情况'], [1, 2, 27, 28, 29, 30, 31, 32])
        self.assertEqual(SECTION_SLIDE_MAP['业务支撑情况'], [1, 2, 34, 35, 36])
        self.assertTrue(set(SECTION_SLIDE_MAP['售后投诉处理情况']).issubset(SECTION_SLIDE_MAP['业务支撑情况']))
        self.assertTrue({24, 25}.isdisjoint(SECTION_SLIDE_MAP['终端回收情况']))


if __name__ == '__main__':
    unittest.main()
