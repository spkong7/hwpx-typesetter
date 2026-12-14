#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""참고 쪽은 참고 자료가 있을 때만 만든다(AGENTS.md 10-6).

예전에는 참고 자료가 없어도 "별도 참고자료 없음"이라고 적힌 쪽을 한 장
넣었다. 읽는 사람에게 알려 주는 것은 없으면서 쪽수만 늘었다.
"""

import os
import re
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

BODY = """제목 : 참고 쪽 시험
소속 : ○○기관

□ 본문 하나
 ㅇ 본문의 내용 한 줄
"""

WITH_REF = BODY + """
□ 참고 인용한 자료
 ㅇ 어느 기관, 어느 보고서
"""


def build(text, name):
    d = tempfile.mkdtemp()
    src = os.path.join(d, "원고.txt")
    with open(src, "w", encoding="utf-8") as f:
        f.write(text)
    out = os.path.join(d, name)
    UnifiedHwpxBuilder(TEMPLATE, data_path=src, output_path=out).build()
    return out


class TestReferencePage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not TEMPLATE or not os.path.exists(TEMPLATE):
            raise unittest.SkipTest("절마다 표제부를 다는 양식이 등록돼 있지 않습니다")
        cls.without = build(BODY, "참고없음.hwpx")
        cls.with_ref = build(WITH_REF, "참고있음.hwpx")

    def _parts(self, path):
        with zipfile.ZipFile(path) as z:
            return {n: z.read(n) for n in z.namelist()}

    def test_no_reference_drops_the_section(self):
        self.assertNotIn("Contents/section2.xml", self._parts(self.without))

    def test_reference_keeps_the_section(self):
        self.assertIn("Contents/section2.xml", self._parts(self.with_ref))

    def test_spine_has_no_dangling_entry(self):
        """차례가 없는 파일을 가리키면 아래한글이 문서를 열지 못한다."""
        parts = self._parts(self.without)
        hpf = parts["Contents/content.hpf"].decode("utf-8")
        for ref in re.findall(r'href="(Contents/[^"]+)"', hpf):
            self.assertIn(ref, parts, f"차례가 없는 파일을 가리킵니다: {ref}")
        self.assertNotIn("section2", hpf)

    def test_rdf_has_no_dangling_part(self):
        parts = self._parts(self.without)
        rdf = parts["META-INF/container.rdf"].decode("utf-8")
        for ref in re.findall(r'rdf:resource="(Contents/[^"]+)"', rdf):
            self.assertIn(ref, parts, f"부품 목록이 없는 파일을 가리킵니다: {ref}")

    def test_section_count_in_header_matches(self):
        """머리글의 secCnt 가 실제 섹션 수와 같아야 한다.

        여기를 빠뜨리면 아래한글이 없는 섹션을 찾다가 문서를 열지 못하고
        빈 쪽 하나만 내놓는다. 파일과 차례만 지웠다가 실제로 그렇게 됐다.
        """
        import re as _re
        for path in (self.without, self.with_ref):
            parts = self._parts(path)
            n = len([k for k in parts if _re.match(r"Contents/section\d+\.xml$", k)])
            hdr = parts["Contents/header.xml"].decode("utf-8")
            m = _re.search(r'<hh:head[^>]*secCnt="(\d+)"', hdr)
            self.assertIsNotNone(m, "머리글에 secCnt 가 없습니다")
            self.assertEqual(int(m.group(1)), n,
                             f"{os.path.basename(path)}: secCnt={m.group(1)} 인데 섹션은 {n}개")

    def test_package_files_stay_valid_xml(self):
        parts = self._parts(self.without)
        for name in ("Contents/content.hpf", "META-INF/container.rdf"):
            ET.fromstring(parts[name])          # 깨지면 예외가 난다

    def test_no_fabricated_notice_anywhere(self):
        """'별도 참고자료 없음' 같은 문구를 지어내 넣지 않는다."""
        parts = self._parts(self.without)
        for name, data in parts.items():
            if name.endswith(".xml") or name.endswith(".hpf"):
                self.assertNotIn("별도 참고자료", data.decode("utf-8", "ignore"))

    def test_body_survives(self):
        parts = self._parts(self.without)
        body = ET.fromstring(parts["Contents/section1.xml"])
        text = "".join(t.text or "" for t in body.iter(f"{{{HP_NS}}}t"))
        self.assertIn("본문의 내용 한 줄", text)


if __name__ == "__main__":
    unittest.main()
