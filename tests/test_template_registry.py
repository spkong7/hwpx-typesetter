#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Test Suite: 양식 등록·분석·검증 (core/template_registry.py)

승인 관문이 실제로 관문 노릇을 하는지 — 검증을 통과하지 못한 양식이
templates/ 로 올라가지 못하는지 — 를 중심으로 확인한다.
"""

import os
import glob
import io
import sys
import json
import shutil
import zipfile
import unittest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from core import template_registry as reg



def _등록된_양식():
    """등록된 양식 아무거나 하나. 양식은 쓰는 사람이 등록하므로 이름을 박지 않는다."""
    후보 = sorted(glob.glob(os.path.join(reg.APPROVED_DIR, "*.hwpx")))
    return 후보[0] if 후보 else None


class TestTemplateRegistry(unittest.TestCase):

    # 이 테스트가 만들어 낸 것만 지우기 위해 이름을 따로 둔다.
    FAKE = "테스트_가짜양식.hwpx"
    COPY = "테스트_사본양식.hwpx"

    @classmethod
    def setUpClass(cls):
        reg._ensure_dirs()
        cls.registry_backup = None
        if os.path.exists(reg.REGISTRY_PATH):
            with io.open(reg.REGISTRY_PATH, encoding="utf-8") as f:
                cls.registry_backup = f.read()

        # 검증을 통과하는 것이 확실한 양식 하나를 골라 사본을 만든다.
        cls.good_source = _등록된_양식() or ""

    @classmethod
    def tearDownClass(cls):
        # 테스트가 만든 파일만 정리한다. 실제 양식은 건드리지 않는다.
        for name in (cls.FAKE, cls.COPY):
            for d in (reg.PENDING_DIR, reg.APPROVED_DIR):
                p = os.path.join(d, name)
                if os.path.exists(p):
                    os.remove(p)
            sample = os.path.join(reg.SAMPLE_DIR,
                                  "표본_%s.hwpx" % os.path.splitext(name)[0])
            if os.path.exists(sample):
                os.remove(sample)

        # registry 를 테스트 전 상태로 되돌린다.
        if cls.registry_backup is not None:
            with io.open(reg.REGISTRY_PATH, "w", encoding="utf-8") as f:
                f.write(cls.registry_backup)
        elif os.path.exists(reg.REGISTRY_PATH):
            os.remove(reg.REGISTRY_PATH)

    # ------------------------------------------------------------------
    def test_01_analyze_detects_four_levels(self):
        """배포된 양식 4종 모두 계층 4단계가 검출되어야 한다."""
        계층형 = [p for p in sorted(glob.glob(os.path.join(reg.APPROVED_DIR, "*.hwpx")))
                  if reg.analyze_template(p)["계층검출수"] > 0]
        if not 계층형:
            self.skipTest("계층형 양식이 없습니다")
        for path in 계층형:
            name = os.path.basename(path)
            info = reg.analyze_template(path)
            self.assertEqual(info["계층검출수"], 4, "%s 계층 검출 실패" % name)
            self.assertTrue(info["계층"]["level0"]["검출"])
            # 레벨마다 서로 다른 문단서식을 써야 계단이 만들어진다.
            ids = [v["paraPr"] for v in info["계층"].values() if v["검출"]]
            self.assertEqual(len(ids), len(set(ids)), "%s paraPr 중복" % name)

    def test_02_verify_passes_for_shipped_template(self):
        """배포 양식은 AI 검증을 통과하고 표본 문서가 만들어져야 한다."""
        path = _등록된_양식()
        if not path:
            self.skipTest("등록된 양식이 없습니다")
        checks, sample, info = reg.verify_template(path)
        failed = [c.label for c in checks if c.required and not c.ok]
        self.assertEqual(failed, [], "필수 항목 미통과: %s" % failed)
        self.assertTrue(reg.checks_passed(checks))
        self.assertIsNotNone(sample)
        self.assertTrue(os.path.exists(sample))

    def test_03_verify_rejects_broken_file(self):
        """HWPX가 아닌 파일은 ZIP 단계에서 걸러져야 한다."""
        fake = os.path.join(reg.PENDING_DIR, self.FAKE)
        with io.open(fake, "w", encoding="utf-8") as f:
            f.write("이건 HWPX가 아닙니다")
        checks, sample, info = reg.verify_template(fake)
        self.assertFalse(reg.checks_passed(checks))
        self.assertIsNone(sample)
        self.assertFalse(checks[0].ok)      # ZIP 구조

    def test_04_approve_blocked_until_verified(self):
        """검증하지 않은 양식은 승인할 수 없어야 한다 — 관문의 핵심."""
        src = self.good_source
        dest = os.path.join(reg.PENDING_DIR, self.COPY)
        shutil.copy2(src, dest)
        reg.add_template(dest)

        with self.assertRaises(ValueError):
            reg.approve_template(self.COPY, by="테스트")
        # 승인되지 않았으므로 여전히 요청템플릿/ 에 있어야 한다.
        self.assertTrue(os.path.exists(dest))
        self.assertFalse(os.path.exists(os.path.join(reg.APPROVED_DIR, self.COPY)))

    def test_05_approve_moves_after_verification(self):
        """검증을 통과하면 승인 시 templates/ 로 옮겨져야 한다."""
        pending = os.path.join(reg.PENDING_DIR, self.COPY)
        self.assertTrue(os.path.exists(pending), "test_04 가 먼저 실행되어야 한다")

        checks, sample, info = reg.verify_template(pending)
        self.assertTrue(reg.checks_passed(checks))
        reg.record_verification(self.COPY, checks, info, sample)

        dest = reg.approve_template(self.COPY, by="테스트승인자", note="자동 테스트")
        self.assertTrue(os.path.exists(dest))
        self.assertFalse(os.path.exists(pending), "요청템플릿/ 에서 사라져야 한다")

        entry = reg.load_registry()[self.COPY]
        self.assertEqual(entry["상태"], reg.STATUS_APPROVED)
        self.assertEqual(entry["승인자"], "테스트승인자")

    def test_06_registry_survives_corruption(self):
        """registry 파일이 깨져도 조회가 죽지 않아야 한다."""
        backup = None
        if os.path.exists(reg.REGISTRY_PATH):
            with io.open(reg.REGISTRY_PATH, encoding="utf-8") as f:
                backup = f.read()
        try:
            with io.open(reg.REGISTRY_PATH, "w", encoding="utf-8") as f:
                f.write("{깨진 JSON")
            self.assertEqual(reg.load_registry(), {})
            # 원본은 .broken 으로 남겨 두어야 한다.
            self.assertTrue(os.path.exists(reg.REGISTRY_PATH + ".broken"))
        finally:
            if os.path.exists(reg.REGISTRY_PATH + ".broken"):
                os.remove(reg.REGISTRY_PATH + ".broken")
            if backup is not None:
                with io.open(reg.REGISTRY_PATH, "w", encoding="utf-8") as f:
                    f.write(backup)

    def test_07_export_excludes_unapproved(self):
        """공유 꾸러미에 미승인 양식이 섞이면 안 된다."""
        out = os.path.join(reg.SAMPLE_DIR, "테스트_꾸러미.zip")
        try:
            reg.export_bundle(out)
            with zipfile.ZipFile(out) as zf:
                names = zf.namelist()
                shared = json.loads(zf.read("templates/_registry.json").decode("utf-8"))
            self.assertIn("core/template_registry.py", names)
            self.assertIn("core/unified_hwpx_builder.py", names)
            self.assertTrue(any(n.startswith("templates/") and n.endswith(".hwpx")
                                for n in names))
            self.assertFalse(any(n.startswith("요청템플릿/") for n in names),
                             "미승인 양식이 꾸러미에 담겼다")
            for entry in shared.values():
                self.assertEqual(entry.get("상태"), reg.STATUS_APPROVED)
        finally:
            if os.path.exists(out):
                os.remove(out)


class TestApprovalGateAPI(unittest.TestCase):
    """승인 관문이 웹 API에서도 지켜지는지.

    목록에서 빼는 것만으로는 부족하다. 이름을 직접 넣어 부르면 그대로
    통과해 버리므로, 생성 쪽에서도 막혀야 관문이 성립한다.
    """

    UNVERIFIED = "테스트_미검증양식.hwpx"

    @classmethod
    def setUpClass(cls):
        # 웹 화면(app_server)은 이 저장소에 들어 있지 않다. 없으면 건너뛴다.
        try:
            from app_server import app, TEMPLATES_DIR
        except ImportError:
            raise unittest.SkipTest("app_server 가 없습니다 — 웹 화면 시험은 건너뜁니다")
        cls.client = app.test_client()
        cls.templates_dir = TEMPLATES_DIR

        # 검증 이력이 없는 양식을 옛 폴더에 하나 놓는다.
        있는것 = sorted(f for f in os.listdir(reg.APPROVED_DIR) if f.endswith(".hwpx"))
        if not 있는것:
            raise unittest.SkipTest("등록된 양식이 없습니다")
        src = os.path.join(reg.APPROVED_DIR, 있는것[0])
        cls.path = os.path.join(TEMPLATES_DIR, cls.UNVERIFIED)
        shutil.copy2(src, cls.path)

    @classmethod
    def tearDownClass(cls):
        if os.path.exists(cls.path):
            os.remove(cls.path)

    def test_01_unverified_not_in_selectable_list(self):
        data = self.client.get("/api/templates").get_json()
        names = [t["name"] for t in data["templates"]]
        self.assertNotIn(self.UNVERIFIED, names, "미검증 양식이 선택 목록에 있다")
        # 사라진 것처럼 보이면 안 되므로 별도 항목으로는 나와야 한다.
        pending = [t["name"] for t in data.get("unverified", [])]
        self.assertIn(self.UNVERIFIED, pending)

    def test_02_all_listed_templates_are_approved(self):
        data = self.client.get("/api/templates").get_json()
        for t in data["templates"]:
            self.assertEqual(t["status"], reg.STATUS_APPROVED,
                             "%s 이(가) 승인 아닌 상태로 목록에 있다" % t["name"])

    def test_03_generate_refuses_unverified_template(self):
        resp = self.client.post("/api/generate", data={
            "mode": "text",
            "text_content": "□ 시험\nㅇ 내용",
            "template_name": self.UNVERIFIED,
            "format": "hwpx",
            "offset": "-750",
        })
        self.assertEqual(resp.status_code, 400)
        body = resp.get_json()
        self.assertFalse(body["success"])
        self.assertIn("검증", body["error"])

    def test_04_generate_accepts_approved_template(self):
        resp = self.client.post("/api/generate", data={
            "mode": "text",
            "text_content": "□ 시험\nㅇ 내용",
            "template_name": os.path.basename(_등록된_양식() or ""),
            "format": "hwpx",
            "offset": "-750",
        })
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body["success"], body)
        for f in body.get("files", []):
            if os.path.exists(f["path"]):
                os.remove(f["path"])


class TestVisualChecks(unittest.TestCase):
    """XML 값이 아니라 "사람 눈에 보이는가"를 보는 검사들.

    두 결함 모두 XML만 봐서는 정상으로 보였고 화면을 봐야 발견됐다.
    다시 새어 나가지 않도록 검사가 실제로 잡는지 확인한다.
    """

    @classmethod
    def setUpClass(cls):
        import xml.etree.ElementTree as ET
        cls.ET = ET
        path = _등록된_양식()
        if not path:
            raise unittest.SkipTest("등록된 양식이 없습니다")
        checks, cls.sample, _ = reg.verify_template(path)
        assert cls.sample, "표본 문서를 만들지 못했습니다"

    def _read(self):
        return reg._read_output(self.sample)

    def test_01_title_present_passes(self):
        body, _, hdr = self._read()
        checks = []
        reg._check_title_filled(body, hdr, checks)
        self.assertTrue(checks[0].ok, checks[0].detail)

    def test_02_empty_title_is_caught(self):
        """표제부 제목을 지우면 검사가 잡아야 한다."""
        body, _, hdr = self._read()
        heights = reg._char_heights(hdr)
        for p in body.findall(".//{%s}p" % reg.HP_NS):
            for run in p.findall(".//{%s}run" % reg.HP_NS):
                if heights.get(run.attrib.get("charPrIDRef"), 0) >= 1500:
                    for t in run.findall("{%s}t" % reg.HP_NS):
                        if reg.SAMPLE_TITLE in (t.text or ""):
                            t.text = " "
        checks = []
        reg._check_title_filled(body, hdr, checks)
        self.assertFalse(checks[0].ok, "제목이 비었는데 통과했다")
        self.assertTrue(checks[0].required)

    def test_02b_other_document_title_is_honoured(self):
        """표본이 아닌 문서를 볼 때는 그 문서의 제목으로 확인해야 한다.

        찾을 제목을 표본 제목으로 고정해 두면, 실제로 만든 문서는 제목이
        멀쩡히 들어 있어도 모두 실패로 나온다.
        """
        body, _, hdr = self._read()
        checks = []
        reg._check_title_filled(body, hdr, checks, expect_title="있을 리 없는 제목")
        self.assertFalse(checks[0].ok)

        checks = []
        reg._check_title_filled(body, hdr, checks, expect_title=reg.SAMPLE_TITLE)
        self.assertTrue(checks[0].ok)

    def test_03_cell_fit_passes(self):
        body, _, hdr = self._read()
        checks = []
        reg._check_cell_fit(body, hdr, checks)
        self.assertTrue(checks[0].ok, checks[0].detail)

    def test_04_narrow_cell_is_caught(self):
        """칸을 좁히면 — 글자 크기는 그대로여도 — 검사가 잡아야 한다."""
        body, _, hdr = self._read()
        narrowed = False
        for tc in body.findall(".//{%s}tc" % reg.HP_NS):
            texts = [("".join(t.text or "" for t in r.findall("{%s}t" % reg.HP_NS)))
                     for p in tc.findall(".//{%s}p" % reg.HP_NS)
                     for r in p.findall(".//{%s}run" % reg.HP_NS)]
            if not any(len(t.strip()) > 1 for t in texts):
                continue
            sz = tc.find("{%s}cellSz" % reg.HP_NS)
            if sz is not None:
                sz.set("width", "100")      # 폭 537짜리 장식 띠보다도 좁게
                narrowed = True
                break
        self.assertTrue(narrowed, "글자가 든 표 칸을 찾지 못했습니다")
        checks = []
        reg._check_cell_fit(body, hdr, checks)
        self.assertFalse(checks[0].ok, "칸이 글자보다 좁은데 통과했다")


class TestShareFiles(unittest.TestCase):
    """꾸러미에 무엇을 담고 무엇을 담지 않는가."""

    def test_담긴_파일이_실제로_있다(self):
        """목록에만 있고 파일이 없으면 받는 쪽에서 불러오기가 깨진다."""
        # 장기기억은 저장소 밖에 있으므로 자리를 registry 에 물어본다.
        빠진것 = [f for f in reg.SHARE_FILES
                  if not os.path.exists(reg.share_source(f))]
        self.assertEqual([], 빠진것, "목록에 있으나 없는 파일: %s" % 빠진것)

    def test_장기기억_프로그램은_담고_기억은_담지_않는다(self):
        """기억에는 이 저장소의 개발 이력이 들어 있어 남에게 넘길 것이 아니다.

        받는 쪽은 제 기억을 처음부터 쌓는 것이 맞다. 프로그램만 넘긴다.
        """
        # 막을 것은 **기억 데이터**(data/)이지 함께 싣는 라이브러리가 아니다.
        # 처음에는 "scripts/ 밖은 모두 막는다"로 두었다가, 바깥에서 받아오지
        # 않으려고 넣은 vendor/chart.umd.min.js 까지 걸렸다.
        샌_기억 = [f for f in reg.SHARE_FILES
                   if "long-term-memory" in f and "/data/" in f]
        self.assertEqual([], 샌_기억, "기억 데이터가 꾸러미에 섞였습니다: %s" % 샌_기억)


if __name__ == "__main__":
    unittest.main()
