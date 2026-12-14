#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""표 삽입 검증 — 원고의 '표 : 제목' 과 '|' 행이 실제 표가 되는지 본다."""

import os
import sys
import zipfile
import unittest

import _forms
import tempfile
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from core.unified_hwpx_builder import UnifiedHwpxBuilder      # noqa: E402
from core import table_builder                                # noqa: E402

HP_NS = "http://www.hancom.co.kr/hwpml/2011/paragraph"
TEMPLATE = _forms.cover_form()      # 절마다 표제부를 다는 양식 (없으면 건너뜀)

MANUSCRIPT = """제목 : 표 시험
소속 : ○○기관

□ 표가 들어가는지 본다
 ㅇ 아래에 표를 하나 넣는다
표 : < 시험용 표 >
| 구분 | 주요 내용 | 기간 |
| 1단계 | 큐브위성 본체와 탑재체를 설계하고 시제품을 만든다 | 1년차 |
| 2단계 | 지상 관제 소프트웨어를 붙여 통합 시험을 한다 | 2년차 |
 ㅇ 표 뒤에도 본문이 이어진다
"""


class TestColumnWidths(unittest.TestCase):
    def test_sums_to_total(self):
        rows = [["구분", "내용", "기간"], ["가", "나" * 40, "다"]]
        self.assertEqual(sum(table_builder.column_widths(rows, 47622)), 47622)

    def test_short_column_gets_what_it_needs(self):
        """'구분' 같은 짧은 열은 한 줄에 들어갈 만큼은 받아야 한다."""
        rows = [["구분", "주요 내용"], ["1단계", "긴 설명이 " * 20]]
        w = table_builder.column_widths(rows, 47622)
        self.assertGreaterEqual((w[0] - 1020) / 600, 4)      # '1단계' = 6칸 중 4칸 이상
        self.assertGreater(w[1], w[0])                        # 설명 열이 더 넓다

    def test_even_table_is_not_lopsided(self):
        """열마다 필요량이 비슷하면 한 열만 휑하게 넓어지지 않는다."""
        rows = [["구분", "1년차", "2년차", "3년차"], ["예산", "120", "180", "150"]]
        w = table_builder.column_widths(rows, 47622)
        self.assertLess(max(w) / min(w), 3.0)


class TestFigureScale(unittest.TestCase):
    """원고에서 그림 크기를 지정할 수 있어야 한다(AGENTS.md 10-5).

    그림이 조금만 낮아지면 뒤따르는 표가 같은 쪽에 들어오는 자리가 있다.
    그때마다 그림 파일을 다시 만들지 않도록 원고에서 배율을 준다.
    """

    def _parse(self, line):
        import tempfile
        d = tempfile.mkdtemp()
        src = os.path.join(d, "원고.txt")
        with open(src, "w", encoding="utf-8") as f:
            f.write("제목 : 배율 시험\n\n□ 하나\n" + line + "\n")
        b = UnifiedHwpxBuilder(TEMPLATE, data_path=src)
        _, sections = b.parse_data()
        return next(i for s in sections for i in s["items"] if i["level"] == "image")

    def test_default_is_full_size(self):
        self.assertEqual(self._parse("그림 : 없는파일.png")["scale"], 1.0)

    def test_percent_form(self):
        self.assertAlmostEqual(self._parse("그림 : a.png | 80%")["scale"], 0.8)

    def test_ratio_form(self):
        self.assertAlmostEqual(self._parse("그림 : a.png | 0.6")["scale"], 0.6)

    def test_path_survives(self):
        self.assertEqual(self._parse("그림 : 그림/a.png | 70%")["path"], "그림/a.png")

    def test_out_of_range_is_ignored(self):
        """배율이 터무니없으면 무시하고 원래 크기로 둔다."""
        self.assertEqual(self._parse("그림 : a.png | 500%")["scale"], 1.0)
        self.assertEqual(self._parse("그림 : a.png | 5%")["scale"], 1.0)


class TestTableInDocument(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not TEMPLATE or not os.path.exists(TEMPLATE):
            raise unittest.SkipTest("절마다 표제부를 다는 양식이 등록돼 있지 않습니다")
        cls.tmp = tempfile.mkdtemp()
        src = os.path.join(cls.tmp, "원고.txt")
        with open(src, "w", encoding="utf-8") as f:
            f.write(MANUSCRIPT)
        cls.out = os.path.join(cls.tmp, "표시험.hwpx")
        UnifiedHwpxBuilder(TEMPLATE, data_path=src, output_path=cls.out).build()
        with zipfile.ZipFile(cls.out) as z:
            cls.body = ET.fromstring(z.read("Contents/section1.xml"))

    def _made_table(self):
        for tbl in self.body.iter(f"{{{HP_NS}}}tbl"):
            texts = [t.text or "" for t in tbl.iter(f"{{{HP_NS}}}t")]
            if "구분" in texts:
                return tbl
        return None

    def test_table_exists(self):
        self.assertIsNotNone(self._made_table(), "원고의 표가 문서에 들어가지 않았습니다")

    def test_shape_matches_manuscript(self):
        tbl = self._made_table()
        self.assertEqual(tbl.attrib["rowCnt"], "3")
        self.assertEqual(tbl.attrib["colCnt"], "3")

    def test_cell_addresses_are_renumbered(self):
        """행·열 번호를 다시 매기지 않으면 아래한글이 표를 열지 못한다."""
        tbl = self._made_table()
        for r, tr in enumerate(tbl.findall(f"{{{HP_NS}}}tr")):
            for c, tc in enumerate(tr.findall(f"{{{HP_NS}}}tc")):
                addr = tc.find(f"{{{HP_NS}}}cellAddr")
                self.assertEqual((addr.attrib["rowAddr"], addr.attrib["colAddr"]),
                                 (str(r), str(c)))

    def test_widths_fill_the_table(self):
        tbl = self._made_table()
        total = int(tbl.find(f"{{{HP_NS}}}sz").attrib["width"])
        first = tbl.find(f"{{{HP_NS}}}tr")
        got = sum(int(tc.find(f"{{{HP_NS}}}cellSz").attrib["width"])
                  for tc in first.findall(f"{{{HP_NS}}}tc"))
        self.assertEqual(got, total)

    def test_caption_precedes_the_table(self):
        """표 제목은 표 바로 위에 있어야 한다(docs/표_서식_규칙.md)."""
        kids = list(self.body)
        tbl_at = next(i for i, k in enumerate(kids)
                      if any("구분" == (t.text or "") for t in k.iter(f"{{{HP_NS}}}t")))
        prev = "".join(t.text or "" for t in kids[tbl_at - 1].iter(f"{{{HP_NS}}}t"))
        self.assertIn("시험용 표", prev)

    def test_body_after_table_survives(self):
        texts = "".join(t.text or "" for t in self.body.iter(f"{{{HP_NS}}}t"))
        self.assertIn("표 뒤에도 본문이 이어진다", texts)


if __name__ == "__main__":
    unittest.main()
