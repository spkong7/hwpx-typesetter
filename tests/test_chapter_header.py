#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""절마다 상단 표제부를 다는지 확인한다(AGENTS.md 10-3).

표지의 제목은 보고서 제목이고, 본문에서는 그 제목을 되풀이하지 않는다.
절마다 쪽을 새로 열고 그 쪽 표제부에 절 이름을 단다.
"""

import os
import sys
import zipfile
import unittest

import _forms
import tempfile
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from core.unified_hwpx_builder import UnifiedHwpxBuilder      # noqa: E402

HP_NS = "http://www.hancom.co.kr/hwpml/2011/paragraph"
TEMPLATE = _forms.cover_form()      # 절마다 표제부를 다는 양식 (없으면 건너뜀)
DOC_TITLE = "시험 보고서 제목"

MANUSCRIPT = f"""제목 : {DOC_TITLE}
소속 : ○○기관

절 : 추진 배경

□ 배경 하나
 ㅇ 배경의 내용 한 줄

절 : 국내외 현황

□ 현황 하나
 ㅇ 현황의 내용 한 줄

절 : 향후 조치

□ 조치 하나
 ㅇ 조치의 내용 한 줄
"""


class TestHeaderPlaceholder(unittest.TestCase):
    """표제부 안내어 채우기.

    양식의 "(소속 , 연락처)" 는 무엇을 적으라는 안내다. 하나만 채우고
    나머지를 그대로 두면 "연락처" 라는 안내어가 문서에 찍힌 채로 나간다.
    """

    def _fill(self, meta, text="(소속 , 연락처)"):
        b = UnifiedHwpxBuilder(TEMPLATE)
        b.meta = meta
        return b._fill_placeholder(text)

    def test_one_value_removes_the_other_guide_word(self):
        self.assertEqual(self._fill({"소속": "정책기획단"}), "(정책기획단)")

    def test_both_values_keep_the_separator(self):
        self.assertEqual(self._fill({"소속": "진흥원", "연락처": "010-0000-0000"}),
                         "(진흥원 , 010-0000-0000)")

    def test_no_value_leaves_the_guide_alone(self):
        """아무것도 없으면 손대지 않는다. 지우면 무엇을 채울지 알 수 없다."""
        self.assertIsNone(self._fill({}))

    def test_leftover_dash_is_cleared(self):
        """안내어가 빠지고 이음표만 남으면 통째로 비운다."""
        self.assertEqual(self._fill({"소속": "행안부"}, " -  소제목"), "")

    def test_subtitle_fills_its_slot(self):
        self.assertEqual(self._fill({"소제목": "부제입니다"}, " -  소제목"),
                         "- 부제입니다")

    def test_longer_key_wins(self):
        """'소제목' 이 '제목' 보다 먼저 걸려야 글자가 깨지지 않는다."""
        self.assertEqual(self._fill({"소제목": "부제"}, "소제목"), "부제")


class TestDashedSubtitle(unittest.TestCase):
    """'-' 로 시작하는 표제부 줄에 내어쓰기가 걸리는지(AGENTS.md 10-8)."""

    @classmethod
    def setUpClass(cls):
        form = _forms.bullet_form()      # 글머리표 양식 (없으면 건너뜀)
        if not form or not os.path.exists(form):
            raise unittest.SkipTest("글머리표 양식이 등록돼 있지 않습니다")
        cls.tmp = tempfile.mkdtemp()
        src = os.path.join(cls.tmp, "원고.txt")
        with open(src, "w", encoding="utf-8") as f:
            f.write("제목 : 시험 보고서\n소제목 : "
                    + "부제가 길어서 접히는 경우 " * 4
                    + "\n소속 : ○○기관\n\n□ 하나\n ㅇ 내용 한 줄\n")
        out = os.path.join(cls.tmp, "부제.hwpx")
        UnifiedHwpxBuilder(form, data_path=src, output_path=out).build()
        with zipfile.ZipFile(out) as z:
            cls.body = ET.fromstring(z.read("Contents/section0.xml"))
            cls.hdr = ET.fromstring(z.read("Contents/header.xml"))

    def _intent(self, para_pr_id):
        HH = "http://www.hancom.co.kr/hwpml/2011/head"
        HC = "http://www.hancom.co.kr/hwpml/2011/core"
        for pp in self.hdr.findall(f".//{{{HH}}}paraPr"):
            if pp.attrib.get("id") != para_pr_id:
                continue
            for case in pp.findall(f".//{{{HP_NS}}}case"):
                for m in case.findall(f"{{{HH}}}margin"):
                    el = m.find(f"{{{HC}}}intent")
                    if el is not None:
                        return int(el.attrib.get("value", "0"))
        return 0

    def _dashed(self):
        for tc in self.body.iter(f"{{{HP_NS}}}tc"):
            for p in tc.iter(f"{{{HP_NS}}}p"):
                text = "".join(t.text or "" for t in p.iter(f"{{{HP_NS}}}t"))
                if text.strip().startswith("-") and "부제" in text:
                    return p
        return None

    def test_subtitle_line_exists(self):
        self.assertIsNotNone(self._dashed(), "소제목 줄을 찾지 못했습니다")

    def test_subtitle_hangs(self):
        """접힌 줄이 '-' 다음 글자에 맞도록 intent 가 음수여야 한다."""
        para = self._dashed()
        self.assertLess(self._intent(para.attrib["paraPrIDRef"]), 0)

    def test_body_dash_items_are_untouched(self):
        """본문 소항목은 제 내어쓰기를 그대로 지녀야 한다."""
        cell_paras = {id(p) for tc in self.body.iter(f"{{{HP_NS}}}tc")
                      for p in tc.iter(f"{{{HP_NS}}}p")}
        for p in self.body.iter(f"{{{HP_NS}}}p"):
            # 표를 품은 문단은 그 표 안의 글까지 함께 딸려 나오므로 건너뛴다.
            if id(p) in cell_paras or p.find(f".//{{{HP_NS}}}tbl") is not None:
                continue
            text = "".join(t.text or "" for t in p.iter(f"{{{HP_NS}}}t"))
            self.assertNotIn("부제", text, "소제목이 본문으로 새어 나왔습니다")


class TestChapterHeader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not TEMPLATE or not os.path.exists(TEMPLATE):
            raise unittest.SkipTest("절마다 표제부를 다는 양식이 등록돼 있지 않습니다")
        cls.tmp = tempfile.mkdtemp()
        src = os.path.join(cls.tmp, "원고.txt")
        with open(src, "w", encoding="utf-8") as f:
            f.write(MANUSCRIPT)
        out = os.path.join(cls.tmp, "절표제부.hwpx")
        UnifiedHwpxBuilder(TEMPLATE, data_path=src, output_path=out).build()
        with zipfile.ZipFile(out) as z:
            cls.cover = ET.fromstring(z.read("Contents/section0.xml"))
            cls.body = ET.fromstring(z.read("Contents/section1.xml"))

    @staticmethod
    def _text(node):
        return "".join(t.text or "" for t in node.iter(f"{{{HP_NS}}}t"))

    def _bands(self):
        """제목 띠(표가 든 문단)들."""
        return [ch for ch in self.body
                if ch.find(f".//{{{HP_NS}}}tbl") is not None]

    def test_label_numbering(self):
        self.assertEqual(UnifiedHwpxBuilder.chapter_label(1, "추진 배경"), "1. 추진 배경")
        # 절 이름이 이미 순서를 달고 있으면 덧붙이지 않는다. 원고에서 옮겨 온
        # 이름에 또 붙이면 "Ⅳ. 4. 인공위성 제작" 같은 겹번호가 된다.
        for 이름 in ("4. 인공위성 제작", "8-1. 지자체 실증", "Ⅱ. 옛 표기",
                     "제3장 어쩌고", "가. 항목"):
            self.assertEqual(UnifiedHwpxBuilder.chapter_label(9, 이름), 이름,
                             "이미 번호가 붙은 '%s' 에 또 붙였습니다" % 이름)
        # 숫자로 시작해도 순서가 아닌 것에는 붙인다.
        self.assertEqual(UnifiedHwpxBuilder.chapter_label(6, "10년 계획"),
                         "6. 10년 계획")
        self.assertEqual(UnifiedHwpxBuilder.chapter_label(6, "향후 조치"), "6. 향후 조치")

    def test_one_band_per_chapter(self):
        labels = [self._text(b) for b in self._bands()]
        self.assertEqual(labels, ["1. 추진 배경", "2. 국내외 현황", "3. 향후 조치"])

    def test_report_title_stays_on_the_cover(self):
        self.assertIn(DOC_TITLE, self._text(self.cover))
        self.assertNotIn(DOC_TITLE, self._text(self.body),
                         "본문이 보고서 제목을 되풀이하고 있습니다")

    def test_every_chapter_but_the_first_breaks_the_page(self):
        breaks = [b.attrib.get("pageBreak") for b in self._bands()]
        self.assertEqual(breaks, ["0", "1", "1"])

    def test_contact_line_only_once(self):
        """소속·연락처는 문서 전체에 걸리는 줄이라 첫 절에만 둔다."""
        count = sum(1 for ch in self.body if "○○기관" in self._text(ch))
        self.assertEqual(count, 1)

    def test_no_number_box_when_bands_are_used(self):
        """절 이름이 표제부에 있으므로 번호 박스를 또 찍지 않는다."""
        for ch in self.body:
            text = self._text(ch)
            if ch.find(f".//{{{HP_NS}}}tbl") is not None:
                continue
            self.assertNotIn("추진 배경", text.replace("□", ""))


if __name__ == "__main__":
    unittest.main()
