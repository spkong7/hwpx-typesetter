#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""표의 본을 양식에서 제대로 고르는지 확인한다(AGENTS.md 10-7).

열 수만 보고 고르면 **절 번호 상자**(1행 3열)가 뽑힌다. 실제로 그랬고,
그 상자의 테두리서식은 네 변이 모두 NONE 이라 표에 선이 하나도 그려지지
않았다. 번호가 든 칸만 어두워 그 칸의 글자도 묻혔다.
"""

import os
import re
import sys
import glob
import zipfile
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from core import table_builder as T                            # noqa: E402

HP_NS = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HH_NS = "http://www.hancom.co.kr/hwpml/2011/head"


def load(path):
    with zipfile.ZipFile(path) as z:
        hdr = ET.fromstring(z.read("Contents/header.xml"))
        roots = [ET.fromstring(z.read(n)) for n in sorted(z.namelist())
                 if re.match(r"Contents/section\d+\.xml$", n)]
    return hdr, roots


def face_colors(hdr, fill_id):
    """그 테두리서식의 바탕색(있으면)."""
    for bf in hdr.findall(f".//{{{HH_NS}}}borderFill"):
        if bf.attrib.get("id") == str(fill_id):
            return re.findall(r'faceColor="([^"]+)"', ET.tostring(bf, encoding="unicode"))
    return []


class TestPrototypeChoice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.forms = sorted(glob.glob("templates/*.hwpx"))
        if not cls.forms:
            raise unittest.SkipTest("등록된 양식이 없습니다")

    def test_every_form_yields_a_table(self):
        """양식에 쓸 만한 표가 없으면 다른 양식에서 빌려 와야 한다.

        등록된 양식 **전부**에 표가 없으면 빌려 올 곳도 없다. 그때는 표를
        넣을 수 없는 것이 정상이므로(빌더가 그렇게 알린다) 건너뛴다. 표를
        가진 양식이 하나라도 있으면, 표가 없는 양식도 그것에서 빌려 와야 한다.
        """
        가진것 = [p for p in self.forms if T.find_prototype(*((lambda h, r: (h, *r))(*load(p)))) is not None]
        if not 가진것:
            self.skipTest("표를 가진 양식이 하나도 없습니다 — 빌려 올 곳이 없습니다")
        for path in self.forms:
            hdr, roots = load(path)
            proto = T.find_prototype(hdr, *roots)
            if proto is None:
                proto = T.borrow_prototype(hdr)
            self.assertIsNotNone(proto, f"{os.path.basename(path)}: 표 본을 못 구했습니다")

    def test_prototype_is_a_data_table(self):
        """행이 둘 이상이고 열이 둘 이상이어야 자료를 담는 표다."""
        for path in self.forms:
            hdr, roots = load(path)
            proto = T.find_prototype(hdr, *roots)
            if proto is None:
                continue
            rows = proto.findall(f"{{{HP_NS}}}tr")
            self.assertGreaterEqual(len(rows), 2, os.path.basename(path))
            cols = len(rows[0].findall(f"{{{HP_NS}}}tc"))
            self.assertGreaterEqual(cols, 2, os.path.basename(path))

    def test_prototype_has_visible_borders(self):
        """네 변이 모두 NONE 인 상자를 본으로 삼으면 표에 선이 없다."""
        for path in self.forms:
            hdr, roots = load(path)
            proto = T.find_prototype(hdr, *roots)
            if proto is None:
                continue
            rows = proto.findall(f"{{{HP_NS}}}tr")
            body = rows[1].findall(f"{{{HP_NS}}}tc")
            for tc in body:
                self.assertEqual(
                    T._visible_border_count(hdr, tc.attrib.get("borderFillIDRef")), 4,
                    f"{os.path.basename(path)}: 내용 칸의 테두리가 모자랍니다")

    def test_header_row_keeps_the_form_colour(self):
        """머리행 바탕색은 양식이 정한 것을 그대로 쓴다."""
        for path in self.forms:
            hdr, roots = load(path)
            proto = T.find_prototype(hdr, *roots)
            if proto is None:
                continue
            rows = proto.findall(f"{{{HP_NS}}}tr")
            head = rows[0].findall(f"{{{HP_NS}}}tc")[0].attrib.get("borderFillIDRef")
            body = rows[1].findall(f"{{{HP_NS}}}tc")[0].attrib.get("borderFillIDRef")
            if head == body:
                continue                      # 머리행을 따로 칠하지 않는 양식
            self.assertTrue(face_colors(hdr, head),
                            f"{os.path.basename(path)}: 머리행에 바탕색이 없습니다")

    def test_borrowed_prototype_brings_its_fills(self):
        """빌려 온 표는 테두리서식도 함께 옮겨 와야 한다.

        번호만 복제해 오면 이쪽 문서의 엉뚱한 서식을 가리킨다.
        """
        hdr, _ = load(self.forms[0])
        before = {bf.attrib["id"] for bf in hdr.findall(f".//{{{HH_NS}}}borderFill")}
        proto = T.borrow_prototype(hdr)
        if proto is None:
            self.skipTest("빌려 올 양식이 없습니다")
        after = {bf.attrib["id"] for bf in hdr.findall(f".//{{{HH_NS}}}borderFill")}
        self.assertTrue(after - before, "테두리서식이 옮겨 오지 않았습니다")
        for tc in proto.iter(f"{{{HP_NS}}}tc"):
            ref = tc.attrib.get("borderFillIDRef")
            if ref:
                self.assertIn(ref, after, "없는 테두리서식을 가리킵니다")


if __name__ == "__main__":
    unittest.main()
