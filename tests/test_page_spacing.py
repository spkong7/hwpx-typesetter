#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""문단 사이 간격이 빈 문단이 아니라 아래 여백으로 나는지 확인한다.

빈 문단으로 간격을 내면 그 문단이 쪽 끝에 걸릴 때 다음 쪽 맨 위로 넘어가
쪽이 빈 줄로 시작한다. 한 자리를 지우면 뒤쪽 쪽 나눔이 밀려 다른 자리에
같은 일이 생기므로, 자리를 지우는 방식으로는 끝나지 않는다(AGENTS.md 10-1).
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
HH_NS = "http://www.hancom.co.kr/hwpml/2011/head"
HC_NS = "http://www.hancom.co.kr/hwpml/2011/core"
TEMPLATE = _forms.cover_form()      # 절마다 표제부를 다는 양식 (없으면 건너뜀)

MANUSCRIPT = """제목 : 간격 시험
소속 : ○○기관

□ 첫째 묶음
 ㅇ 첫째 묶음의 내용 한 줄
 ㅇ 첫째 묶음의 내용 두 줄

□ 둘째 묶음
 ㅇ 둘째 묶음의 내용 한 줄
표 : < 시험표 >
| 구분 | 내용 |
| 가 | 나 |
 ㅇ 표 뒤의 내용

□ 셋째 묶음
 ㅇ 셋째 묶음의 내용 한 줄
"""


class TestParagraphGap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not TEMPLATE or not os.path.exists(TEMPLATE):
            raise unittest.SkipTest("절마다 표제부를 다는 양식이 등록돼 있지 않습니다")
        cls.tmp = tempfile.mkdtemp()
        src = os.path.join(cls.tmp, "원고.txt")
        with open(src, "w", encoding="utf-8") as f:
            f.write(MANUSCRIPT)
        out = os.path.join(cls.tmp, "간격.hwpx")
        UnifiedHwpxBuilder(TEMPLATE, data_path=src, output_path=out).build()
        with zipfile.ZipFile(out) as z:
            cls.body = ET.fromstring(z.read("Contents/section1.xml"))
            cls.hdr = ET.fromstring(z.read("Contents/header.xml"))

    def _gap_styles(self):
        """아래 여백이 0이 아닌 문단서식 번호."""
        out = {}
        for pp in self.hdr.findall(f".//{{{HH_NS}}}paraPr"):
            for case in pp.findall(f".//{{{HP_NS}}}case"):
                for m in case.findall(f"{{{HH_NS}}}margin"):
                    el = m.find(f"{{{HC_NS}}}next")
                    if el is not None and el.attrib.get("value", "0") != "0":
                        out[pp.attrib["id"]] = int(el.attrib["value"])
        return out

    def test_no_empty_paragraphs_for_spacing(self):
        """간격 때문에 넣은 빈 문단이 남아 있으면 안 된다."""
        empty = [p for p in self.body.findall(f"{{{HP_NS}}}p")
                 if not "".join(t.text or "" for t in p.iter(f"{{{HP_NS}}}t")).strip()
                 and p.find(f".//{{{HP_NS}}}pic") is None
                 and p.find(f".//{{{HP_NS}}}tbl") is None]
        self.assertLessEqual(len(empty), 1, "간격용 빈 문단이 남아 있습니다")

    def test_gap_styles_exist_and_are_used(self):
        gaps = self._gap_styles()
        self.assertTrue(gaps, "아래 여백을 가진 문단서식이 없습니다")
        used = {p.attrib.get("paraPrIDRef") for p in self.body.findall(f"{{{HP_NS}}}p")}
        self.assertTrue(used & set(gaps), "아래 여백 서식이 본문에 쓰이지 않았습니다")

    def test_gap_is_a_small_default_not_a_whole_line(self):
        """묶음 사이는 6pt 가 기본이다.

        빈 줄 하나(28.5pt)를 그대로 옮겨 놓았더니 손으로 고칠 때 문단마다
        문단 모양을 열어 지워야 했고, 제 나름의 6pt 를 정해 둔 양식의 값까지
        덮었다. 양식이 말해 주지 않을 때만 쓰는 기본값으로 낮췄다.
        """
        for value in self._gap_styles().values():
            self.assertLessEqual(value, 1200, "빈 줄 하나만큼 벌어져 있습니다")
            self.assertGreater(value, 0)

    def test_gap_style_keeps_the_indent_of_its_base(self):
        """여백 복제본도 원본과 같은 열에 서야 한다.

        복제는 내어쓰기 패치보다 먼저 일어난다. 복제본을 패치 대상에 넣지
        않으면 그 문단만 양식의 옛 여백을 지녀, 묶음의 마지막 중항목이 한 칸
        왼쪽으로 밀리고 다음 줄도 어긋난다(실제로 그랬다).
        """
        def margins(pid):
            pp = next(p for p in self.hdr.findall(f".//{{{HH_NS}}}paraPr")
                      if p.attrib.get("id") == pid)
            for case in pp.findall(f".//{{{HP_NS}}}case"):
                for m in case.findall(f"{{{HH_NS}}}margin"):
                    return tuple((m.find(f"{{{HC_NS}}}{t}").attrib.get("value")
                                  if m.find(f"{{{HC_NS}}}{t}") is not None else None)
                                 for t in ("left", "intent"))
            return (None, None)

        # 본문에 쓰인 (여백 있는 서식, 여백 없는 서식) 짝을 글머리로 묶는다.
        by_bullet = {}
        for para in self.body.findall(f"{{{HP_NS}}}p"):
            text = "".join(t.text or "" for t in para.iter(f"{{{HP_NS}}}t")).strip()
            if text[:1] in ("□", "ㅇ", "-", "*") and text[:1]:
                by_bullet.setdefault(text[:1], set()).add(para.attrib.get("paraPrIDRef"))

        for bullet, ids in by_bullet.items():
            seen = {margins(pid) for pid in ids if pid}
            self.assertEqual(len(seen), 1,
                             f"'{bullet}' 문단이 서로 다른 여백을 쓰고 있습니다: {seen}")

    def test_heading_and_caption_keep_with_next(self):
        """대제목과 표 제목은 쪽 끝에 홀로 남으면 안 된다(AGENTS.md 10-4).

        아래한글 문단모양의 "다음 문단과 함께"를 켜서, 둘이 들어갈 자리가
        없으면 앞의 것까지 다음 쪽으로 넘어가게 한다.
        """
        keep = {pp.attrib["id"] for pp in self.hdr.findall(f".//{{{HH_NS}}}paraPr")
                if (pp.find(f"{{{HH_NS}}}breakSetting") is not None
                    and pp.find(f"{{{HH_NS}}}breakSetting")
                          .attrib.get("keepWithNext") == "1")}
        checked = 0
        for para in self.body.findall(f"{{{HP_NS}}}p"):
            text = "".join(t.text or "" for t in para.iter(f"{{{HP_NS}}}t")).strip()
            is_heading = text.startswith("□")
            is_caption = text.startswith("<") and text.endswith(">")
            if not (is_heading or is_caption):
                continue
            checked += 1
            self.assertIn(para.attrib.get("paraPrIDRef"), keep,
                          f"다음 문단과 붙어 있지 않습니다: {text[:30]}")
        self.assertGreaterEqual(checked, 4, "확인할 제목이 모자랍니다")

    def test_default_branch_is_double(self):
        """양식은 case/default 에 같은 여백을 1:2 로 적는다."""
        for pid in self._gap_styles():
            pp = next(p for p in self.hdr.findall(f".//{{{HH_NS}}}paraPr")
                      if p.attrib.get("id") == pid)
            vals = {}
            for branch in ("case", "default"):
                for el in pp.findall(f".//{{{HP_NS}}}{branch}"):
                    for m in el.findall(f"{{{HH_NS}}}margin"):
                        nx = m.find(f"{{{HC_NS}}}next")
                        if nx is not None:
                            vals[branch] = int(nx.attrib["value"])
            if "case" in vals and "default" in vals:
                self.assertEqual(vals["default"], vals["case"] * 2)


if __name__ == "__main__":
    unittest.main()
