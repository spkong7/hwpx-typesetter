#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""양식(템플릿) 등록·분석·검증 모듈 (template_registry.py)

새 양식을 받아 templates/ 에 올리기까지의 전 과정을 담당한다.

    요청템플릿/  ──analyze──►  분석 완료  ──verify──►  AI 검증 통과
                                                          │
                                                    휴먼 검증(아래한글)
                                                          │
                                                       approve
                                                          ▼
                                                     templates/

templates/ 에는 **실제로 문서를 만들 수 있다고 확인된 양식만** 들어간다.
분석 결과와 검증 이력은 templates/_registry.json 에 함께 보관하므로,
양식을 남에게 줄 때는 .hwpx 파일과 이 모듈만 넘기면 된다
(자세한 절차는 docs/양식_등록_절차.md).

이 파일은 단독 실행할 수 있다:

    python -m core.template_registry list
    python -m core.template_registry add  <파일경로>
    python -m core.template_registry verify <양식이름>
    python -m core.template_registry approve <양식이름> --by 홍길동
    python -m core.template_registry reject  <양식이름> --reason "..."
    python -m core.template_registry export <내보낼파일.zip>
"""

import os
import io
import sys
import json
import shutil
import hashlib
import zipfile
import datetime
import tempfile
import xml.etree.ElementTree as ET

from core.unified_hwpx_builder import UnifiedHwpxBuilder, HP_NS, HH_NS, HC_NS
from core.memory_home import skill_dir as _memory_skill_dir

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 신규 요청 양식이 머무는 곳. 검증을 통과하기 전까지는 여기서 나가지 못한다.
PENDING_DIR = os.path.join(BASE_DIR, "요청템플릿")
# 검증과 휴먼 승인을 모두 마친 양식. 공유 단위.
APPROVED_DIR = os.path.join(BASE_DIR, "templates")
REGISTRY_PATH = os.path.join(APPROVED_DIR, "_registry.json")
# 휴먼 검증용 표본 문서를 놓는 곳.
SAMPLE_DIR = os.path.join(BASE_DIR, "output_docs", "_양식검증")

STATUS_PENDING = "접수"         # 요청템플릿/ 에 들어옴, 아직 분석 전
STATUS_ANALYZED = "분석완료"     # 구조 파악됨
STATUS_VERIFIED = "AI검증통과"   # 표본 문서 생성·재검사 통과, 휴먼 확인 대기
STATUS_FAILED = "AI검증실패"
STATUS_APPROVED = "승인"         # 휴먼 확인까지 끝나 templates/ 로 이동
STATUS_REJECTED = "반려"

# 휴먼 검증에 쓸 표본 원고. 일부러 긴 문장을 넣어 줄바꿈이 일어나게 한다.
# 줄이 넘어가야 다음 줄의 열 정렬을 눈으로 확인할 수 있기 때문이다.
SAMPLE_TITLE = "양식 검증용 표본 문서"

SAMPLE_MANUSCRIPT = """제목 : 양식 검증용 표본 문서
□ 대제목입니다 이 줄은 일부러 길게 써서 한 줄을 넘기도록 만든 문장이며 두 번째 줄의 첫 글자가 첫 줄의 첫 글자와 정확히 같은 열에서 시작하는지 확인하기 위한 것입니다
 ㅇ 중항목입니다 이 문장도 줄을 넘기도록 충분히 길게 작성하였으며 CPU GPU NPU 같은 영문 약어를 섞어 두어 양쪽 정렬에서 간격이 흔들리는지 함께 확인합니다
   - 소항목입니다 이 문장 역시 두 줄이 되도록 길게 작성하여 들여쓰기가 유지되는지 확인하기 위한 표본 문장입니다
     * 세부항목입니다 마찬가지로 두 줄이 되도록 길게 작성한 표본 문장이며 열 정렬 확인용입니다
 ㅇ 짧은 중항목
   - 짧은 소항목
□ 두 번째 대제목
 ㅇ 대제목이 새로 시작할 때 앞 블록과 구분되는지 확인합니다
"""


# ─────────────────────────────────────────────────────────────────────
# 저장소(registry) 입출력
# ─────────────────────────────────────────────────────────────────────

def _ensure_dirs():
    for d in (PENDING_DIR, APPROVED_DIR, SAMPLE_DIR):
        os.makedirs(d, exist_ok=True)


def load_registry():
    if not os.path.exists(REGISTRY_PATH):
        return {}
    try:
        with io.open(REGISTRY_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (ValueError, OSError):
        # 손상되었으면 빈 것으로 시작하되 원본은 남겨 둔다.
        shutil.copy2(REGISTRY_PATH, REGISTRY_PATH + ".broken")
        return {}


def save_registry(reg):
    _ensure_dirs()
    with io.open(REGISTRY_PATH, "w", encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False, indent=2, sort_keys=True)


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def find_template(name):
    """양식 이름으로 실제 파일 경로를 찾는다. 승인본을 먼저 본다."""
    if not name.lower().endswith(".hwpx"):
        name += ".hwpx"
    for d in (APPROVED_DIR, PENDING_DIR):
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    return None


# ─────────────────────────────────────────────────────────────────────
# 1단계 — 구조 분석
# ─────────────────────────────────────────────────────────────────────

LEVEL_NAMES = {"level0": "대제목(□)", "level1": "중항목(ㅇ)",
               "level2": "소항목(-)", "level3": "세부항목(*)"}


def analyze_template(path):
    """양식의 구조와 계층 서식을 읽어 사람이 읽을 수 있는 정보로 만든다.

    빌더가 실제로 쓰는 검출 로직(`_detect_style_profile`)을 그대로 호출하므로,
    여기서 나온 결과는 "빌더가 이 양식을 어떻게 볼 것인가"와 정확히 같다.
    """
    info = {"파일": os.path.basename(path), "해시": file_hash(path)}

    with zipfile.ZipFile(path, "r") as zf:
        names = zf.namelist()
        sections = sorted(n for n in names if n.startswith("Contents/section"))
        info["섹션수"] = len(sections)
        info["표지"] = len(sections) >= 3
        info["참고페이지"] = len(sections) >= 3
        body_name = "Contents/section1.xml" if len(sections) >= 3 else "Contents/section0.xml"
        info["본문섹션"] = body_name
        info["이미지수"] = len([n for n in names if n.startswith("BinData/")])

        hdr_bytes = zf.read("Contents/header.xml")
        body_bytes = zf.read(body_name)

    hdr_root = ET.fromstring(hdr_bytes)
    body_root = ET.fromstring(body_bytes)
    info["표포함"] = b"<hp:tbl" in body_bytes

    # 글꼴 크기 표 (charPr id -> height)
    heights = {}
    for cp in hdr_root.findall(".//{%s}charPr" % HH_NS):
        cid, ht = cp.attrib.get("id"), cp.attrib.get("height")
        if cid and ht and ht.isdigit():
            heights[cid] = int(ht)

    # 문단서식 id -> 정렬
    aligns = {}
    for pp in hdr_root.findall(".//{%s}paraPr" % HH_NS):
        al = pp.find("{%s}align" % HH_NS)
        if al is not None:
            aligns[pp.attrib.get("id")] = al.attrib.get("horizontal")

    detected = UnifiedHwpxBuilder._detect_style_profile(body_root, hdr_root)
    levels = {}
    for lvl in ("level0", "level1", "level2", "level3"):
        if lvl not in detected:
            levels[lvl] = {"이름": LEVEL_NAMES[lvl], "검출": False}
            continue
        cfg = detected[lvl]
        em = heights.get(cfg["charPr"], 0)
        levels[lvl] = {
            "이름": LEVEL_NAMES[lvl], "검출": True,
            "paraPr": cfg["paraPr"], "charPr": cfg["charPr"],
            "글자크기": round(em / 100.0, 1) if em else None,
            "정렬": aligns.get(cfg["paraPr"]),
        }
    info["계층"] = levels
    info["계층검출수"] = sum(1 for v in levels.values() if v["검출"])

    # 표 서식에 필요한 글꼴이 양식 안에 실려 있는지 (docs/표_서식_규칙.md 기준)
    faces = set()
    for el in hdr_root.iter():
        face = el.attrib.get("face")
        if face:
            faces.add(face)
    info["글꼴목록"] = sorted(faces)
    info["표제목글꼴"] = any("중고딕" in f for f in faces)
    info["표내용글꼴"] = any("고딕" in f for f in faces)

    return info


# ─────────────────────────────────────────────────────────────────────
# 2단계 — AI 자체 검증
# ─────────────────────────────────────────────────────────────────────

class Check(object):
    """검증 항목 하나. 필수 항목이 하나라도 실패하면 승인 불가."""

    def __init__(self, key, label, required, ok, detail=""):
        self.key, self.label = key, label
        self.required, self.ok, self.detail = required, bool(ok), detail

    def as_dict(self):
        return {"항목": self.label, "필수": self.required,
                "통과": self.ok, "설명": self.detail}

    def __str__(self):
        mark = "통과" if self.ok else ("실패" if self.required else "경고")
        tag = "필수" if self.required else "권장"
        return "  [%s] %s %-24s %s" % (mark, tag, self.label, self.detail)


def _check_package(path, checks):
    """HWPX 자체가 성한 파일인지 본다."""
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = zf.namelist()
            infos = zf.infolist()
            bad = zf.testzip()
    except (zipfile.BadZipFile, OSError) as e:
        checks.append(Check("zip", "ZIP 구조", True, False, "열 수 없음: %s" % e))
        return None
    if bad:
        checks.append(Check("zip", "ZIP 구조", True, False, "손상된 항목: %s" % bad))
        return None
    checks.append(Check("zip", "ZIP 구조", True, True, "%d개 항목" % len(names)))

    # 아래한글은 mimetype이 첫 항목이고 무압축(STORED)이어야 파일을 연다.
    ok_mime = bool(infos) and infos[0].filename == "mimetype" \
        and infos[0].compress_type == zipfile.ZIP_STORED
    checks.append(Check("mimetype", "mimetype 위치·무압축", True, ok_mime,
                        "정상" if ok_mime else "첫 항목이 아니거나 압축되어 있음"))

    need = ["Contents/header.xml", "Contents/section0.xml", "Contents/content.hpf"]
    missing = [n for n in need if n not in names]
    checks.append(Check("parts", "필수 구성요소", True, not missing,
                        "모두 존재" if not missing else "누락: %s" % ", ".join(missing)))
    return names


# 계층(□/ㅇ/-/*)으로 짜이지 않은 양식. 원고 문법으로 채우지 않고 전용 도구가
# 칸을 메운다. 이런 양식에 계층 검사를 들이대면 통과할 수가 없다.
#
# 양식 이름 → 그 양식을 채우는 도구. 서식형 양식을 새로 등록하면 여기에 한 줄을
# 보태십시오. 도구가 없으면 verify 가 "채울 전용 도구가 등록되어 있지 않습니다"
# 라고 세웁니다.
서식형_도구 = {}


def _is_서식형(info):
    """계층이 하나도 없으면 흐르는 글 또는 붙박이 서식으로 본다."""
    return info.get("계층검출수", 0) == 0


def _check_structure(info, checks):
    """빌더가 이 양식을 다룰 수 있는지 — 계층 예시행이 핵심이다."""
    lv = info["계층"]
    ok0 = lv["level0"]["검출"]

    if _is_서식형(info):
        도구 = 서식형_도구.get(info.get("파일", ""))
        checks.append(Check(
            "form", "서식형 양식", True, bool(도구),
            "계층이 없는 양식입니다 — %s 로 채웁니다" % 도구 if 도구 else
            "계층도 없고 채울 전용 도구도 없습니다. 원고 문법으로는 쓸 수 없습니다"))
        checks.append(Check("tablefont", "표 제목 글꼴(중고딕)", False,
                            info["표제목글꼴"],
                            "있음" if info["표제목글꼴"] else "없음 — 서식형이라 해당이 적습니다"))
        return

    checks.append(Check(
        "level0", "대제목(□) 예시행", True, ok0,
        "paraPr%s / charPr%s / %s" % (lv["level0"].get("paraPr"),
                                      lv["level0"].get("charPr"),
                                      lv["level0"].get("정렬")) if ok0 else
        "양식 본문에 □ 로 시작하는 예시행이 없어 서식 번호를 알아낼 수 없습니다"))

    n = info["계층검출수"]
    missing = [v["이름"] for v in lv.values() if not v["검출"]]
    checks.append(Check("levels", "계층 4단계 예시행", False, n == 4,
                        "4단계 모두 검출" if n == 4
                        else "%d/4 검출 · 미검출: %s" % (n, ", ".join(missing))))

    # 검출된 레벨들이 서로 다른 문단서식을 써야 계단식 들여쓰기가 가능하다.
    ids = [v["paraPr"] for v in lv.values() if v["검출"]]
    dup = len(ids) != len(set(ids))
    checks.append(Check("distinct", "계층별 문단서식 분리", True, not dup,
                        "레벨마다 서로 다름" if not dup
                        else "같은 paraPr를 여러 레벨이 공유 — 들여쓰기가 겹칩니다"))

    checks.append(Check("tablefont", "표 제목 글꼴(중고딕)", False, info["표제목글꼴"],
                        "있음" if info["표제목글꼴"]
                        else "없음 — 표를 넣으면 표 제목 서식이 규칙과 달라집니다"))


def _read_output(out_path):
    """생성된 문서를 다시 열어 본문 트리와 문단서식 여백을 읽는다."""
    with zipfile.ZipFile(out_path, "r") as zf:
        names = sorted(n for n in zf.namelist() if n.startswith("Contents/section"))
        body = "Contents/section1.xml" if len(names) >= 3 else "Contents/section0.xml"
        hdr_root = ET.fromstring(zf.read("Contents/header.xml"))
        body_root = ET.fromstring(zf.read(body))

    margins = {}
    for pp in hdr_root.findall(".//{%s}paraPr" % HH_NS):
        pid = pp.attrib.get("id")
        for case_el in pp.findall(".//{%s}case" % HP_NS):
            for m in case_el.findall("{%s}margin" % HH_NS):
                left = m.find("{%s}left" % HC_NS)
                intent = m.find("{%s}intent" % HC_NS)
                if left is not None and intent is not None:
                    margins[pid] = (int(left.attrib.get("value", 0)),
                                    int(intent.attrib.get("value", 0)))
    return body_root, margins, hdr_root


def _output_body_start(paras, bullet_styles):
    """생성된 문서에서 본문이 시작되는 위치.

    양식의 예시행을 찾을 때 쓰는 규칙(기호 뒤에 공백)은 산출물에 쓸 수 없다.
    생성된 문단은 불릿 뒤 공백을 일부러 없애고 자간으로 벌리기 때문이다
    (`□대제목입니다…`). 여기서는 기호 하나만 보고 판별한다.
    """
    for i, p in enumerate(paras):
        pid = p.attrib.get("paraPrIDRef")
        if pid in bullet_styles and bullet_styles[pid][0] == "level0":
            return i
        txt = "".join(t.text or "" for t in p.findall(".//{%s}t" % HP_NS)).strip()
        if txt and UnifiedHwpxBuilder._LEVEL_SYMBOLS.get(txt[0]) == "level0":
            return i
    return 0


def _char_heights(hdr_root):
    return {cp.attrib.get("id"): int(cp.attrib.get("height", "0") or 0)
            for cp in hdr_root.findall(".//{%s}charPr" % HH_NS)
            if (cp.attrib.get("height") or "").isdigit()}


def _check_title_filled(body_root, hdr_root, checks, expect_title=None):
    """표제부에 문서 제목이 실제로 들어갔는가.

    양식마다 제목 자리를 알리는 방식이 다르다. "제목" 이라 적어 둔 것도 있고,
    단일형 양식 B 처럼 18pt 공백 한 칸만 놓아둔 것도 있다. 뒤엣것은
    바꿀 표시어가 없어 오랫동안 제목 없는 문서가 나왔는데, XML 값만 봐서는
    아무 문제가 없어 보였다. 그래서 산출물에서 직접 확인한다.
    """
    # 찾을 제목은 호출하는 쪽이 알려 준다. 검증에서는 표본 문서의 제목이지만,
    # 다른 문서를 점검할 때는 그 문서의 제목이어야 한다. 고정해 두면 표본이
    # 아닌 문서는 무조건 실패한다.
    expect_title = expect_title or SAMPLE_TITLE
    heights = _char_heights(hdr_root)
    paras = body_root.findall(".//{%s}p" % HP_NS)
    head = paras[:_output_body_start(paras, UnifiedHwpxBuilder._bullet_styles(hdr_root))]

    has_slot = False        # 표제부에 본문보다 큰 글꼴 자리가 있는가
    filled = False
    for p in head:
        for run in p.findall(".//{%s}run" % HP_NS):
            em = heights.get(run.attrib.get("charPrIDRef"), 0)
            if em < 1500:
                continue
            has_slot = True
            txt = "".join(t.text or "" for t in run.findall("{%s}t" % HP_NS))
            if expect_title in txt:
                filled = True

    if not has_slot:
        checks.append(Check("title", "표제부 제목 반영", False, True,
                            "표제부에 제목 자리가 없는 양식입니다"))
    else:
        checks.append(Check("title", "표제부 제목 반영", True, filled,
                            "제목이 표제부에 들어감" if filled else
                            "표제부에 제목 자리는 있으나 제목이 채워지지 않았습니다 "
                            "— 제목 없는 문서가 만들어집니다"))


def _check_cell_fit(body_root, hdr_root, checks):
    """표 칸이 그 안의 글자를 담을 만큼 넓은가.

    글자 크기가 맞아도 칸이 좁으면 화면에서는 뭉개져 보인다. 실제로 절 번호
    박스의 제목이 17pt로 정확히 들어갔는데도 폭 537짜리 장식 띠에 들어가는
    바람에 숫자 옆 얼룩처럼 보였고, XML 검사로는 잡히지 않았다.
    """
    heights = _char_heights(hdr_root)
    tight = []
    for tc in body_root.findall(".//{%s}tc" % HP_NS):
        sz = tc.find("{%s}cellSz" % HP_NS)
        width = int(sz.attrib.get("width", "0") or 0) if sz is not None else 0
        if not width:
            continue
        for p in tc.findall(".//{%s}p" % HP_NS):
            for run in p.findall(".//{%s}run" % HP_NS):
                txt = "".join(t.text or "" for t in run.findall("{%s}t" % HP_NS)).strip()
                em = heights.get(run.attrib.get("charPrIDRef"), 0)
                if not txt or not em:
                    continue
                # 한 글자면 글자 폭만큼, 두 글자 이상이면 최소 두 글자는
                # 들어갈 넓이가 필요하다고 본다.
                need = em * (1 if len(txt) == 1 else 2)
                if width < need:
                    tight.append("%r(%gpt)이 폭 %d 칸에" % (txt[:12], em / 100.0, width))
    checks.append(Check("cellfit", "표 칸 너비", True, not tight,
                        "칸에 넣은 글자가 모두 들어감" if not tight
                        else "칸보다 큰 글자: " + " · ".join(tight[:3])))


def _check_running_head(body_root, checks):
    """머리말·꼬리말이 한쪽 쪽수에만 걸려 있지 않은지 본다.

    글머리표 양식의 머리말이 `applyPageType="ODD"` 여서 홀수 쪽에만
    찍혔다. 짝수 쪽만 머리말이 없는 문서가 나왔고, 값이 맞으니 XML 만 봐서는
    드러나지 않았다. 한쪽 면만 쓰는 보고서에서는 거의 언제나 실수다.
    """
    odd_only = []
    for tag in ("header", "footer"):
        for el in body_root.iter(f"{{{HP_NS}}}{tag}"):
            kind = el.attrib.get("applyPageType", "BOTH")
            if kind in ("ODD", "EVEN"):
                odd_only.append("%s=%s" % ("머리말" if tag == "header" else "꼬리말", kind))
    checks.append(Check("runhead", "머리말 적용 쪽", False, not odd_only,
                        "모든 쪽에 적용" if not odd_only
                        else "한쪽 쪽수에만 걸려 있음(" + ", ".join(odd_only) +
                             ") — 그 반대 쪽에는 머리말이 나오지 않습니다"))


def _check_output(out_path, checks, expect_title=None):
    """산출물을 재검사한다. 여기가 실질적인 AI 자체 검증이다."""
    body_root, margins, hdr_root = _read_output(out_path)
    bullet_styles = UnifiedHwpxBuilder._bullet_styles(hdr_root)

    # 표제부는 건너뛴다. 거기에도 계층 기호처럼 보이는 줄이 있어서
    # (' -  소제목' 등) 본문의 진짜 예시행 대신 그것을 집을 수 있다.
    paras = body_root.findall(".//{%s}p" % HP_NS)
    paras = paras[_output_body_start(paras, bullet_styles):]

    seen = {}       # level -> (paraPrIDRef, 첫 run이 불릿만 담고 있는가)
    leading = 0     # 텍스트가 공백으로 시작하는 문단 수
    for p in paras:
        runs = p.findall("{%s}run" % HP_NS)
        if not runs:
            continue
        pid = p.attrib.get("paraPrIDRef")
        full = "".join(t.text or "" for t in p.findall(".//{%s}t" % HP_NS))
        if not full.strip():
            continue
        if full[0] == " ":
            leading += 1

        # 글머리표로 계층을 지시하는 문단은 기호가 텍스트에 없다. 아래한글이
        # 직접 그리므로 불릿 run 분리도 따지지 않는다.
        if pid in bullet_styles:
            lvl = bullet_styles[pid][0]
            if lvl not in seen:
                seen[lvl] = (pid, True)
            continue

        # 생성된 문단은 불릿 뒤에 공백 문자가 없다(자간으로 벌린다). 그래서
        # 예시행을 찾을 때 쓰는 level_of_text 대신 기호만으로 판별한다.
        lvl = UnifiedHwpxBuilder._LEVEL_SYMBOLS.get(full.strip()[0])
        if lvl and lvl not in seen:
            first = "".join(t.text or "" for t in runs[0].findall(".//{%s}t" % HP_NS))
            seen[lvl] = (pid, first.strip() == full.strip()[0])

    # (1) 접두문자에 공백 문자가 남아 있으면 양쪽정렬이 그 폭을 문단마다 흔든다.
    checks.append(Check("nospace", "접두문자 공백 제거", True, leading == 0,
                        "선행 공백 0건" if leading == 0
                        else "%d개 문단이 공백으로 시작 — 양쪽정렬에서 열이 흔들립니다" % leading))

    # (2) 불릿이 자기만의 run으로 분리되어야 자간으로 간격을 줄 수 있다.
    split_bad = sorted(l for l, (_, ok) in seen.items() if not ok)
    checks.append(Check("bulletrun", "불릿 run 분리", True, not split_bad,
                        "검출된 %d개 레벨 모두 분리됨" % len(seen) if not split_bad
                        else "미분리: %s" % ", ".join(split_bad)))

    # (3) 레벨이 깊어질수록 불릿 위치와 본문 시작이 늘어나야 계단이 된다.
    order = [l for l in ("level0", "level1", "level2", "level3") if l in seen]
    lefts, bodies, detail = [], [], []
    for lvl in order:
        pid = seen[lvl][0]
        if pid not in margins:
            continue
        left, intent = margins[pid]
        lefts.append(left)
        bodies.append(left + abs(intent))
        detail.append("%s 불릿%d/본문%d" % (lvl[-1], left, left + abs(intent)))
    mono = bool(lefts) \
        and lefts == sorted(lefts) and len(set(lefts)) == len(lefts) \
        and bodies == sorted(bodies) and len(set(bodies)) == len(bodies)

    # 어긋났다면 어디서 어긋났는지 짚어 준다. "순서가 안 맞다"만으로는
    # 양식의 어느 줄을 고쳐야 하는지 알 수 없다.
    why = ""
    if not mono and lefts:
        for i in range(1, len(order)):
            if lefts[i] <= lefts[i - 1]:
                why = ("%s 불릿(%d)이 %s 불릿(%d)보다 앞서거나 같습니다"
                       % (LEVEL_NAMES[order[i]], lefts[i],
                          LEVEL_NAMES[order[i - 1]], lefts[i - 1]))
                break
            if bodies[i] <= bodies[i - 1]:
                why = ("%s 본문(%d)이 %s 본문(%d)보다 앞서거나 같습니다 — "
                       "양식의 선행 공백이 두 레벨을 같은 열로 보냅니다"
                       % (LEVEL_NAMES[order[i]], bodies[i],
                          LEVEL_NAMES[order[i - 1]], bodies[i - 1]))
                break

    checks.append(Check("stair", "계단식 들여쓰기", True, mono,
                        " · ".join(detail) if mono
                        else "%s / %s" % (why or "레벨 순서대로 늘어나지 않음",
                                          " · ".join(detail))))

    # (4) 왼쪽 여백이 음수면 아래한글이 열 위치를 잘못 읽는다(과거 3회 실패 원인).
    neg = [d for d in lefts if d < 0]
    checks.append(Check("nonneg", "왼쪽 여백 음수 없음", True, not neg,
                        "정상" if not neg else "음수 여백 %s" % neg))

    # 값이 맞는지에 더해, 사람 눈에 보일 자리인지도 본다.
    _check_title_filled(body_root, hdr_root, checks, expect_title)
    _check_cell_fit(body_root, hdr_root, checks)
    _check_running_head(body_root, checks)

    return len(seen)



def _서식형_표본(path, 도구, sample_path):
    """전용 도구를 돌려 표본 문서를 만든다."""
    import subprocess
    if not 도구:
        return False, "채울 전용 도구가 등록되어 있지 않습니다"
    실행 = os.path.join(BASE_DIR, 도구)
    if not os.path.exists(실행):
        return False, "도구가 없습니다: %s" % 도구
    원고 = os.path.join(SAMPLE_DIR, "표본원고.txt")
    with io.open(원고, "w", encoding="utf-8") as f:
        f.write(chr(10).join([
            "제목 : 양식 검증용 표본", "",
            "## 소제목",
            "본문 한 문단입니다. 이 줄이 양식의 본문 서식으로 찍히는지 봅니다.",
            "표 : 표 1. 표본", "| 구분 | 값 |", "| 가 | 1 |", ""]))
    cmd = [sys.executable, 실행, 원고, "--양식", path, "-o", sample_path]
    try:
        r = subprocess.run(cmd, cwd=BASE_DIR, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=180)
    except Exception as e:                       # noqa: BLE001
        return False, "%s: %s" % (type(e).__name__, e)
    만듦 = os.path.exists(sample_path) and os.path.getsize(sample_path) > 0
    if not 만듦:
        return False, (r.stdout or r.stderr or "")[-120:].strip()
    return True, "%s · %s" % (os.path.relpath(sample_path, BASE_DIR), 도구)

def verify_template(path, keep_sample=True):
    """양식 하나를 끝까지 검증하고 (검사결과, 표본문서경로, 분석정보)를 돌려준다."""
    _ensure_dirs()
    checks = []
    base = os.path.splitext(os.path.basename(path))[0]

    if _check_package(path, checks) is None:
        return checks, None, None

    try:
        info = analyze_template(path)
    except Exception as e:                      # noqa: BLE001 — 어떤 손상이든 검증 실패로 본다
        checks.append(Check("analyze", "구조 분석", True, False,
                            "%s: %s" % (type(e).__name__, e)))
        return checks, None, None
    _check_structure(info, checks)

    # 실제로 문서를 만들어 본다. 만들어지지 않으면 나머지 검사는 의미가 없다.
    sample_path = os.path.join(SAMPLE_DIR, "표본_%s.hwpx" % base)
    tmp_txt = None
    built = False

    # 서식형은 원고 문법으로 채우지 않는다. 전용 도구로 표본을 만들고,
    # 계층을 전제로 한 검사(접두문자·불릿 run·계단식 들여쓰기·표제부 제목)는
    # 해당이 없으므로 건너뛴다. 그 검사를 그대로 들이대면 통과할 수가 없다.
    if _is_서식형(info):
        도구 = 서식형_도구.get(info.get("파일", ""))
        만듦, 말 = _서식형_표본(path, 도구, sample_path)
        checks.append(Check("build", "표본 문서 생성(전용 도구)", True, 만듦, 말))
        return checks, (sample_path if 만듦 else None), info

    try:
        fd, tmp_txt = tempfile.mkstemp(suffix=".txt")
        os.close(fd)
        with io.open(tmp_txt, "w", encoding="utf-8") as f:
            f.write(SAMPLE_MANUSCRIPT)
        UnifiedHwpxBuilder(path, data_path=tmp_txt, output_path=sample_path).build()
        built = os.path.exists(sample_path) and os.path.getsize(sample_path) > 0
        checks.append(Check("build", "표본 문서 생성", True, built,
                            os.path.relpath(sample_path, BASE_DIR) if built
                            else "파일이 생성되지 않음"))
    except Exception as e:                      # noqa: BLE001
        checks.append(Check("build", "표본 문서 생성", True, False,
                            "%s: %s" % (type(e).__name__, e)))
    finally:
        if tmp_txt and os.path.exists(tmp_txt):
            os.remove(tmp_txt)

    if built:
        try:
            _check_output(sample_path, checks)
        except Exception as e:                  # noqa: BLE001
            checks.append(Check("recheck", "산출물 재검사", True, False,
                                "%s: %s" % (type(e).__name__, e)))
        if not keep_sample:
            os.remove(sample_path)
            sample_path = None
    else:
        sample_path = None

    return checks, sample_path, info


def checks_passed(checks):
    return all(c.ok for c in checks if c.required)


# ─────────────────────────────────────────────────────────────────────
# 3단계 — 접수 / 승인 / 반려
# ─────────────────────────────────────────────────────────────────────

def add_template(src_path, note=""):
    """새 양식을 요청템플릿/ 으로 받아들인다. templates/ 로는 바로 못 간다."""
    _ensure_dirs()
    if not os.path.exists(src_path):
        raise IOError("파일이 없습니다: %s" % src_path)
    name = os.path.basename(src_path)
    if not name.lower().endswith(".hwpx"):
        raise ValueError("HWPX 양식만 등록할 수 있습니다: %s" % name)

    dest = os.path.join(PENDING_DIR, name)
    if os.path.abspath(src_path) != os.path.abspath(dest):
        shutil.copy2(src_path, dest)

    reg = load_registry()
    entry = reg.get(name, {})
    entry.update({"이름": name, "상태": STATUS_PENDING, "위치": "요청템플릿",
                  "해시": file_hash(dest), "접수일시": _now(), "비고": note})
    reg[name] = entry
    save_registry(reg)
    return dest, entry


def record_verification(name, checks, info, sample_path):
    """검증 결과를 registry에 남긴다. 상태는 통과 여부에 따라 갈린다."""
    reg = load_registry()
    entry = reg.get(name, {"이름": name})
    passed = checks_passed(checks)

    # 이미 승인되어 templates/ 에서 쓰이고 있는 양식을 다시 검증했을 때,
    # 통과했다면 승인 상태를 그대로 둔다. 재검증이 승인을 취소해서는 안 된다.
    # 반대로 실패했다면 승인 상태라도 실패로 내린다 — 쓰면 안 되는 양식이다.
    already_approved = os.path.exists(os.path.join(APPROVED_DIR, name))
    if passed and (already_approved or entry.get("상태") == STATUS_APPROVED):
        new_status = STATUS_APPROVED
    else:
        new_status = STATUS_VERIFIED if passed else STATUS_FAILED

    entry.update({
        "상태": new_status,
        "검증일시": _now(),
        "검증결과": [c.as_dict() for c in checks],
        "표본문서": os.path.relpath(sample_path, BASE_DIR) if sample_path else None,
    })
    if info:
        entry["분석"] = info
        entry["해시"] = info["해시"]
    reg[name] = entry
    save_registry(reg)
    return passed


def approve_template(name, by="", note=""):
    """휴먼 검증까지 끝난 양식을 templates/ 로 옮긴다.

    AI 검증을 통과하지 않았으면 옮기지 않는다. 사람의 승인은 AI 검증을
    건너뛰는 수단이 아니라 그 위에 얹는 마지막 관문이다.
    """
    if not name.lower().endswith(".hwpx"):
        name += ".hwpx"
    reg = load_registry()
    entry = reg.get(name)
    if entry is None:
        raise KeyError("등록되지 않은 양식입니다: %s" % name)
    if entry.get("상태") not in (STATUS_VERIFIED, STATUS_APPROVED):
        raise ValueError("AI 검증을 통과하지 않았습니다(현재: %s). 먼저 verify 를 실행하십시오."
                         % entry.get("상태"))

    src = os.path.join(PENDING_DIR, name)
    dest = os.path.join(APPROVED_DIR, name)
    if os.path.exists(src):
        if os.path.exists(dest):
            os.remove(dest)
        shutil.move(src, dest)
    elif not os.path.exists(dest):
        raise IOError("양식 파일을 찾을 수 없습니다: %s" % name)

    entry.update({"상태": STATUS_APPROVED, "위치": "templates", "승인일시": _now(),
                  "승인자": by, "승인비고": note, "해시": file_hash(dest)})
    reg[name] = entry
    save_registry(reg)
    return dest


def reject_template(name, reason=""):
    if not name.lower().endswith(".hwpx"):
        name += ".hwpx"
    reg = load_registry()
    entry = reg.get(name, {"이름": name})
    entry.update({"상태": STATUS_REJECTED, "반려일시": _now(), "반려사유": reason})
    reg[name] = entry
    save_registry(reg)
    return entry


def list_templates():
    """승인본과 요청본을 한꺼번에 훑는다. registry에 없는 파일도 찾아낸다."""
    _ensure_dirs()
    reg = load_registry()
    rows = []
    for d, where in ((APPROVED_DIR, "templates"), (PENDING_DIR, "요청템플릿")):
        for f in sorted(os.listdir(d)):
            if not f.lower().endswith(".hwpx"):
                continue
            e = reg.get(f, {})
            status = e.get("상태")
            if not status:
                # registry에 없는데 templates/ 에 있는 것은 이 기능이 생기기 전부터
                # 쓰던 양식이다. 실제로 쓰이고 있으므로 승인본으로 본다.
                status = STATUS_APPROVED if where == "templates" else STATUS_PENDING
            rows.append({"이름": f, "위치": where, "상태": status,
                         "검증일시": e.get("검증일시"), "승인자": e.get("승인자"),
                         "계층검출수": (e.get("분석") or {}).get("계층검출수")})
    return rows


# ─────────────────────────────────────────────────────────────────────
# 공유 — 양식 + 프로그램만 묶어 내보내기
# ─────────────────────────────────────────────────────────────────────

# 꾸러미에 담을 것. 받는 쪽이 **바로 쓸 수 있어야** 하므로 빠뜨리면 안 되는
# 것부터 적는다. table_builder 는 unified_hwpx_builder 가 첫 줄에서 부르므로
# 빠지면 꾸러미가 import 에서 죽는다.
SHARE_FILES = [
    "사용설명서.md",                      # 받는 쪽이 가장 먼저 볼 것
    "AGENTS.md",
    "core/__init__.py",
    "core/unified_hwpx_builder.py",
    "core/table_builder.py",
    "core/template_registry.py",
    "core/document_extractor.py",
    # 만든 문서를 재서 확인하는 도구
    "dev_scripts/hwp_render.py",
    "dev_scripts/measure_from_pdf.py",
    "dev_scripts/defect_report.py",
    "dev_scripts/calibration/template_geometry.json",
    # 조판된 HWPX에서 원고를 되뽑는다. 한 양식으로 만든 문서를 다른 양식으로
    # 옮기려면 원고가 있어야 하는데, 없는 경우가 흔하다.
    "dev_scripts/hwpx_to_manuscript.py",
    # 글머리표 기호의 실제 폭을 재는 자. 새 양식이 다른 기호를 쓰면
    # AUTOBULLET_GLYPH_EM 에 없다는 경고가 뜨고, 그때 이것을 돌린다.
    "dev_scripts/measure_bullet_width.py",
    # 꼬리(짧은 마지막 줄)를 렌더에서 찾아 자간으로 올린다 — AGENTS 10-12·10-13
    "dev_scripts/fix_widows.py",
    "dev_scripts/apply_measured_widows.py",
    # 폭 모델 상수를 실측에 맞춘다 — AGENTS 10 장
    "dev_scripts/check_line_model.py",
    "dev_scripts/calibration/line_break_cases.json",
    # 갈린 표를 앞 그림으로 앉힌다 — AGENTS 10-10·10-11
    "dev_scripts/표분할_그림조절.py",
    "dev_scripts/그림_여백잘라.py",
    # 양식의 계층 들여쓰기를 고친다
    "dev_scripts/fix_template_levels.py",
    # 규칙과 절차
    "docs/조판_오차_보정.md",
    "docs/양식_등록_절차.md",
    "docs/표_서식_규칙.md",
    "docs/줄바꿈_정렬_처리절차.md",
]


# 장기기억은 2026-09-21 에 이 저장소 밖(../RAG)으로 나갔다. 그래도 꾸러미
# **안**에서는 예전과 같은 자리에 풀려야 한다 — 설치 안내문과 정책 문서가
# 그 상대경로로 적혀 있고, 스크립트도 제 위치 기준으로 data/ 를 찾는다.
# 그래서 담을 자리는 그대로 두고 가져올 자리만 바꾼다.
_LTM_PREFIX = ".agents/skills/long-term-memory/"


def share_source(rel):
    """꾸러미에 담을 ``rel`` 의 원본이 실제로 어디 있는지 돌려준다.

    ``rel`` 은 꾸러미 안에서의 자리이지 이 저장소에서의 자리가 아니다.
    """
    if rel.startswith(_LTM_PREFIX):
        뒷부분 = rel[len(_LTM_PREFIX):].split("/")
        return os.path.join(_memory_skill_dir(), *뒷부분)
    return os.path.join(BASE_DIR, rel)


def export_bundle(out_zip, include_pending=False):
    """다른 사람에게 넘길 꾸러미를 만든다.

    승인된 양식 + 그 양식을 쓰는 데 필요한 모듈 + 절차 문서만 담는다.
    받는 쪽은 압축을 풀고 templates/ 를 그대로 쓰면 된다.
    """
    _ensure_dirs()
    reg = load_registry()
    added = []
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in SHARE_FILES:
            p = share_source(rel)
            if os.path.exists(p):
                zf.write(p, rel)
                added.append(rel)
        for f in sorted(os.listdir(APPROVED_DIR)):
            if f.lower().endswith(".hwpx"):
                zf.write(os.path.join(APPROVED_DIR, f), "templates/" + f)
                added.append("templates/" + f)
        if include_pending:
            for f in sorted(os.listdir(PENDING_DIR)):
                if f.lower().endswith(".hwpx"):
                    zf.write(os.path.join(PENDING_DIR, f), "요청템플릿/" + f)
                    added.append("요청템플릿/" + f)
        share_reg = {k: v for k, v in reg.items()
                     if v.get("상태") == STATUS_APPROVED or include_pending}
        zf.writestr("templates/_registry.json",
                    json.dumps(share_reg, ensure_ascii=False, indent=2, sort_keys=True))
        added.append("templates/_registry.json")

        # 받는 쪽이 압축을 풀자마자 확인할 수 있도록 안내와 예제, 확인
        # 스크립트를 함께 넣는다. 프로그램만 보내면 무엇부터 해야 하는지
        # 알 수 없다.
        try:
            from core import bundle_extras as extra
        except ImportError:
            import bundle_extras as extra
        for name, text in (("설치_안내.md", extra.INSTALL_NOTE),
                           ("예제/원고_예시.txt", extra.SAMPLE_MANUSCRIPT),
                           ("설치확인.py", extra.SMOKE_TEST)):
            zf.writestr(name, text)
            added.append(name)
    return added


# ─────────────────────────────────────────────────────────────────────
# 명령줄
# ─────────────────────────────────────────────────────────────────────

def _print_checks(checks):
    for c in checks:
        print(str(c))
    req_fail = [c for c in checks if c.required and not c.ok]
    warn = [c for c in checks if not c.required and not c.ok]
    print("")
    if req_fail:
        print("  ▶ AI 검증 실패 — 필수 %d건 미통과" % len(req_fail))
    else:
        print("  ▶ AI 검증 통과%s" % (" (경고 %d건)" % len(warn) if warn else ""))


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="template_registry", description="양식 등록·검증")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("add", help="새 양식을 요청템플릿/ 으로 접수")
    p.add_argument("path")
    p.add_argument("--note", default="")

    p = sub.add_parser("analyze", help="구조만 분석해서 보여주기")
    p.add_argument("name")

    p = sub.add_parser("verify", help="AI 자체 검증 + 휴먼 확인용 표본 문서 생성")
    p.add_argument("name")

    p = sub.add_parser("approve", help="휴먼 확인 후 templates/ 로 이동")
    p.add_argument("name")
    p.add_argument("--by", default="")
    p.add_argument("--note", default="")

    p = sub.add_parser("reject", help="반려 처리")
    p.add_argument("name")
    p.add_argument("--reason", default="")

    sub.add_parser("list", help="양식 목록과 상태")

    p = sub.add_parser("export", help="공유용 꾸러미 만들기")
    p.add_argument("out")
    p.add_argument("--include-pending", action="store_true")

    args = ap.parse_args(argv)
    _ensure_dirs()

    if args.cmd == "add":
        dest, _ = add_template(args.path, args.note)
        print("[접수] %s" % os.path.relpath(dest, BASE_DIR))
        print('       다음: python -m core.template_registry verify "%s"'
              % os.path.basename(dest))

    elif args.cmd == "analyze":
        path = find_template(args.name)
        if not path:
            print("[!] 양식을 찾을 수 없습니다: %s" % args.name)
            return 1
        print(json.dumps(analyze_template(path), ensure_ascii=False, indent=2))

    elif args.cmd == "verify":
        path = find_template(args.name)
        if not path:
            print("[!] 양식을 찾을 수 없습니다: %s" % args.name)
            return 1
        print("[검증] %s" % os.path.relpath(path, BASE_DIR))
        checks, sample, info = verify_template(path)
        _print_checks(checks)
        passed = record_verification(os.path.basename(path), checks, info, sample)
        if passed and sample:
            print("")
            print("  다음은 사람이 확인할 차례입니다.")
            print("  1) 아래한글로 여십시오: %s" % os.path.relpath(sample, BASE_DIR))
            print("  2) □/ㅇ/-/* 의 열이 맞는지, 두 번째 줄이 첫 줄과 같은 열에서")
            print("     시작하는지 확인하십시오.")
            print('  3) 이상 없으면: python -m core.template_registry approve "%s" --by <이름>'
                  % os.path.basename(path))
        return 0 if passed else 1

    elif args.cmd == "approve":
        try:
            dest = approve_template(args.name, args.by, args.note)
        except (KeyError, ValueError, IOError) as e:
            print("[!] %s" % e)
            return 1
        print("[승인] templates/ 로 이동: %s" % os.path.basename(dest))

    elif args.cmd == "reject":
        reject_template(args.name, args.reason)
        print("[반려] %s — %s" % (args.name, args.reason))

    elif args.cmd == "list":
        rows = list_templates()
        if not rows:
            print("등록된 양식이 없습니다.")
            return 0
        print("%-30s %-12s %-10s %s" % ("이름", "위치", "상태", "계층"))
        print("-" * 70)
        for r in rows:
            lv = "%s/4" % r["계층검출수"] if r["계층검출수"] is not None else "-"
            print("%-30s %-12s %-10s %s" % (r["이름"], r["위치"], r["상태"], lv))

    elif args.cmd == "export":
        added = export_bundle(args.out, args.include_pending)
        print("[내보내기] %s (%d개 항목)" % (args.out, len(added)))
        for a in added:
            print("   - %s" % a)
    else:
        ap.print_help()
    return 0


if __name__ == "__main__":
    import sys
    sys.path.insert(0, BASE_DIR)
    sys.exit(main())
