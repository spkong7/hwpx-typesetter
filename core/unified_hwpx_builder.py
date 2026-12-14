#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
공공 보고서 HWPX 통합 순정 빌더 (unified_hwpx_builder.py)
- 지원 템플릿:
  1) 표지형_양식.hwpx (다중 섹션 / 표지+본문)
  2) 단일형_양식.hwpx (단일 섹션 / 본문만)
  3) 표지형_양식_B.hwpx (다중 섹션 / 표지+본문, 다른 서식)
  4) 단일형_양식_C.hwpx (단일 섹션 / 본문만, 다른 서식)
- 모든 양식은 공통 표준 조판 규격을 100% 동일하게 따르며, 양식별 고유 이미지(BinData)만 그대로 보존합니다.
  * □ 대제목: 로마자/순번 완전 제거, 순수 대제목
  * ㅇ, -, * 항목: 1칸씩 계단식 들여쓰기 & 1행 첫 글자 == 2행 첫 글자 1:1 수직선 정렬 (Hanging Indent)
  * 제목 제외 전 문단 양쪽 정렬 (JUSTIFY) & BREAK_WORD & 임의 강조(볼드) 절대 금지
"""

import os
import sys
import re
import datetime
import zipfile
import copy
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

try:
    from core import table_builder
except ImportError:      # 스크립트로 직접 부를 때
    import table_builder

HP_NS = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HS_NS = "http://www.hancom.co.kr/hwpml/2011/section"
HH_NS = "http://www.hancom.co.kr/hwpml/2011/head"
HC_NS = "http://www.hancom.co.kr/hwpml/2011/core"
HP_NS_SWITCH = "http://www.hancom.co.kr/hwpml/2011/paragraph"


class UnifiedHwpxBuilder:
    def __init__(self, template_path, data_path="1_analyzed_structured.txt", output_path=None,
                 widow_overrides=None, blank_suppress=None):
        self.template_path = template_path
        self.data_path = data_path
        # 렌더링을 보고 정한 문단별 자간. 추정 대신 실제 결과로 잡은 값이라
        # 있으면 계산값보다 우선한다. dev_scripts/fix_widows.py 가 채운다.
        # 문단별 자간은 원고 옆의 "<원고이름>.자간.json" 에서도 읽는다. 손으로
        # 넘기기만 하면 재생성할 때 빠뜨려 꼬리가 되살아난다(실제로 그랬다).
        self.widow_overrides = dict(self._load_widow_file(data_path))
        self.widow_overrides.update(widow_overrides or {})
        # 쪽 첫 줄이 빈 줄이 되는 자리. 그 대제목 앞의 빈 줄을 넣지 않는다.
        # 어느 자리가 그런지는 렌더링해야 알 수 있어 밖에서 받는다.
        self.blank_suppress = set(blank_suppress or ())
        # 앞 쪽에 머리행만 남기고 갈린 표. 그런 표는 제목부터 다음 쪽으로
        # 넘긴다(AGENTS.md 10-11). 어느 표가 그런지는 렌더해야 알 수 있어
        # 원고 옆의 "<원고이름>.쪽나눔.json" 에서 읽는다.
        self.page_break_before = set(self._load_page_break_file(data_path))
        # 원고에서 읽어 온 표제부 정보(소속, 연락처 등). parse_data 가 채운다.
        self.meta = {}

        if output_path is None:
            base = os.path.splitext(os.path.basename(template_path))[0]
            self.output_path = f"output_docs/1_{base}_완성본.hwpx"
        else:
            self.output_path = output_path

    @staticmethod
    def _load_page_break_file(data_path):
        """원고 옆의 쪽나눔 지정 파일(표 제목 목록). 없으면 빈 것."""
        if not data_path:
            return []
        path = os.path.splitext(data_path)[0] + ".쪽나눔.json"
        if not os.path.exists(path):
            return []
        try:
            import json
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            print(f"[*] 쪽나눔 지정 {len(data)}개를 원고 옆에서 읽었습니다: "
                  f"{os.path.basename(path)}")
            return data
        except (OSError, ValueError) as e:                 # noqa: BLE001
            print(f"[!] 쪽나눔 지정 파일을 읽지 못했습니다({e}) — 건너뜁니다")
            return []

    @staticmethod
    def _load_widow_file(data_path):
        """원고 옆의 자간 지정 파일. 없으면 빈 것."""
        if not data_path:
            return {}
        path = os.path.splitext(data_path)[0] + ".자간.json"
        if not os.path.exists(path):
            return {}
        try:
            import json
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            print(f"[*] 자간 지정 {len(data)}개를 원고 옆에서 읽었습니다: "
                  f"{os.path.basename(path)}")
            return data
        except Exception as exc:             # noqa: BLE001
            print(f"[!] 자간 지정 파일을 읽지 못했습니다({exc}): {path}")
            return {}

    # 원고 첫머리에 "소속 : ...", "연락처 : ..." 처럼 적어 두면 표제부에 채운다.
    # 안내어가 긴 것부터 둔다. "소제목"을 "제목"보다 먼저 바꾸지 않으면
    # "소제목"의 뒷부분만 치환되어 글자가 깨진다.
    META_KEYS = ("소제목", "연락처", "작성자", "소속", "부서", "성명")

    LEVEL_ORDER = ("level0", "level1", "level2", "level3")

    @staticmethod
    def _clone_para_pr(hdr_root, base_id):
        """문단서식 하나를 복제해 새 번호로 등록하고 그 번호를 돌려준다."""
        props = hdr_root.find(f".//{{{HH_NS}}}paraProperties")
        base = next((pp for pp in hdr_root.findall(f".//{{{HH_NS}}}paraPr")
                     if pp.attrib.get("id") == str(base_id)), None)
        if base is None or props is None:
            return None
        ids = [int(pp.attrib["id"]) for pp in props.findall(f"{{{HH_NS}}}paraPr")
               if pp.attrib.get("id", "").isdigit()]
        new_id = str(max(ids) + 1 if ids else 0)
        new = copy.deepcopy(base)
        new.set("id", new_id)
        props.append(new)
        props.set("itemCnt", str(len(props.findall(f"{{{HH_NS}}}paraPr"))))
        return new_id

    def _fill_missing_levels(self, hdr_root, p_profile, detected):
        """예시행이 없는 레벨의 서식을 이 양식 안에서 만들어 낸다.

        예전에는 검출 실패한 레벨이 내장 기본 프로파일에 남아 있는 **다른
        양식의** 문단서식 번호를 그대로 썼다. 번호가 같아도 가리키는 서식은
        전혀 다르므로, 세부항목이 20pt 제목 서식으로 나오거나 소항목 여백이
        0이 되는 식으로 조용히 망가졌다.

        이 양식에서 가장 가까운 상위 레벨의 서식을 복제해 쓴다. 들여쓰기는
        복제본에 선행 공백 정보가 없으므로 내장 기본값(□0·ㅇ1·-3·*5)이
        적용된다 — "정의가 없으면 유사 양식을 따른다"가 실제로 동작하는 곳이다.
        """
        for i, lvl in enumerate(self.LEVEL_ORDER):
            if lvl in detected:
                continue
            donor = next((self.LEVEL_ORDER[j] for j in range(i - 1, -1, -1)
                          if self.LEVEL_ORDER[j] in detected), None)
            if donor is None:
                donor = next((self.LEVEL_ORDER[j] for j in range(i + 1, 4)
                              if self.LEVEL_ORDER[j] in detected), None)
            if donor is None:
                continue
            new_id = self._clone_para_pr(hdr_root, p_profile[donor]["paraPr"])
            if new_id is None:
                continue
            p_profile[lvl] = {"paraPr": new_id, "charPr": p_profile[donor]["charPr"]}
            print(f"[!] {lvl} 예시행이 없어 {donor} 서식을 복제해 만듭니다 "
                  f"(paraPr{new_id}) — 기본 들여쓰기가 적용됩니다")
        return p_profile

    # 절 이름이 스스로 순서를 달고 있는지 알아보는 자. '1.', '2-1.', 'Ⅲ.',
    # '제3장', '가.' 처럼 쓰인 것들을 본다.
    # 숫자 뒤에는 반드시 점이나 괄호가 와야 한다. 그러지 않으면
    # "10년 계획" 같은 제목을 번호가 붙은 것으로 잘못 본다.
    _ALREADY_NUMBERED = re.compile(
        r"^\s*(?:\d+(?:[-.]\d+)*\s*[.)]"           # 1.  1-2.  3)
        r"|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+\s*[.)]?"                 # Ⅰ.  Ⅳ
        r"|[IVX]{1,4}\s*[.)]"                        # I.  IV)
        r"|제\s*\d+\s*[장절편]"                       # 제3장
        r"|[가나다라마바사아자차카타파하]\s*[.)]"            # 가.  나)
        r")\s*")

    @classmethod
    def chapter_label(cls, number, title):
        """절 표제부에 넣을 이름. '1. 추진 배경 및 필요성'.

        절 이름이 이미 순서를 달고 있으면 그대로 둔다. 원고에서 옮겨 온
        이름에 '4. 인공위성 제작'처럼 번호가 붙어 있는데 여기서 또 붙이면
        'Ⅳ. 4. 인공위성 제작'이 된다.
        """
        title = (title or "").strip()
        if cls._ALREADY_NUMBERED.match(title):
            return title
        return f"{number}. {title}"

    # 절 띠와 참고1 띠는 서로 다른 표라 높이가 다르다. 같은 빈 줄을 넣어도
    # 눈에 보이는 간격이 이만큼(HWPUNIT) 벌어져, 절 띠 쪽에서 깎아 맞춘다.
    BAND_SPACER_TRIM = 400            # 4pt

    def _band_trim(self):
        """이 양식에서 절 띠 아래 빈 줄을 깎을 높이(HWPUNIT)."""
        try:
            import json
            with open(self._GEOMETRY_PATH, encoding="utf-8") as f:
                geo = json.load(f)
            entry = geo.get(os.path.basename(self.template_path)) or {}
            if entry.get("band_spacer_trim_hwpunit") is not None:
                return int(entry["band_spacer_trim_hwpunit"])
        except Exception:                    # noqa: BLE001
            pass
        return self.BAND_SPACER_TRIM

    def _trim_band_spacer(self, hdr_root, spacer):
        """빈 줄의 **높이**를 깎는다. 글자 크기가 아니라 높이가 기준이다.

        빈 문단의 높이 = 글자 크기 x 줄간격 이므로, 높이를 4pt 줄이려면
        글자 크기는 4 / 줄간격 만큼 줄여야 한다. 줄간격이 160%면 2.5pt 다.
        """
        para_pr, char_pr = spacer
        trim = self._band_trim()
        if not trim:
            return spacer
        spacing = self._line_spacing(hdr_root, para_pr) or 100
        base = 0
        for cp in hdr_root.findall(f".//{{{HH_NS}}}charPr"):
            if cp.attrib.get("id") == str(char_pr):
                base = int(cp.attrib.get("height", "0") or 0)
                break
        if not base:
            return spacer
        want = max(100, base - round(trim * 100 / spacing))
        new_cp = table_builder.clone_char_pr(hdr_root, char_pr, height=want)
        return (para_pr, new_cp or char_pr)

    @staticmethod
    def _band_spacer(files, is_full):
        """참고1 표제부 아래에 양식이 둔 빈 문단의 서식을 찾는다.

        절 표제부 아래를 얼마나 띄울지는 **양식이 이미 답을 갖고 있다.**
        참고1 쪽이 그 모양이다 — 띠 다음에 15pt 짜리 빈 문단 하나. 숫자를
        새로 정하지 말고 그 서식을 그대로 가져다 쓴다.

        반환: (paraPr, charPr) 또는 None
        """
        name = ("Contents/section2.xml" if is_full else "Contents/section1.xml")
        if name not in files:
            return None
        try:
            root = ET.fromstring(files[name])
        except ET.ParseError:
            return None
        for child in list(root)[:4]:
            if child.tag != f"{{{HP_NS}}}p":
                continue
            if child.find(f".//{{{HP_NS}}}tbl") is not None:
                continue                      # 띠 자체는 건너뛴다
            text = "".join(t.text or "" for t in child.iter(f"{{{HP_NS}}}t")).strip()
            runs = child.findall(f"{{{HP_NS}}}run")
            if not text and runs:             # 띠 다음의 빈 문단
                return (child.attrib.get("paraPrIDRef"),
                        runs[0].attrib.get("charPrIDRef"))
        return None

    @staticmethod
    def _title_band(header_children):
        """표제부에서 제목 띠(표가 든 문단)와 나머지를 갈라 낸다.

        띠는 절마다 새로 찍고, 소속·연락처처럼 문서 전체에 걸리는 줄은
        맨 앞에 한 번만 둔다. 절마다 되풀이하면 연락처가 여섯 번 나온다.
        """
        band, rest = None, []
        for child in header_children:
            if band is None and child.find(f".//{{{HP_NS}}}tbl") is not None:
                band = child
            else:
                rest.append(child)
        return band, rest

    @classmethod
    def _chapter_header(cls, band, old_title, new_title, page_break):
        """제목 띠를 복제해 절 이름을 넣고, 필요하면 쪽을 넘긴다."""
        copy_band = copy.deepcopy(band)
        for lsa in copy_band.findall(f".//{{{HP_NS}}}linesegarray"):
            for parent in copy_band.iter():
                if lsa in list(parent):
                    parent.remove(lsa)
        filled = False
        for t in copy_band.iter(f"{{{HP_NS}}}t"):
            if t.text and old_title and old_title in t.text:
                t.text = t.text.replace(old_title, new_title)
                filled = True
        if not filled:                      # 제목 자리를 못 찾으면 첫 글자리에 넣는다
            first = next(iter(copy_band.iter(f"{{{HP_NS}}}t")), None)
            if first is not None:
                first.text = new_title
        if page_break:
            copy_band.set("pageBreak", "1")
        return copy_band

    def _measured_subtitle_indent(self):
        """이 양식에 대해 실측해 둔 '- ' 접두 폭(글자 크기의 배수). 없으면 None."""
        try:
            import json
            with open(self._GEOMETRY_PATH, encoding="utf-8") as f:
                geo = json.load(f)
        except Exception:                    # noqa: BLE001
            return None
        entry = geo.get(os.path.basename(self.template_path)) or {}
        return entry.get("subtitle_indent_em")

    def _hang_dashed_lines(self, root, hdr_root, sizes):
        """'-' 로 시작하는 표제부 줄이 접힐 때 다음 줄을 첫 글자에 맞춘다.

        소제목은 양식에서 "- 부제" 꼴로 적힌다. 그대로 두면 접힌 줄이 '-'
        자리에서 시작해 첫 글자와 어긋난다.

            - 국민에게 친절하고, 국민과 함께하는, 국민의 유능한
            AI 정부로 대전환            ← '-' 와 같은 열. 어긋나 보인다

        본문의 내어쓰기와 같은 방법을 쓴다. 첫 줄은 left 에서 시작하고 접힌
        줄은 left + |intent| 에서 시작하므로, intent 를 '- ' 의 폭만큼 음수로
        준다. 문단서식은 다른 문단과 함께 쓰므로 복제해서 이 문단에만 건다.
        """
        cls = type(self)
        measured = self._measured_subtitle_indent()
        fixed = 0
        # 표제부 안의 줄만 고친다. 본문의 소항목('- ...')은 이미 제 나름의
        # 내어쓰기를 받으므로 여기서 또 건드리면 열이 어긋난다. 표제부는
        # 표 안에 있으므로 칸(tc) 안에 든 문단으로 한정한다.
        inside_cell = {p for tc in root.iter(f"{{{HP_NS}}}tc")
                       for p in tc.iter(f"{{{HP_NS}}}p")}
        for para in inside_cell:
            runs = para.findall(f"{{{HP_NS}}}run")
            text = "".join(t.text or "" for t in para.iter(f"{{{HP_NS}}}t"))
            if not re.match(r"^\s*-\s*\S", text) or len(text.strip()) < 8:
                continue
            base = para.attrib.get("paraPrIDRef")
            if base is None:
                continue
            em = max((sizes.get(r.attrib.get("charPrIDRef"), 0) for r in runs), default=0)
            if not em:
                continue
            # 접두 폭은 **재서 정한다.** 본문 기준(반각 0.48em)으로 어림했더니
            # 8.4pt 어긋났다 — 이 양식의 표제부 글꼴은 붙임표가 0.74em 으로
            # 넓고, 양식 글에 앞 공백까지 들어 있었다. 글꼴마다 다르므로
            # 실측값을 양식별로 적어 두고, 없는 양식만 어림값으로 채운다.
            ratio = measured if measured else (0.5 + cls.SPACE_RATIO)
            prefix = round(em * ratio)
            new_id = cls._clone_para_pr(hdr_root, base)
            if new_id is None:
                continue
            for pp in hdr_root.findall(f".//{{{HH_NS}}}paraPr"):
                if pp.attrib.get("id") != new_id:
                    continue
                for branch, k in ((f".//{{{HP_NS}}}case", 1), (f".//{{{HP_NS}}}default", 2)):
                    for el in pp.findall(branch):
                        for m in el.findall(f"{{{HH_NS}}}margin"):
                            it = m.find(f"{{{HC_NS}}}intent")
                            if it is None:
                                it = ET.SubElement(m, f"{{{HC_NS}}}intent")
                                it.set("unit", "HWPUNIT")
                            it.set("value", str(-prefix * k))
                break
            para.set("paraPrIDRef", new_id)
            fixed += 1
        if fixed:
            how = "실측 %.3fem" % measured if measured else "어림 %.2fem" % (0.5 + cls.SPACE_RATIO)
            print(f"[*] '-' 로 시작하는 표제부 줄 {fixed}개에 내어쓰기를 걸었습니다({how})")
        return fixed

    @classmethod
    def _tighten_title(cls, body_root, hdr_root, title, cache, sizes, body_width):
        """표제부에 들어간 제목이 짧은 꼬리를 남기면 자간을 좁혀 끌어올린다."""
        if not title:
            return
        parent = {c: p for p in body_root.iter() for c in p}

        for run in body_root.findall(f".//{{{HP_NS}}}run"):
            text = "".join(t.text or "" for t in run.findall(f"{{{HP_NS}}}t"))
            if title not in text:
                continue

            # 제목이 표 칸 안에 있으면 그 칸의 너비가 곧 쓸 수 있는 폭이다.
            avail, node = body_width, run
            while node in parent:
                node = parent[node]
                if node.tag == f"{{{HP_NS}}}tc":
                    sz = node.find(f"{{{HP_NS}}}cellSz")
                    if sz is not None and (sz.attrib.get("width") or "").isdigit():
                        avail = int(sz.attrib["width"])
                    break

            em = sizes.get(run.attrib.get("charPrIDRef"), 1500)
            기본 = cls._base_spacing(hdr_root, run.attrib.get("charPrIDRef"))
            sp = cls._widow_spacing(text, em, avail, 하한이면포기=True, 기본자간=기본)
            if sp:
                run.set("charPrIDRef", cls._spaced_char_pr(
                    hdr_root, cache, run.attrib.get("charPrIDRef"), sp))
                print(f"[*] 표제부 제목 자간 {sp}% (폭 {avail}, {em/100:g}pt)")

    _GEOMETRY_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                  "dev_scripts", "calibration", "template_geometry.json")

    def _measured_column_right(self):
        """이 양식에 대해 실측해 둔 본문 오른쪽 끝(HWPUNIT). 없으면 None."""
        try:
            import json
            with open(self._GEOMETRY_PATH, encoding="utf-8") as f:
                geo = json.load(f)
        except Exception:                    # noqa: BLE001
            return None
        entry = geo.get(os.path.basename(self.template_path))
        return entry.get("column_right") if entry else None

    def _body_width(self, body_root):
        """본문에 글자가 들어갈 수 있는 가로 폭(HWPUNIT).

        페이지 폭에서 여백을 빼면 될 것 같지만 실제와 다르다. 단일형 양식 A은
        계산값 53,859 인데 렌더된 결과의 오른쪽 끝은 54,602 였다(743 차이).
        실측해 둔 양식은 그 값을 쓰고, 없으면 계산값으로 돌아간다.
        """
        measured = self._measured_column_right()
        if measured:
            left = 0
            sec0 = body_root.find(f".//{{{HP_NS}}}secPr")
            if sec0 is not None:
                page0 = sec0.find(f".//{{{HP_NS}}}pagePr")
                m0 = page0.find(f"{{{HP_NS}}}margin") if page0 is not None else None
                if m0 is not None:
                    left = int(m0.attrib.get("left", 0)) + int(m0.attrib.get("gutter", 0))
            return measured - left

        sec = body_root.find(f".//{{{HP_NS}}}secPr")
        if sec is None:
            return 0
        page = sec.find(f".//{{{HP_NS}}}pagePr")
        if page is None:
            return 0
        m = page.find(f"{{{HP_NS}}}margin")
        w = int(page.attrib.get("width", "0") or 0)
        if m is None:
            return w
        return w - int(m.attrib.get("left", 0)) - int(m.attrib.get("right", 0))                  - int(m.attrib.get("gutter", 0))

    @staticmethod
    def _line_spacing(hdr_root, para_pr_id):
        """문단서식의 줄간격(%). 못 읽으면 양식에서 흔한 160%로 본다."""
        for pp in hdr_root.findall(f".//{{{HH_NS}}}paraPr"):
            if pp.attrib.get("id") != str(para_pr_id):
                continue
            for ls in pp.iter(f"{{{HH_NS}}}lineSpacing"):
                if ls.attrib.get("type") == "PERCENT":
                    try:
                        return int(ls.attrib.get("value", "160"))
                    except ValueError:
                        break
            break
        return 160

    @staticmethod
    def _drop_section(files, name, hdr_root=None):
        """섹션 파일 하나를 꾸러미에서 들어낸다.

        파일만 지우면 안 된다. content.hpf 의 차례(spine)와 container.rdf 의
        부품 목록이 없는 파일을 가리키게 되어 아래한글이 문서를 열지 못한다.
        가리키는 곳을 함께 지운다.
        """
        if name not in files:
            return False
        files.pop(name)
        sec_id = os.path.splitext(os.path.basename(name))[0]      # section2

        hpf = files.get("Contents/content.hpf")
        if hpf is not None:
            txt = hpf.decode("utf-8")
            txt = re.sub(r'<opf:item\s+id="%s"[^>]*/>' % sec_id, "", txt)
            txt = re.sub(r'<opf:itemref\s+idref="%s"[^>]*/>' % sec_id, "", txt)
            files["Contents/content.hpf"] = txt.encode("utf-8")

        rdf = files.get("META-INF/container.rdf")
        if rdf is not None:
            txt = rdf.decode("utf-8")
            # "이 문서가 이 파일을 가진다"는 줄과, 그 파일이 무엇인지 밝히는 묶음
            txt = re.sub(r'<rdf:Description rdf:about="">(?:(?!</rdf:Description>).)*?'
                         r'rdf:resource="%s"[^>]*/>\s*</rdf:Description>' % re.escape(name),
                         "", txt, flags=re.S)
            txt = re.sub(r'<rdf:Description rdf:about="%s">.*?</rdf:Description>'
                         % re.escape(name), "", txt, flags=re.S)
            files["META-INF/container.rdf"] = txt.encode("utf-8")

        # 머리글이 "이 문서는 섹션이 몇 개다"라고 적어 둔다(secCnt). 줄이지
        # 않으면 아래한글이 없는 섹션을 찾다가 문서를 열지 못하고 빈 쪽 하나만
        # 내놓는다. 파일과 차례만 지우고 이것을 빠뜨려 실제로 그렇게 됐다.
        # 머리글은 build() 끝에서 다시 쓰이므로 바이트가 아니라 트리를 고친다.
        if hdr_root is not None and hdr_root.attrib.get("secCnt", "").isdigit():
            hdr_root.set("secCnt", str(max(1, int(hdr_root.attrib["secCnt"]) - 1)))
        return True

    @classmethod
    def _keep_with_next_para_pr(cls, hdr_root, cache, base_id):
        """다음 문단과 떨어지지 않는 문단서식을 만들어 재사용한다.

        표 제목이 쪽 끝에 남고 표가 다음 쪽으로 넘어가면 제목만 덩그러니
        남는다. 아래한글 문단모양의 "다음 문단과 함께"(keepWithNext)를 켜면
        둘이 들어갈 자리가 없을 때 제목까지 다음 쪽으로 넘어간다.
        """
        key = ("keep", str(base_id))
        if key in cache:
            return cache[key]
        new_id = cls._clone_para_pr(hdr_root, base_id)
        if new_id is None:
            return str(base_id)
        for pp in hdr_root.findall(f".//{{{HH_NS}}}paraPr"):
            if pp.attrib.get("id") != new_id:
                continue
            bs = pp.find(f"{{{HH_NS}}}breakSetting")
            if bs is None:
                bs = ET.SubElement(pp, f"{{{HH_NS}}}breakSetting")
            bs.set("keepWithNext", "1")
            break
        cache[key] = new_id
        return new_id

    # 묶음 사이를 벌리는 높이(HWPUNIT). 6pt = 600.
    #
    # 예전에는 빈 줄 하나와 같은 높이(15pt x 190% = 2,850)를 썼다. 빈 문단을
    # 여백으로 바꾸면서 "보이던 간격을 그대로 옮긴다"고 정한 값인데, 양식에서
    # 온 값이 아니어서 두 가지가 잘못됐다.
    #   * 사람이 손으로 고칠 때 문단마다 문단 모양을 열어 28.5pt 를 지워야 했다.
    #   * 글머리표 양식은 제 나름의 6pt 를 정해 두었는데 그것을 덮었다.
    # 양식이 말해 주지 않을 때만 쓰는 기본값으로 낮춘다. 여백은 크기와 무관하게
    # 쪽 끝에서 사라지므로, 값을 줄여도 쪽 첫 줄 규칙(10-1)은 그대로 지켜진다.
    BLOCK_GAP_HWPUNIT = 600

    def _block_gap(self):
        """묶음 사이 여백. 양식별 실측이 있으면 그것을 쓴다."""
        try:
            import json
            with open(self._GEOMETRY_PATH, encoding="utf-8") as f:
                geo = json.load(f)
            entry = geo.get(os.path.basename(self.template_path)) or {}
            value = entry.get("block_gap_hwpunit")
            if value:
                return int(value)
        except Exception:                    # noqa: BLE001
            pass
        return self.BLOCK_GAP_HWPUNIT

    @classmethod
    def _gapped_para_pr(cls, hdr_root, cache, base_id, gap):
        """문단 아래 여백만 더한 문단서식을 만들어 재사용한다.

        문단 사이를 벌리려고 빈 문단을 넣으면, 그 빈 문단이 쪽 경계에 걸릴 때
        다음 쪽 맨 위로 넘어가 쪽이 빈 줄로 시작한다. 여백으로 주면 쪽 아래에서
        그대로 사라지고 다음 쪽으로 넘어가지 않는다.
        """
        key = (str(base_id), gap)
        if key in cache:
            return cache[key]
        # 양식이 이미 그만한 아래 여백을 정해 두었으면 그대로 쓴다. 같은 값을
        # 가진 서식을 또 만들면 문단모양 목록만 불어난다.
        for pp in hdr_root.findall(f".//{{{HH_NS}}}paraPr"):
            if pp.attrib.get("id") != str(base_id):
                continue
            for case in pp.findall(f".//{{{HP_NS}}}case"):
                for m in case.findall(f"{{{HH_NS}}}margin"):
                    el = m.find(f"{{{HC_NS}}}next")
                    if el is not None and int(el.attrib.get("value", "0") or 0) >= gap:
                        cache[key] = str(base_id)
                        return str(base_id)
            break
        new_id = cls._clone_para_pr(hdr_root, base_id)
        if new_id is None:
            return str(base_id)
        for pp in hdr_root.findall(f".//{{{HH_NS}}}paraPr"):
            if pp.attrib.get("id") != new_id:
                continue
            # 양식은 case/default 두 분기에 같은 여백을 1:2 로 적어 둔다.
            # 한쪽만 채우면 아래한글이 어느 분기를 읽느냐에 따라 간격이 달라진다.
            for branch, k in ((f".//{{{HP_NS}}}case", 1), (f".//{{{HP_NS}}}default", 2)):
                for el in pp.findall(branch):
                    for m in el.findall(f"{{{HH_NS}}}margin"):
                        nx = m.find(f"{{{HC_NS}}}next")
                        if nx is None:
                            nx = ET.SubElement(m, f"{{{HC_NS}}}next")
                            nx.set("unit", "HWPUNIT")
                        nx.set("value", str(gap * k))
            break
        cache[key] = new_id
        return new_id

    @classmethod
    def _spaced_char_pr(cls, hdr_root, cache, base_id, spacing_pct):
        """자간만 다른 글자서식을 만들어 재사용한다.

        문단마다 새로 만들면 서식이 수십 개로 불어난다. (원본, 자간) 조합을
        캐시해 같은 값은 한 번만 만든다.
        """
        if not spacing_pct:
            return base_id
        key = (str(base_id), spacing_pct)
        if key in cache:
            return cache[key]
        props = hdr_root.find(f".//{{{HH_NS}}}charProperties")
        base = next((cp for cp in hdr_root.findall(f".//{{{HH_NS}}}charPr")
                     if cp.attrib.get("id") == str(base_id)), None)
        if base is None or props is None:
            return base_id
        ids = [int(cp.attrib["id"]) for cp in props.findall(f"{{{HH_NS}}}charPr")
               if cp.attrib.get("id", "").isdigit()]
        new_id = str(max(ids) + 1 if ids else 0)
        new = copy.deepcopy(base)
        new.set("id", new_id)
        sp = new.find(f"{{{HH_NS}}}spacing")
        if sp is None:
            sp = ET.SubElement(new, f"{{{HH_NS}}}spacing")
        for attr in ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user"):
            sp.set(attr, str(spacing_pct))
        props.append(new)
        props.set("itemCnt", str(len(props.findall(f"{{{HH_NS}}}charPr"))))
        cache[key] = new_id
        return new_id

    @staticmethod
    def widow_key(text):
        """문단을 가리키는 열쇠. 공백을 지운 앞부분으로 잡는다."""
        return (text or "").replace(" ", "")[:40]

    # ── 마지막 줄이 몇 글자만 남는 것(외톨이 줄) 방지 ────────────────────
    # 사람이 아래한글에서 Alt+Shift+N 으로 자간을 좁혀 꼬리를 윗줄로 끌어올리는
    # 작업을 대신한다. 줄 나눔을 정확히 재현할 수는 없어서(최소 공백 압축 때문에
    # 실측 대비 낱말 하나 정도 오차가 있다) 예측이 애매할 때는 손대지 않는다.
    WIDOW_MAX_CHARS = 4        # 마지막 줄이 이 글자 수 이하이면 끌어올림 대상
    # 자간 값은 실제 축소율의 1/0.69 배로 부풀어 보인다는 점에 유의한다.
    # -17%는 실제로는 약 12% 축소이고, 그 정도가 눈에 거슬리지 않는 한계였다.
    # 2026-12-03 -17 → -20. 재 보니 -17%로는 3포인트가 모자라 2글자 꼬리가
    # 그대로 남는 줄이 있었다(세계_주요IT이슈 '…공동 / 개발', 실측 -19.6% 필요).
    # -20%까지는 읽는 데 지장이 없고, 그보다 깊으면 글자가 뭉개진다.
    WIDOW_MIN_SPACING = -20    # 이보다 더 좁히지는 않는다. 글자가 뭉개진다.
    WIDOW_TIGHT_NOTICE = -14   # 이보다 깊게 조인 문단은 알려 준다. 근본 해법은
                               # 자간이 아니라 문장을 한두 낱말 줄이는 것이다.
    # 아래 값들은 짐작이 아니라 **아래한글이 그린 결과**에서 잰 것이다.
    # 렌더된 PDF 105줄에서 양쪽 정렬로 늘어나지 않은 56줄만 골라 역산했고
    # 평균 오차는 0.31pt 였다.
    #   재는 방법: python dev_scripts/measure_from_pdf.py <렌더된.pdf>
    #
    # 글자 폭 (글자 크기 대비). 한글은 1.0(전각).
    # 2026-09-01 다시 맞춤. 7종을 그려 4,600여 줄에서 역산하니 여섯 종이
    # 영문 0.54 · 공백 0.36~0.38 로 모였다(평균 오차 0.51~0.60pt).
    # 옛 값(0.48 / 0.33)은 폭을 12%쯤 적게 봐서 "이 줄은 들어간다"고 잘못
    # 판단했고, 그래서 짧은 마지막 줄 10건 중 8건을 눈치도 못 챘다.
    #   재는 법: python dev_scripts/measure_from_pdf.py <렌더된.pdf>
    #            → "글자 폭 실측 : 영문 … · 공백 …" 줄
    # 2026-12-03 다시 맞춤 — 처음 18건은 **모두 한글 문장**이어서 영문계수가
    # 한 번도 검증되지 않았다. 영문이 든 13건을 보태 셋을 함께 맞췄더니
    # 26/31 → 29/31 로 올랐다(AGENTS.md 10-13).
    LATIN_RATIO = 0.52         # 영문·숫자
    SPACE_RATIO = 0.33         # 공백 한 칸
    # 자간이 실제로 폭을 줄이는 정도. 자간 -10%를 줘도 약 7.5%만 줄어든다.
    SPACING_EFFECT = 0.75

    @classmethod
    def _glyph_width(cls, ch, em):
        if ch == " ":
            return em * cls.SPACE_RATIO
        return em if ord(ch) > 0x2E80 else em * cls.LATIN_RATIO

    @classmethod
    def _squeeze_factor(cls, squeeze):
        """자간 %가 폭을 줄이는 비율. 자간이 없으면 1.0."""
        return 1.0 + (squeeze or 0) * cls.SPACING_EFFECT / 100.0

    @classmethod
    def _text_width(cls, text, em, squeeze=None):
        """글의 폭. **양식이 정해 둔 자간까지 넣어서** 잰다.

        예전에는 squeeze 를 받기만 하고 쓰지 않아 늘 자간 0%로 쟀다. 등록된
        양식은 모두 본문 자간이 -5% 여서, 모든 줄을 실제보다 3.65% 넓게 본
        셈이다. 482pt 짜리 줄에서는 17pt — 마지막 낱말 하나가 들어가느냐
        마느냐를 뒤집고도 남는 크기다(AGENTS.md 10-13).
        """
        w = sum(cls._glyph_width(c, em) for c in text)
        return w * cls._squeeze_factor(squeeze)

    @classmethod
    def _wrap_lines(cls, text, em, avail, squeeze=0):
        """낱말 단위로 줄을 나눠 본다. 아래한글의 줄 나눔을 근사한 것."""
        lines, cur = [], ""
        for word in text.split(" "):
            cand = word if not cur else cur + " " + word
            if cls._text_width(cand, em, squeeze) <= avail:
                cur = cand
            else:
                if cur:
                    lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
        return lines

    @classmethod
    def _effective_spacing(cls, hdr_root, char_pr_id, p_profile):
        """**완성된 문서에서** 그 글자서식이 갖게 될 자간(%).

        본문 네 레벨의 자간은 양식이 아니라 빌더가 정한다 — 조판 마지막에
        `CHAR_SPACING`(-5%)을 덮어쓰기 때문이다. 그래서 양식의 header.xml 을
        읽으면 0% 가 나오고, 폭을 그 값으로 재면 모든 줄을 3.65% 넓게 본다.
        줄이 어디서 끊길지 가늠하는 자리에서는 **덮어쓴 뒤의 값**을 써야 한다.
        """
        본문 = {str((p_profile.get("level%d" % i) or {}).get("charPr"))
                for i in range(4)}
        if str(char_pr_id) in 본문:
            return cls.CHAR_SPACING
        return cls._base_spacing(hdr_root, char_pr_id)

    @staticmethod
    def _base_spacing(hdr_root, char_pr_id):
        """그 글자서식이 이미 가진 자간(%). 양식이 정해 둔 값이다."""
        for cp in hdr_root.findall(f".//{{{HH_NS}}}charPr"):
            if cp.attrib.get("id") != str(char_pr_id):
                continue
            sp = cp.find(f"{{{HH_NS}}}spacing")
            if sp is None:
                return 0
            try:
                return int(sp.attrib.get("hangul", 0))
            except ValueError:
                return 0
        return 0

    @staticmethod
    def _para_left(hdr_root, para_pr_id):
        """문단서식의 왼쪽 여백(HWPUNIT)."""
        for pp in hdr_root.findall(f".//{{{HH_NS}}}paraPr"):
            if pp.attrib.get("id") != str(para_pr_id):
                continue
            m = pp.find(f"{{{HH_NS}}}margin") or pp.find(f".//{{{HH_NS}}}margin")
            if m is None:
                return 0
            left = m.find(f"{{{HC_NS}}}left")
            return int(left.attrib.get("value", 0)) if left is not None else 0
        return 0

    # 글머리표가 그리는 기호가 실제로 차지하는 폭(그 기호 글자 크기의 배수).
    # 아래한글의 자간은 이 폭에 곱해지므로 어림으로 두면 첫 줄의 본문 시작과
    # 넘어간 줄이 정확히 그만큼 어긋난다. 아래 값은 그려서 잰 것이다
    # (dev_scripts/measure_bullet_width.py, docs/조판_오차_보정.md §4-17).
    #   윙딩 n(U+F06E) 12pt → 8.937pt = 0.7447em
    #   ◯            8pt  → 8.996pt = 1.1245em   (본문 12pt 와 크기가 다르다)
    AUTOBULLET_GLYPH_EM = {"": 0.7447, "◯": 1.1245}

    @staticmethod
    def _char_height(hdr_root, char_pr_id):
        for cp in hdr_root.findall(f".//{{{HH_NS}}}charPr"):
            if cp.attrib.get("id") == str(char_pr_id) and cp.attrib.get("height", "").isdigit():
                return int(cp.attrib["height"])
        return 0


    @classmethod
    def _wrap_cover_title(cls, sec0_root, t_el, em):
        """표지 제목이 칸보다 길면 줄을 나눈다.

        아래한글은 이 칸에서 긴 제목을 저절로 넘기지 않고 한 줄에 밀어 넣어,
        글자가 서로 겹쳐 찍힌다(실측: 25pt 제목 폭 89,450 대 칸 폭 46,209).
        낱말 사이에서 끊어 문단을 나눠 준다 — 제목은 한 줄로 두되 너무 길면
        다음 줄로 넘어가게 한다.
        """
        부모 = {c: p for p in sec0_root.iter() for c in p}
        칸폭 = None
        node = t_el
        while node is not None:
            if node.tag == f"{{{HP_NS}}}tc" and 칸폭 is None:
                sz = node.find(f"{{{HP_NS}}}cellSz")
                if sz is not None and (sz.attrib.get("width") or "").isdigit():
                    칸폭 = int(sz.attrib["width"])
            node = 부모.get(node)
        if not 칸폭 or not em:
            return
        여유 = int(칸폭 * 0.94)               # 칸 안쪽 여백 몫
        if cls._text_width(t_el.text, em) <= 여유:
            return
        줄 = cls._wrap_lines(t_el.text, em, 여유)
        if len(줄) < 2:
            return

        # 제목이 든 문단을 찾아 줄 수만큼 복제한다.
        문단 = t_el
        while 문단 is not None and 문단.tag != f"{{{HP_NS}}}p":
            문단 = 부모.get(문단)
        어버이 = 부모.get(문단) if 문단 is not None else None
        if 문단 is None or 어버이 is None:
            return
        자리 = list(어버이).index(문단)
        t_el.text = 줄[0]
        for i, 글 in enumerate(줄[1:], 1):
            새 = copy.deepcopy(문단)
            for ls in 새.findall(f"{{{HP_NS}}}linesegarray"):
                새.remove(ls)
            for x in 새.findall(f".//{{{HP_NS}}}t"):
                x.text = 글 if x.text == 줄[0] else ""
            어버이.insert(자리 + i, 새)
        print("[*] 표지 제목이 칸(%d)보다 길어 %d줄로 나눕니다" % (칸폭, len(줄)))

    @staticmethod
    def _char_height_of(hdr_root, char_pr_id):
        """글자 서식의 크기(HWPUNIT). 없으면 0."""
        for cp in hdr_root.findall(f".//{{{HH_NS}}}charPr"):
            if cp.attrib.get("id") == str(char_pr_id) and cp.attrib.get("height", "").isdigit():
                return int(cp.attrib["height"])
        return 0

    @staticmethod
    def _bullet_face(hdr_root, para_pr_id):
        """글머리표가 쓰는 글자 서식 번호. 기호 글꼴과 크기가 여기 있다."""
        for pp in hdr_root.findall(f".//{{{HH_NS}}}paraPr"):
            if pp.attrib.get("id") != str(para_pr_id):
                continue
            head = pp.find(f"{{{HH_NS}}}heading")
            if head is None:
                return None
            for b in hdr_root.findall(f".//{{{HH_NS}}}bullet"):
                if b.attrib.get("id") != head.attrib.get("idRef"):
                    continue
                ph = b.find(f".//{{{HH_NS}}}paraHead")
                cid = ph.attrib.get("charPrIDRef") if ph is not None else None
                # 4294967295 는 "지정하지 않음"을 뜻한다.
                return cid if cid and cid != "4294967295" else None
            return None
        return None

    @staticmethod
    def _drop_heading(hdr_root, para_pr_id):
        """문단서식에서 글머리표를 뗀다. 떼지 않으면 기호가 둘로 보인다."""
        for pp in hdr_root.findall(f".//{{{HH_NS}}}paraPr"):
            if pp.attrib.get("id") != str(para_pr_id):
                continue
            head = pp.find(f"{{{HH_NS}}}heading")
            if head is not None:
                head.set("type", "NONE")
                head.set("idRef", "0")
                head.set("level", "0")
            return True
        return False

    @staticmethod
    def _write_margin(hdr_root, para_pr_id, left, intent):
        """왼쪽 여백과 내어쓰기를 적는다.

        갈래(switch/case)가 있으면 거기에, 없으면 문단서식이 바로 들고 있는
        여백에 적는다. 공유 패치는 갈래만 보므로 갈래가 없는 양식에서는
        아무 일도 일어나지 않는다.
        """
        for pp in hdr_root.findall(f".//{{{HH_NS}}}paraPr"):
            if pp.attrib.get("id") != str(para_pr_id):
                continue
            적음 = False
            for m in pp.findall(f".//{{{HH_NS}}}margin"):
                for el in m.findall(f"{{{HC_NS}}}intent"):
                    el.set("value", str(intent)); 적음 = True
                for el in m.findall(f"{{{HC_NS}}}left"):
                    el.set("value", str(left)); 적음 = True
                if m.find(f"{{{HC_NS}}}intent") is None:
                    el = ET.SubElement(m, f"{{{HC_NS}}}intent")
                    el.set("value", str(intent)); el.set("unit", "HWPUNIT")
                    적음 = True
            return 적음
        return False

    @staticmethod
    def _clone_char_pr_with_spacing(hdr_root, char_props, base_id, spacing, new_id):
        """글자 서식을 복제하고 자간만 바꾼다."""
        if char_props is None:
            return None
        base = None
        for cp in hdr_root.findall(f".//{{{HH_NS}}}charPr"):
            if cp.attrib.get("id") == str(base_id):
                base = cp
                break
        if base is None:
            return None
        new_cp = copy.deepcopy(base)
        new_cp.set("id", str(new_id))
        sp = new_cp.find(f"{{{HH_NS}}}spacing")
        if sp is None:
            sp = ET.SubElement(new_cp, f"{{{HH_NS}}}spacing")
        for attr in ("hangul", "latin", "hanja", "japanese", "other",
                     "symbol", "user"):
            sp.set(attr, str(spacing))
        char_props.append(new_cp)
        char_props.set("itemCnt",
                       str(len(char_props.findall(f"{{{HH_NS}}}charPr"))))
        return new_cp

    @classmethod
    def _autobullet_gap(cls, hdr_root, para_pr_id, char_pr_id):
        """글머리표 뒤 본문이 시작할 자리(여백 기준, HWPUNIT).

        양식이 정한 기호 뒤 간격(paraHead@textOffset, 글자 크기의 %)을 그대로
        쓴다. 우리가 지어내는 값이 아니라 양식에서 읽은 값이다.
        """
        em = 0
        for cp in hdr_root.findall(f".//{{{HH_NS}}}charPr"):
            if cp.attrib.get("id") == str(char_pr_id) and cp.attrib.get("height", "").isdigit():
                em = int(cp.attrib["height"])
                break
        if not em:
            return 0
        offset = 50                                   # 양식이 말이 없으면 절반
        for pp in hdr_root.findall(f".//{{{HH_NS}}}paraPr"):
            if pp.attrib.get("id") != str(para_pr_id):
                continue
            head = pp.find(f"{{{HH_NS}}}heading")
            if head is None:
                return 0
            idref = head.attrib.get("idRef")
            for b in hdr_root.findall(f".//{{{HH_NS}}}bullet"):
                if b.attrib.get("id") != idref:
                    continue
                ph = b.find(f".//{{{HH_NS}}}paraHead")
                if ph is not None and ph.attrib.get("textOffsetType") == "PERCENT":
                    try:
                        offset = int(ph.attrib.get("textOffset", 50))
                    except ValueError:
                        pass
            break
        return int(round(em * (1 + offset / 100.0)))

    @classmethod
    def _widow_spacing(cls, text, em, avail, 하한이면포기=False, 기본자간=0):
        """마지막 줄을 윗줄로 끌어올리는 데 필요한 자간(%)을 계산한다.

        끌어올릴 필요가 없거나, 필요한 자간이 너무 커서 글자가 뭉개질 정도면
        0을 돌려준다(그대로 둔다).
        """
        if not text or avail <= 0:
            return 0
        lines = cls._wrap_lines(text, em, avail, 기본자간)
        # 글자 수는 공백을 빼고 센다. "의미가 큼" 은 네 글자다.
        tail = lines[-1].replace(" ", "")
        if len(lines) < 2 or len(tail) > cls.WIDOW_MAX_CHARS:
            return 0

        room = (len(lines) - 1) * avail
        if room <= 0:
            return 0

        # 앞줄들은 양쪽 정렬로 본문 폭(avail)을 꽉 채우고 있다. 그러니 그 폭은
        # 모델로 재지 말고 avail 을 그대로 쓴다. 모델은 마지막 줄에만 쓴다 —
        # 짧아서 오차가 작다. 문단 전체를 모델로 재면 3% 안팎 모자라게 나와,
        # 계산상으로는 맞는데 화면에서는 꼬리가 그대로 남는다.
        # 꼬리는 양식의 자간이 걸린 상태의 폭으로 잰다. 앞줄들은 이미 그
        # 자간으로 avail 을 채우고 있으므로 둘의 기준이 같아야 한다.
        기본배 = cls._squeeze_factor(기본자간)
        bound = room + 기본배 * (em * cls.SPACE_RATIO + cls._text_width(lines[-1], em))
        pct = int((room * 기본배 / bound - 1) * 100 / cls.SPACING_EFFECT) - 3
        if pct >= 기본자간:
            return 0

        # 줄이 어디서 끊길지는 렌더링해야 정확히 안다. 이 값은 어림이므로
        # 모자라는 쪽보다 넘치는 쪽에 둔다. 조금 더 조이는 것은 눈에 잘 띄지
        # 않지만, 모자라면 꼬리가 그대로 남는다. 하한을 넘으면 하한에서 자른다.
        if pct < cls.WIDOW_MIN_SPACING:
            if 하한이면포기:
                # 표제부 제목이 여기 해당한다. 하한까지 조여도 한 줄에 못
                # 들어가는데 조이기까지 하면, 빽빽하면서 두 줄인 가장 나쁜
                # 모양이 된다. 차라리 손대지 말고 다음 줄로 넘긴다.
                print(f"[*] 제목이 한 줄에 들어가지 않아 다음 줄로 넘깁니다"
                      f"(조이려면 {pct}% 필요): {text[:30]}…")
                return 0
            print(f"[*] 자간 {pct}% 어림 → 하한 {cls.WIDOW_MIN_SPACING}%로 자릅니다. "
                  f"남으면 문장을 줄이십시오: {text[:30]}…")
            pct = cls.WIDOW_MIN_SPACING
        elif pct <= cls.WIDOW_TIGHT_NOTICE:
            print(f"[*] 자간 {pct}%로 깊게 조였습니다: {text[:30]}…")
        return pct

    # 원고에 "그림 : <경로>" 로 적으면 그 자리에 가운데 정렬로 넣는다.
    # 그림은 **표와 같은 가로로** 넣는다. 둘이 다르면 쪽마다 오른쪽 끝이
    # 어긋나 보인다(표 476pt 옆에 그림 280pt 가 놓였다). 양식의 표 본에서
    # 읽은 폭을 `self.table_width` 에 담아 두고 그것을 쓴다. 양식에 표가 없을
    # 때만 아래 어림값으로 돌아간다.
    IMAGE_WIDTH = 40000        # 표를 못 찾았을 때만 쓰는 어림 너비(HWPUNIT)

    @staticmethod
    def _center_para_pr(hdr_root):
        """가운데 정렬이면서 여백이 없는 문단서식을 확보한다.

        그림을 왼쪽 여백이 있는 서식에 넣으면 가운데로 보이지 않는다. 양식에
        맞는 것이 있으면 쓰고, 없으면 하나 만들어 쓴다.

        줄 높이가 **고정(FIXED)** 인 서식은 거른다. 그림은 글자보다 훨씬
        높은데 줄 높이가 16pt 로 묶여 있으면 그림이 아래로 삐져나오고
        다음 문단이 그림 위에 겹쳐 찍힌다(캡션이 그림 안에 찍힌 적이 있다).
        """
        for pp in hdr_root.findall(f".//{{{HH_NS}}}paraPr"):
            al = pp.find(f"{{{HH_NS}}}align")
            if al is None or al.attrib.get("horizontal") != "CENTER":
                continue
            if any(ls.attrib.get("type") == "FIXED"
                   for ls in pp.findall(f".//{{{HH_NS}}}lineSpacing")):
                continue
            ok = True
            for case in pp.findall(f".//{{{HP_NS}}}case"):
                for m in case.findall(f"{{{HH_NS}}}margin"):
                    for tag in ("left", "right", "intent"):
                        el = m.find(f"{{{HC_NS}}}{tag}")
                        if el is not None and int(el.attrib.get("value", 0)) != 0:
                            ok = False
            if ok:
                return pp.attrib.get("id")

        # 없으면 첫 문단서식을 복제해 가운데 정렬·여백 0 으로 만든다.
        base = hdr_root.find(f".//{{{HH_NS}}}paraPr")
        if base is None:
            return "0"
        new_id = UnifiedHwpxBuilder._clone_para_pr(hdr_root, base.attrib.get("id"))
        for pp in hdr_root.findall(f".//{{{HH_NS}}}paraPr"):
            if pp.attrib.get("id") != new_id:
                continue
            al = pp.find(f"{{{HH_NS}}}align")
            if al is None:
                al = ET.SubElement(pp, f"{{{HH_NS}}}align")
            al.set("horizontal", "CENTER")
            for case in pp.findall(f".//{{{HP_NS}}}case"):
                for m in case.findall(f"{{{HH_NS}}}margin"):
                    for tag in ("left", "right", "intent"):
                        el = m.find(f"{{{HC_NS}}}{tag}")
                        if el is not None:
                            el.set("value", "0")
            break
        return new_id

    @classmethod
    def _make_picture(cls, files, path, char_pr_id, para_pr_id, scale=1.0,
                      image_width=None):
        """PNG를 문서에 넣고 그림 한 문단을 만들어 돌려준다."""
        if not os.path.exists(path):
            print(f"[!] 그림 파일이 없어 건너뜁니다: {path}")
            return None

        # 양식이 이미 image2.jpg 를 담고 있으면 개수만 세어 붙인 이름이
        # 그것과 부딪힌다(같은 id 가 content.hpf 에 두 번 실린다).
        쓰인 = {os.path.splitext(os.path.basename(n))[0].lower()
                for n in files if n.startswith("BinData/")}
        idx = len(쓰인) + 1
        while f"image{idx}" in 쓰인:
            idx += 1
        item_id = f"image{idx}"
        name = f"BinData/{item_id}.png"
        with open(path, "rb") as f:
            files[name] = f.read()

        hpf = files["Contents/content.hpf"].decode("utf-8")
        entry = f'<opf:item id="{item_id}" href="{name}" media-type="image/png" isEmbeded="1"/>'
        hpf = hpf.replace('<opf:item id="section0"', entry + '<opf:item id="section0"', 1)
        files["Contents/content.hpf"] = hpf.encode("utf-8")

        try:
            from PIL import Image
            with Image.open(path) as im:
                px_w, px_h = im.size
        except Exception:                    # noqa: BLE001 — 크기를 못 읽어도 넣는다
            px_w, px_h = 1440, 620
        # 가로는 표와 같게 고정하고, 원고의 퍼센트는 **키만** 줄인다.
        # 배율로 함께 줄이면 가로가 표보다 좁아져 10-9 의 첫째 규칙이 깨진다.
        W = round(image_width or cls.IMAGE_WIDTH)
        H = round(W * px_h / px_w * scale)
        if scale != 1.0:
            print(f"[*] 그림의 키를 {scale*100:.0f}% 로 줄입니다"
                  f"(가로 {W} 그대로): {os.path.basename(path)}")

        pic = ET.Element(f"{{{HP_NS}}}pic")
        for k, v in (("id", "0"), ("zOrder", "0"), ("numberingType", "PICTURE"),
                     ("textWrap", "TOP_AND_BOTTOM"), ("textFlow", "BOTH_SIDES"),
                     ("lock", "0"), ("dropcapstyle", "None"), ("href", ""),
                     ("groupLevel", "0"), ("instid", "0"), ("reverse", "0")):
            pic.set(k, v)
        ET.SubElement(pic, f"{{{HP_NS}}}offset", {"x": "0", "y": "0"})
        ET.SubElement(pic, f"{{{HP_NS}}}orgSz", {"width": str(W), "height": str(H)})
        ET.SubElement(pic, f"{{{HP_NS}}}curSz", {"width": str(W), "height": str(H)})
        ET.SubElement(pic, f"{{{HP_NS}}}flip", {"horizontal": "0", "vertical": "0"})
        ET.SubElement(pic, f"{{{HP_NS}}}rotationInfo",
                      {"angle": "0", "centerX": str(W // 2), "centerY": str(H // 2),
                       "rotateimage": "0"})
        rend = ET.SubElement(pic, f"{{{HP_NS}}}renderingInfo")
        for tag in ("transMatrix", "scaMatrix", "rotMatrix"):
            ET.SubElement(rend, f"{{{HC_NS}}}{tag}",
                          {"e1": "1", "e2": "0", "e3": "0", "e4": "0", "e5": "1", "e6": "0"})
        rect = ET.SubElement(pic, f"{{{HP_NS}}}imgRect")
        for i, (x, y) in enumerate(((0, 0), (W, 0), (W, H), (0, H))):
            ET.SubElement(rect, f"{{{HC_NS}}}pt{i}", {"x": str(x), "y": str(y)})
        ET.SubElement(pic, f"{{{HP_NS}}}imgClip",
                      {"left": "0", "right": str(px_w), "top": "0", "bottom": str(px_h)})
        ET.SubElement(pic, f"{{{HP_NS}}}inMargin",
                      {"left": "0", "right": "0", "top": "0", "bottom": "0"})
        ET.SubElement(pic, f"{{{HP_NS}}}imgDim",
                      {"dimwidth": str(px_w), "dimheight": str(px_h)})
        ET.SubElement(pic, f"{{{HC_NS}}}img",
                      {"binaryItemIDRef": item_id, "bright": "0", "contrast": "0",
                       "effect": "REAL_PIC", "alpha": "0"})
        ET.SubElement(pic, f"{{{HP_NS}}}effects")
        ET.SubElement(pic, f"{{{HP_NS}}}sz",
                      {"width": str(W), "widthRelTo": "ABSOLUTE",
                       "height": str(H), "heightRelTo": "ABSOLUTE", "protect": "0"})
        ET.SubElement(pic, f"{{{HP_NS}}}pos",
                      {"treatAsChar": "1", "affectLSpacing": "0", "flowWithText": "1",
                       "allowOverlap": "0", "holdAnchorAndSO": "0", "vertRelTo": "PARA",
                       "horzRelTo": "PARA", "vertAlign": "TOP", "horzAlign": "CENTER",
                       "vertOffset": "0", "horzOffset": "0"})
        ET.SubElement(pic, f"{{{HP_NS}}}outMargin",
                      {"left": "0", "right": "0", "top": "0", "bottom": "0"})

        p = ET.Element(f"{{{HP_NS}}}p")
        for k, v in (("id", "0"), ("paraPrIDRef", str(para_pr_id)), ("styleIDRef", "0"),
                     ("pageBreak", "0"), ("columnBreak", "0"), ("merged", "0")):
            p.set(k, v)
        run = ET.SubElement(p, f"{{{HP_NS}}}run")
        run.set("charPrIDRef", str(char_pr_id))
        run.append(pic)
        return p

    def _fill_placeholder(self, text):
        """'(소속 , 연락처)' 같은 안내 문구를 원고에 적힌 값으로 바꾼다.

        양식마다 문구가 조금씩 다를 수 있으므로 원문에서 안내어를 하나씩
        찾아 바꾸는 방식을 쓴다. 값이 하나도 없으면 None 을 돌려주어 원래
        문구를 그대로 두게 한다.
        """
        if not any(self.meta.get(k) for k in self.META_KEYS):
            return None
        out = text
        for key in self.META_KEYS:
            value = self.meta.get(key)
            if value and key in out:
                out = out.replace(key, value)

        # 값이 없는 안내어는 지운다. 하나라도 채워진 문구에 "연락처" 같은
        # 안내어가 그대로 남으면 지시문이 찍힌 채로 문서가 나간다.
        # (원고에 아무 값도 없을 때는 위에서 이미 돌려보냈으므로, 그때는
        #  안내 문구가 그대로 남아 무엇을 채워야 하는지 알 수 있다.)
        for key in self.META_KEYS:
            if not self.meta.get(key) and key in out:
                out = out.replace(key, "")
        # 안내어가 빠지고 남은 구분표와 겹친 공백을 정리한다.
        out = re.sub(r"\s*,\s*(?=[)\]}]|$)", "", out)
        out = re.sub(r"(?<=[(\[{])\s*,\s*", "", out)
        out = re.sub(r"\s{2,}", " ", out).strip()
        # 안내어가 빠지고 이음표만 남는 자리가 있다(" -  소제목" → " -").
        # 글자가 하나도 없으면 통째로 비운다. 덩그러니 남은 붙임표는 문서에
        # 무엇이 빠졌는지만 알려 줄 뿐 읽는 사람에게는 흠으로 보인다.
        if not re.search(r"[0-9A-Za-z가-힣]", out):
            out = ""
        return out if out != text else None

    def parse_data(self):
        with open(self.data_path, "r", encoding="utf-8") as f:
            lines = f.readlines()

        doc_title = "AI 반도체 현황과 생태계 조성방안"
        sections = []
        current_sec = None
        current_chapter = None
        pending_table = None       # "표 : 제목" 다음의 '|' 줄들을 받을 자리

        for raw in lines:
            line = raw.strip()
            if not line:
                pending_table = None
                continue

            # "| 칸 | 칸 |" — 바로 앞의 "표 :" 에 붙는 행이다.
            if line.startswith("|"):
                if pending_table is not None:
                    pending_table["rows"].append(
                        [c.strip() for c in line.strip("|").split("|")])
                else:
                    print(f"[!] '표 : 제목' 없이 표 행이 나와 건너뜁니다: {line[:30]}")
                continue
            pending_table = None

            # 표제부에 들어갈 정보. 본문 항목이 아니므로 여기서 걷어 낸다.
            # 양식에 해당 칸이 없으면 그냥 쓰이지 않고 버려진다.
            #
            # 제목보다 먼저 본다. "소제목 : ..." 안에는 "제목 :" 이 들어 있어서
            # 제목 판별을 먼저 돌리면 부제가 문서 제목을 덮어쓴다.
            meta_key = next((k for k in self.META_KEYS
                             if line.startswith(k) and ":" in line), None)
            if meta_key:
                self.meta[meta_key] = line.split(":", 1)[1].strip()
                continue

            # "절 : 제목" 은 번호 박스를 새로 여는 표시다. 양식에 번호 박스가
            # 없으면 무시되고, 있으면 이 제목으로 박스가 하나 만들어진다.
            if line.startswith("절") and ":" in line:
                current_chapter = line.split(":", 1)[1].strip()
                current_sec = None
                continue

            if line.startswith("제목") or "제목 :" in line or "제목:" in line:
                parts = line.split(":", 1)
                if len(parts) > 1:
                    doc_title = parts[1].strip()
                continue

            # "표 : 제목" — 이어지는 '|' 줄들이 그 표의 행이 된다.
            if line.startswith("표") and ":" in line:
                if current_sec is None:
                    current_sec = {"title": "□ 주요 내용", "items": [],
                                   "chapter": current_chapter}
                    sections.append(current_sec)
                pending_table = {"level": "table", "rows": [],
                                 "caption": line.split(":", 1)[1].strip()}
                current_sec["items"].append(pending_table)
                continue

            # "그림 : <경로>" — 그 자리에 그림을 넣는다.
            # "그림 : <경로> | 80%" 처럼 뒤에 배율을 적으면 그만큼 줄여 넣는다.
            # 그림이 조금만 낮아지면 뒤따르는 표가 같은 쪽에 들어오는 자리가 있다.
            if line.startswith("그림") and ":" in line:
                img = line.split(":", 1)[1].strip()
                scale = 1.0
                if "|" in img:
                    img, tail = (x.strip() for x in img.split("|", 1))
                    m = re.search(r"(\d+(?:\.\d+)?)\s*%?", tail)
                    if m:
                        v = float(m.group(1))
                        scale = v / 100 if v > 3 else v      # 80% 도 0.8 도 받는다
                    if not 0.2 <= scale <= 1.0:
                        print(f"[!] 그림 배율 {scale:.2f} 는 0.2~1.0 밖이라 무시합니다: {img}")
                        scale = 1.0
                if current_sec is None:
                    current_sec = {"title": "□ 주요 내용", "items": [],
                                   "chapter": current_chapter}
                    sections.append(current_sec)
                current_sec["items"].append({"level": "image", "path": img,
                                             "scale": scale})
                continue

            # □ 대제목: 로마자 및 순번 완전 제거
            if line.startswith("□") or re.match(r'^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ\d\.]+\s+', line):
                body = re.sub(r'^[□■▪◼\s]+', '', line).strip()
                # 앞머리 번호(1. / 1) / (1) / Ⅰ.)만 떼어 낸다.
                # 번호 뒤에 구분자나 공백이 오는 경우로 한정해야 한다. 그렇지
                # 않으면 "5대 분야 인공지능 상담" 같은 제목의 '5'까지 잘려
                # "대 분야 인공지능 상담"이 된다.
                body = re.sub(
                    r'^(?:[\(\[\{]\d+[\)\]\}]\s*'
                    r'|(?:[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+|\d+)\s*[.)]\s+'
                    r'|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+\s+)',
                    '', body).strip()
                sec_title = "□ " + body
                current_sec = {"title": sec_title, "items": [], "chapter": current_chapter}
                sections.append(current_sec)
                continue

            # ㅇ 소항목 1단계 (우측 1칸: ' ㅇ ')
            if line.startswith("ㅇ") or line.startswith("o ") or line.startswith("○"):
                body = re.sub(r'^[ㅇo○\s]+', '', line).strip()
                item = {"level": 1, "text": " ㅇ " + body}
                if current_sec is None:
                    current_sec = {"title": "□ 주요 내용", "items": [], "chapter": current_chapter}
                    sections.append(current_sec)
                current_sec["items"].append(item)
                continue

            # - 소항목 2단계 (템플릿 원본 예시행의 선행 공백 수와 일치: '   - ', 공백 3개)
            if line.startswith("-"):
                body = re.sub(r'^[\-\s]+', '', line).strip()
                item = {"level": 2, "text": "   - " + body}
                if current_sec is None:
                    current_sec = {"title": "□ 주요 내용", "items": [], "chapter": current_chapter}
                    sections.append(current_sec)
                current_sec["items"].append(item)
                continue

            # * 세부항목 4단계 (템플릿 원본 예시행의 선행 공백 수와 일치: '     * ', 공백 5개)
            if line.startswith("*") or line.startswith("※"):
                body = re.sub(r'^[\*\※\s]+', '', line).strip()
                item = {"level": 3, "text": "     * " + body}
                if current_sec is None:
                    current_sec = {"title": "□ 주요 내용", "items": [], "chapter": current_chapter}
                    sections.append(current_sec)
                current_sec["items"].append(item)
                continue

        sections = self._계층_다듬기(sections)
        return doc_title, sections

    # 한 항목이 몇 줄까지 갈 수 있는가. 이보다 길면 갈라 놓는다.
    #   두 줄까지는 그대로 둔다.
    #   세 줄째가 4글자 이하면 자간으로 윗줄에 끌어올린다(WIDOW_MAX_CHARS).
    #   세 줄째가 한 줄의 50%를 넘으면 문장 끝에서 가른다.
    #   그 사이는 자간으로 올릴 수 있으면 올리고, 못 올리면 가른다.
    MAX_ITEM_LINES = 2
    SPLIT_TAIL_RATIO = 0.5

    @classmethod
    def _계층_다듬기(cls, sections):
        """계층을 건너뛴 항목을 한 단계 끌어올린다.

        대제목(□) 바로 다음에 소항목(-)이 오면 중항목(ㅇ)이 없는 채로 두 단계를
        건너뛴 것이다. 읽는 사람은 그 -가 무엇에 딸린 것인지 알 수 없고, 양식이
        정한 계단도 무너진다. 건너뛴 만큼 끌어올려 한 단계씩만 내려가게 한다.

        원고를 고치는 것이 아니라 조판 직전에 바로잡는 것이므로, 원고는 그대로
        두고 다시 지어도 같은 결과가 나온다.
        """
        표시 = {1: " ㅇ ", 2: "   - ", 3: "     * "}
        고침 = 0
        for sec in sections:
            앞레벨 = 0                      # 절 제목이 곧 0단계다
            for item in sec.get("items", []):
                lv = item.get("level")
                if not isinstance(lv, int):
                    continue                # 표·그림은 계층이 없다
                if lv > 앞레벨 + 1:
                    새 = 앞레벨 + 1
                    본문 = item["text"].lstrip()
                    본문 = re.sub(r"^[□■▪ㅇ○●oO\-–‑*※]\s*", "", 본문)
                    item["level"] = 새
                    item["text"] = 표시[새] + 본문
                    고침 += 1
                    lv = 새
                앞레벨 = lv
        if 고침:
            print("[*] 계층을 건너뛴 항목 %d개를 한 단계 끌어올렸습니다 "
                  "(□ 다음에 바로 - 가 오지 않도록)" % 고침)
        return sections

    @classmethod
    def _긴항목_가르기(cls, sections, em_of, avail_of, sp_of=None):
        """세 줄을 넘는 항목을 문장 끝에서 갈라 다음 항목으로 넘긴다.

        한 항목이 길어지면 계층 기호가 어디에 걸리는지 눈으로 좇기 어렵다.
        문장 경계에서 가르므로 뜻이 끊기지 않는다. 문장 경계가 없으면 그대로
        둔다 — 낱말 가운데를 자르느니 긴 채로 두는 편이 낫다.
        """
        갈랐다 = 0
        for sec in sections:
            새목록 = []
            for item in sec.get("items", []):
                lv = item.get("level")
                if not isinstance(lv, int):
                    새목록.append(item)
                    continue
                남은 = item
                for _ in range(12):         # 아무리 길어도 열두 조각까지만
                    본문 = re.sub(r"^\s*[ㅇ○●oO\-–‑*※]\s*", "", 남은["text"].lstrip())
                    em, avail = em_of(lv), avail_of(lv)
                    기본 = sp_of(lv) if sp_of else 0
                    줄 = cls._wrap_lines(본문, em, avail, 기본)
                    if len(줄) <= cls.MAX_ITEM_LINES:
                        break
                    # 넉 줄 이상이면 따질 것 없이 가른다. 세 줄일 때만
                    # "끝줄이 짧으면 자간으로 올린다"를 따진다 — 그러지 않으면
                    # 일곱 줄짜리도 끝줄이 짧다는 이유로 그대로 남는다(실측).
                    if len(줄) == cls.MAX_ITEM_LINES + 1:
                        꼬리 = 줄[-1].replace(" ", "")
                        꼬리폭 = cls._text_width(줄[-1], em, 기본)
                        if len(꼬리) <= cls.WIDOW_MAX_CHARS:
                            break            # 자간으로 끌어올릴 몫이다
                        if 꼬리폭 <= avail * cls.SPLIT_TAIL_RATIO:
                            # 애매한 길이 — 자간으로 올릴 수 있으면 가르지 않는다.
                            if cls._widow_spacing(본문, em, avail, 하한이면포기=True,
                                                  기본자간=기본):
                                break
                    예산 = len(" ".join(줄[:cls.MAX_ITEM_LINES]))
                    # 한글 문장이 끝나는 자리에서만 가른다. 영문 참고문헌의
                    # "T. E. Graedel" 같은 줄임표 뒤에서 자르면 조각만 늘고
                    # 긴 항목은 그대로 남는다(실제로 그렇게 해 보고 되돌렸다).
                    자리들 = [m.end() for m in
                              re.finditer(r"(?:다|음|임|함|됨|것|다\)|요)\.\s", 본문)]
                    자리들 = [x for x in 자리들 if 15 < x < len(본문) - 5 and x <= 예산]
                    if not 자리들:
                        # 한 문장이 두 줄을 넘으면 문장 끝이 없다. 그때는 절이
                        # 끝나는 자리(…하며, …되고, …이나,)에서 끊는다. 뜻이
                        # 이어지는 자리이므로 낱말 가운데를 자르는 것과 다르다.
                        자리들 = [m.end() for m in re.finditer(
                            r"(?:며|고|나|면|여|서|데|만|되어|하여|따라|위해|통해)"
                            r",\s", 본문)]
                        자리들 = [x for x in 자리들
                                  if 15 < x < len(본문) - 5 and x <= 예산]
                    if not 자리들:
                        break                       # 끊을 자리가 없으면 그대로 둔다
                    자리 = 자리들[-1]
                    앞글, 뒷글 = 본문[:자리].strip(), 본문[자리:].strip()
                    if not 뒷글:
                        break
                    표시 = {1: " ㅇ ", 2: "   - ", 3: "     * "}[lv]
                    남은["text"] = 표시 + 앞글
                    새목록.append(남은)
                    남은 = {"level": lv, "text": 표시 + 뒷글}
                    갈랐다 += 1
                새목록.append(남은)
            sec["items"] = 새목록
        if 갈랐다:
            print("[*] %d줄을 넘는 항목 %d곳을 문장 끝에서 갈랐습니다"
                  % (cls.MAX_ITEM_LINES, 갈랐다))
        # 문장이 끝나지 않아 가르지 못한 것은 알려 준다. 낱말 가운데를 자르지
        # 않는 것이 원칙이므로, 남은 것은 문장을 짧게 고쳐야 풀린다.
        남음 = []
        for sec in sections:
            for item in sec.get("items", []):
                lv = item.get("level")
                if not isinstance(lv, int):
                    continue
                본문 = re.sub(r"^\s*[ㅇ○●oO\-–‑*※]\s*", "", item["text"].lstrip())
                if len(cls._wrap_lines(본문, em_of(lv), avail_of(lv),
                                       sp_of(lv) if sp_of else 0)) > cls.MAX_ITEM_LINES:
                    남음.append(본문)
        if 남음:
            print("[!] 아직 %d줄을 넘는 항목 %d곳 — 한 문장이 길어 끊을 자리가 "
                  "없습니다. 문장을 나누어 적으십시오:"
                  % (cls.MAX_ITEM_LINES, len(남음)))
            for t in 남음[:3]:
                print("      %s…" % t[:40])
        return sections

    # 다룰 계층 목록과, 양식이 들여쓰기를 말해 주지 않을 때 쓸 접두문자 폭 배율
    # (전각 □/ㅇ = 1.0, 반각 공백/-/* = 0.5 기준).
    # 값 자체는 어느 양식의 예시행에서 나온 것으로, 지금은 build()가 양식의
    # 선행 공백에서 같은 값을 직접 계산한다. 예시행이 없는 레벨에만 쓰인다.
    PREFIX_MULTIPLIER = {"level0": 1.5, "level1": 2.0, "level2": 2.5, "level3": 3.5}
    CHAR_SPACING = -5                       # 자간(%) — 아래한글 Alt+Shift+N 효과

    # 양식 이름의 앞머리로 갈라지던 옛 갈래(build() 안의 legacy_form). 비워 두면
    # 타지 않고, 서식은 모두 detect_styles() 가 양식에서 읽는다. 하드코딩
    # 서식번호에 맞는 양식 한 벌을 쓰신다면 그 이름의 앞머리를 적으십시오.
    LEGACY_FORM_PREFIX = ""
    SPACING_FACTOR = 1 + CHAR_SPACING / 100.0

    # 계층 기호 -> 레벨. 템플릿 예시행을 식별할 때 쓴다.
    _LEVEL_SYMBOLS = {
        "□": "level0", "■": "level0", "▪": "level0", "◼": "level0",
        # 아래한글 글머리표에 흔히 쓰이는 윙딩 사설영역 글자.
        # U+F06E 는 Wingdings 'n' 으로 ■(채운 사각형)으로 그려진다.
        "": "level0",   # 편집기에서 깨지지 않도록 이스케이프로 둔다
        "ㅇ": "level1", "o": "level1", "O": "level1",
        "○": "level1", "◯": "level1", "●": "level1",
        "-": "level2", "–": "level2",
        "*": "level3", "※": "level3",
    }

    @classmethod
    def _bullet_styles(cls, hdr_root):
        """글머리표(자동 불릿)를 쓰는 문단서식을 찾아 레벨로 매긴다.

        양식이 계층을 반드시 글자로 적어 두는 것은 아니다. 아래한글의
        글머리표 기능을 쓰면 문단 텍스트는 비어 있고, 표시할 기호는
        header.xml 의 <hh:bullet> 에만 있다. 글머리표 양식이
        이런 경우로, 대제목은 윙딩 ■(U+F06E), 중항목은 ◯ 를 글머리표로 쓴다.

        반환: {paraPr id: (레벨, 기호)}
        """
        if hdr_root is None:
            return {}
        chars = {b.attrib.get("id"): b.attrib.get("char", "")
                 for b in hdr_root.findall(f".//{{{HH_NS}}}bullet")}
        out = {}
        for pp in hdr_root.findall(f".//{{{HH_NS}}}paraPr"):
            head = pp.find(f"{{{HH_NS}}}heading")
            if head is None or head.attrib.get("type") != "BULLET":
                continue
            ch = (chars.get(head.attrib.get("idRef")) or "").strip()
            lvl = cls._LEVEL_SYMBOLS.get(ch[0]) if ch else None
            if lvl:
                out[pp.attrib.get("id")] = (lvl, ch[0])
        return out

    @staticmethod
    def _find_number_box(body_root):
        """번호 박스(1, 2, 3 …)로 쓸 수 있는 문단을 양식에서 찾는다.

        절 머리는 한 줄짜리 표다. 첫 칸에 절 번호가 들어가고, 절 제목은
        **가장 넓은 칸**에 들어간다. 칸 순서는 양식마다 다르다 —
        글머리표 양식은 둘째 칸(45,724)이 제목 자리이고,
        단일형 양식 B는 셋째 칸(44,667)이다. 양식2의 둘째 칸은 폭 537의
        장식용 띠라서, 칸 번호로 정해 두면 제목이 그 띠 안에 뭉개져 들어간다.

        반환: (문단, 번호칸 index, 제목칸 index) 또는 None
        """
        for child in list(body_root):
            for tbl in child.findall(f".//{{{HP_NS}}}tbl"):
                cells = tbl.findall(f".//{{{HP_NS}}}tc")
                if len(cells) < 2:
                    continue
                first = cells[0].find(f".//{{{HP_NS}}}p")
                if first is None:
                    continue
                txt = "".join(t.text or "" for t in first.findall(f".//{{{HP_NS}}}t")).strip()
                if not txt.isdigit():
                    continue

                widths = []
                for tc in cells:
                    sz = tc.find(f"{{{HP_NS}}}cellSz")
                    w = sz.attrib.get("width") if sz is not None else "0"
                    widths.append(int(w) if str(w).isdigit() else 0)
                title_idx = max(range(1, len(cells)), key=lambda i: widths[i])
                if cells[title_idx].find(f".//{{{HP_NS}}}p") is None:
                    continue
                return child, 0, title_idx
        return None

    @classmethod
    def _make_number_box(cls, proto, number, title):
        """번호 박스를 복제해 번호와 제목을 채운 새 문단을 만든다."""
        child, num_idx, title_idx = proto
        new = copy.deepcopy(child)

        # 복제본 안에서 같은 자리를 다시 찾는다(깊은 복사라 원본 참조는 못 쓴다).
        tbl = new.find(f".//{{{HP_NS}}}tbl")
        cells = tbl.findall(f".//{{{HP_NS}}}tc")
        for idx, value in ((num_idx, str(number)), (title_idx, title)):
            p = cells[idx].find(f".//{{{HP_NS}}}p")
            if p is None:
                continue
            runs = p.findall(f".//{{{HP_NS}}}run")
            if not runs:
                continue
            # 첫 run 에만 글자를 넣고 나머지 글자는 비운다.
            ts = runs[0].findall(f"{{{HP_NS}}}t")
            if ts:
                ts[0].text = value
                for extra in ts[1:]:
                    extra.text = ""
            else:
                ET.SubElement(runs[0], f"{{{HP_NS}}}t").text = value
            for r in runs[1:]:
                for t in r.findall(f"{{{HP_NS}}}t"):
                    t.text = ""
        return new

    @classmethod
    def level_of_text(cls, text):
        """문단 텍스트가 어느 계층의 표시로 시작하는지."""
        t = (text or "").strip()
        if not t:
            return None
        if len(t) > 1 and t[1] not in " 	":
            return None
        return cls._LEVEL_SYMBOLS.get(t[0])

    @classmethod
    def body_start_index(cls, paras, bullet_styles=None):
        """첫 대제목이 있는 위치. 그 앞은 표제부이므로 계층 판별에서 뺀다.

        표제부에도 계층 기호처럼 보이는 줄이 있을 수 있다 —
        글머리표 양식의 표제부 ' -  소제목' 은 소항목 예시행과
        생김새가 같아서, 문서 순서대로 훑으면 본문의 진짜 소항목(12pt) 대신
        표제부의 부제(16pt)를 집는다.
        """
        bullet_styles = bullet_styles or {}
        for i, p in enumerate(paras):
            pid = p.attrib.get("paraPrIDRef")
            if pid in bullet_styles and bullet_styles[pid][0] == "level0":
                return i
            txt = "".join(t.text for t in p.findall(f".//{{{HP_NS}}}t") if t.text)
            if cls.level_of_text(txt) == "level0":
                return i
        return 0

    @classmethod
    def _detect_style_profile(cls, body_root, hdr_root=None):
        """템플릿 본문의 □/ㅇ/-/* 예시행에서 paraPr/charPr 번호를 읽어낸다.

        아래한글로 템플릿을 편집·저장하면 서식 번호가 재배치되므로, 번호를
        하드코딩하지 않고 템플릿 자신이 알려주는 값을 쓴다.

        예시행의 모양은 템플릿마다 다르다. 어떤 양식 계열은 기호만 넣어두는 반면
        (`□`, ` ㅇ `), 다른 양식 계열은 설명을 함께 넣어둔다
        (` ㅇ 휴먼명조 15Point`). 그래서 길이로 거르지 않고 "기호 하나 뒤에
        공백이 오거나 기호만 있는" 형태인지로 판별한다. 이 함수는 내용을 주입하기
        전의 순정 템플릿 본문만 훑으므로 실제 원고와 섞일 염려가 없다.
        """
        bullet_styles = cls._bullet_styles(hdr_root)
        paras = body_root.findall(f".//{{{HP_NS}}}p")

        # 하위 레벨은 첫 대제목 **아래에서만** 찾는다. 표제부에도 계층 기호처럼
        # 보이는 줄이 있을 수 있기 때문이다 — 글머리표 양식의 표제부
        # ' -  소제목' 은 소항목 예시행과 생김새가 같아서, 문서 순서대로 훑으면
        # 본문의 진짜 소항목(12pt) 대신 표제부의 부제(16pt)를 집는다.
        start = cls.body_start_index(paras, bullet_styles)

        detected = {}
        for p in paras[start:]:
            text = "".join(t.text for t in p.findall(f".//{{{HP_NS}}}t") if t.text)
            stripped = text.strip()
            para_pr = p.attrib.get("paraPrIDRef")
            runs = p.findall(f".//{{{HP_NS}}}run")
            char_pr = runs[0].attrib.get("charPrIDRef") if runs else None

            # 글머리표로 계층을 지시하는 양식. 문단은 비어 있고 기호는
            # 문단서식에 붙어 있으므로, 텍스트가 아니라 서식으로 알아본다.
            if para_pr in bullet_styles:
                lvl, ch = bullet_styles[para_pr]
                if lvl not in detected and char_pr:
                    detected[lvl] = {"paraPr": para_pr, "charPr": char_pr,
                                     "bullet": ch, "autobullet": True}
                continue

            if not stripped:
                continue
            if len(stripped) > 1 and stripped[1] not in " \t":
                continue
            lvl = cls._LEVEL_SYMBOLS.get(stripped[0])
            if not lvl or lvl in detected:
                continue
            if para_pr and char_pr:
                # 예시행의 선행 공백 수가 그 레벨을 몇 칸 들여 쓸지를 말해 준다.
                # 양식마다 다르다 — 어떤 양식은 ㅇ 앞에 1칸, 기본_보고서은
                # 2칸이다. 이 값을 읽어 쓰지 않으면 어떤 양식을 골라도 그 양식의 간격이
                # 나온다.
                #
                # 불릿 뒤 공백은 세지 않고 언제나 1칸으로 본다. 양식에 따라
                # 0칸이거나 2칸인 경우가 있는데(어떤 양식의 ' ㅇ', '     *  '),
                # 이는 양식 작성자가 예시행을 다듬다 남은 흔적이지 의도한
                # 간격이 아니다. 불릿과 첫 글자 사이는 공문서 관례대로 한 칸이다.
                detected[lvl] = {"paraPr": para_pr, "charPr": char_pr,
                                 "bullet": stripped[0],
                                 "leading": len(text) - len(text.lstrip(" "))}

        # 대제목을 못 찾았으면 신뢰할 수 없는 검출로 보고 통째로 포기한다.
        return detected if "level0" in detected else {}

    # 원본 문서에서 "참고1"(section2) 페이지로 분리해 낼 대제목 접두어.
    # 이 접두어로 시작하는 대제목(□)과 그 하위 항목만 참고1로 옮기고, 본문(section1)에서는 제외한다.
    REF_TITLE_MARKERS = ("참고", "붙임", "별첨")

    def build(self):
        doc_title, sections = self.parse_data()
        now = datetime.datetime.now()
        year_month_str = f"{now.year}. {now.month:02d}."

        with zipfile.ZipFile(self.template_path, "r") as zf_in:
            files = {name: zf_in.read(name) for name in zf_in.namelist()}

        is_full = ("full" in os.path.basename(self.template_path).lower()) or (len([n for n in files if n.startswith("Contents/section")]) >= 3)
        # 양식 이름의 앞머리로 갈라지던 **옛 갈래**. 아래의 하드코딩 서식번호와
        # 표지 제목 자리 처리는 특정 양식 한 벌에 맞춰 둔 되돌림 값이고, 지금은
        # detect_styles() 가 양식의 예시행에서 읽어 덮어쓴다.
        legacy_form = bool(self.LEGACY_FORM_PREFIX) and os.path.basename(
            self.template_path).startswith(self.LEGACY_FORM_PREFIX)

        hdr_root = ET.fromstring(files["Contents/header.xml"])

        # 참고1(section2) 페이지가 실제로 존재하는 "full" 템플릿에서만 대제목이
        # "참고"/"붙임"/"별첨"으로 시작하는 섹션을 분리한다. 그렇지 않은 단일 섹션
        # 템플릿에서는 참고1 페이지 자체가 없으므로 전부 본문에 그대로 둔다.
        ref_sections = []
        if is_full:
            body_sections = []
            for sec in sections:
                title_body = sec["title"][2:].strip() if sec["title"].startswith("□") else sec["title"]
                if title_body.startswith(self.REF_TITLE_MARKERS):
                    ref_sections.append(sec)
                else:
                    body_sections.append(sec)
            sections = body_sections

        print(f"[*] 공공 통합 HWPX 빌더 가동: {self.template_path}")
        print(f"[*] 제목: {doc_title} | 날짜: {year_month_str} | 본문 섹션 수: {len(sections)}개 | 참고1 섹션 수: {len(ref_sections)}개")

        ET.register_namespace("hp", HP_NS)
        ET.register_namespace("hs", HS_NS)
        ET.register_namespace("hh", HH_NS)
        ET.register_namespace("hc", HC_NS)

        # -------------------------------------------------------------
        # 1. 1페이지 표지 처리 (Full 양식인 경우)
        # -------------------------------------------------------------
        if is_full:
            sec0_root = ET.fromstring(files["Contents/section0.xml"])
            if legacy_form:
                # 표지형 양식 표지에는 "제목" 자리가 셋 있다(5·20·25pt). 예전에는
                # 정규식으로 셋을 모두 채웠는데, 같은 자리에 세 번 찍혀 제목이
                # 서로 겹쳐 보였다(긴 제목일수록 심하다). 가장 큰 자리 하나만
                # 채우고 나머지는 비운다.
                자리 = []
                for run in sec0_root.findall(f".//{{{HP_NS}}}run"):
                    for t_el in run.findall(f"{{{HP_NS}}}t"):
                        if (t_el.text or "").strip() == "제목":
                            자리.append((self._char_height_of(hdr_root,
                                                             run.attrib.get("charPrIDRef")),
                                         t_el))
                if 자리:
                    자리.sort(key=lambda x: x[0], reverse=True)
                    자리[0][1].text = doc_title
                    self._wrap_cover_title(sec0_root, 자리[0][1], 자리[0][0])
                    for _, t_el in 자리[1:]:
                        t_el.text = ""
                    if len(자리) > 1:
                        print("[*] 표지 제목 자리 %d곳 중 가장 큰 %gpt 하나만 채웁니다"
                              " (나머지는 비웁니다 — 겹쳐 보이지 않도록)"
                              % (len(자리), 자리[0][0] / 100.0))
                for t_el in sec0_root.findall(f".//{{{HP_NS}}}t"):
                    글 = (t_el.text or "").strip()
                    if 글 == "2026.":
                        t_el.text = year_month_str + " "
                    elif 글 == "00.":
                        t_el.text = ""
                files["Contents/section0.xml"] = ET.tostring(
                    sec0_root, encoding="utf-8", xml_declaration=True)
            else:
                # 표지형 양식 B 표지: 제목/날짜 셀 주입
                for p in sec0_root.findall(f".//{{{HP_NS}}}p"):
                    p_pr = p.attrib.get("paraPrIDRef")
                    if p_pr == "26":  # 표지 제목 셀
                        runs = p.findall(f".//{{{HP_NS}}}run")
                        if runs:
                            t_el = runs[0].find(f"{{{HP_NS}}}t")
                            if t_el is None:
                                t_el = ET.SubElement(runs[0], f"{{{HP_NS}}}t")
                            t_el.text = doc_title
                    elif p_pr == "27":  # 표지 날짜 셀
                        t_els = p.findall(f".//{{{HP_NS}}}t")
                        if t_els:
                            t_els[0].text = f"{year_month_str}"
                            for t_el in t_els[1:]:
                                t_el.text = ""
                files["Contents/section0.xml"] = ET.tostring(sec0_root, encoding="utf-8", xml_declaration=True)

        # -------------------------------------------------------------
        # 2. 본문 섹션 처리 (Full 양식이면 section1.xml, 일반 양식이면 section0.xml)
        # -------------------------------------------------------------
        body_sec_name = "Contents/section1.xml" if is_full else "Contents/section0.xml"
        body_root = ET.fromstring(files[body_sec_name])

        # 상단 헤더 표 제목 및 소속 DOM 직접 정밀 치환
        title_set = False
        for t_el in body_root.findall(f".//{{{HP_NS}}}t"):
            if t_el.text:
                if "HY헤드라인M" in t_el.text:
                    t_el.text = t_el.text.replace("HY헤드라인M", doc_title)
                    title_set = True
                if "20Point" in t_el.text:
                    t_el.text = t_el.text.replace("20Point", "").strip()
                if "제목" in t_el.text and len(t_el.text.strip()) <= 4:
                    t_el.text = doc_title
                    title_set = True
                if "`25.00.00." in t_el.text:
                    t_el.text = t_el.text.replace("`25.00.00.", f"`{now.year%100:02d}.{now.month:02d}.00.")

                # 표제부의 "(소속 , 연락처)" 안내 문구를 실제 값으로 바꾼다.
                # 원고에 값이 없으면 손대지 않는다 — 빈 괄호만 남기면 무엇을
                # 채워야 하는지 알 수 없게 되기 때문이다.
                if any(k in t_el.text for k in self.META_KEYS):
                    filled = self._fill_placeholder(t_el.text)
                    if filled is not None:
                        t_el.text = filled

                # 양식의 날짜 안내 문구(0000. 0. 00.)를 오늘 날짜로 채운다.
                if "0000. 0. 00." in t_el.text:
                    t_el.text = t_el.text.replace(
                        "0000. 0. 00.", f"{now.year}. {now.month}. {now.day}.")

        # 상단 헤더 영역(머리말, 상단 파란색 헤더 표, 소속 표) 추출.
        # 본문이 시작되는 지점은 첫 대제목이다. 대제목을 글자로 적어 둔 양식은
        # "□" 로 찾을 수 있지만, 글머리표로 지시하는 양식은 글자가 없으므로
        # 대제목의 문단서식 번호로 찾는다.
        detected = self._detect_style_profile(body_root, hdr_root)
        level0_para = (detected.get("level0") or {}).get("paraPr")

        # 절 번호 박스가 있으면 그것도 본문의 시작이다. 표제부에 남겨 두면
        # 양식의 빈 박스가 그대로 찍히고, 그 뒤에 우리가 만든 박스가 또 붙는다.
        number_box = self._find_number_box(body_root)
        box_child = number_box[0] if number_box else None

        header_children = []
        for child in list(body_root):
            c_text = "".join([t.text for t in child.findall(f".//{{{HP_NS}}}t") if t.text])
            if "□" in c_text:
                break
            if level0_para and child.attrib.get("paraPrIDRef") == level0_para:
                break
            if box_child is not None and child is box_child:
                break
            header_children.append(child)

        # 제목 자리에 아무 표시어도 없는 양식이 있다. 단일형 양식 B 의
        # 제목 칸은 18pt 공백 한 칸뿐이라 "제목" 같은 글자로는 찾을 수 없다.
        # 이럴 때는 표제부에서 글꼴이 가장 큰 빈 문단을 제목 자리로 본다.
        if not title_set and header_children:
            heights = {}
            for cp in hdr_root.findall(f".//{{{HH_NS}}}charPr"):
                cid, ht = cp.attrib.get("id"), cp.attrib.get("height")
                if cid and ht and ht.isdigit():
                    heights[cid] = int(ht)
            best = None       # (글자크기, run 요소)
            for hc in header_children:
                for para in hc.findall(f".//{{{HP_NS}}}p"):
                    text = "".join(t.text or "" for t in para.findall(f".//{{{HP_NS}}}t"))
                    if text.strip():          # 이미 내용이 있으면 건드리지 않는다
                        continue
                    for run in para.findall(f".//{{{HP_NS}}}run"):
                        em = heights.get(run.attrib.get("charPrIDRef"), 0)
                        if best is None or em > best[0]:
                            best = (em, run)
            if best and best[0] >= 1500:      # 본문 크기보다 커야 제목으로 본다
                run = best[1]
                ts = run.findall(f"{{{HP_NS}}}t")
                if ts:
                    ts[0].text = doc_title
                else:
                    ET.SubElement(run, f"{{{HP_NS}}}t").text = doc_title
                print(f"[*] 제목 표시어가 없어 표제부의 가장 큰 글꼴 자리"
                      f"({best[0]/100:g}pt)에 제목을 넣습니다")

        new_body_root = ET.Element(body_root.tag, body_root.attrib)
        # 표제부·절 띠는 '앞에 놓인 표'가 아니다. 그 뒤부터가 본문이므로
        # 어디서부터 뒤를 돌아볼지를 자리마다 적어 둔다(AGENTS.md 10-12).
        본문바닥 = {}

        # 표제부의 제목 띠는 절마다 새로 찍는다(AGENTS.md 10-3). 절이 없는
        # 원고에서는 예전처럼 맨 앞에 한 번만 붙인다.
        title_band, header_rest = self._title_band(header_children)
        has_chapters = any(sec.get("chapter") for sec in sections)
        # 표지가 있는 양식에서만 띠를 절 이름으로 바꾼다. 표지가 없는 양식은
        # 이 띠가 곧 문서 제목 자리여서, 절 이름으로 덮으면 제목이 사라진다.
        per_chapter_band = bool(title_band is not None and has_chapters and is_full)

        def strip_linesegs(node):
            """저장된 줄 위치는 지운다. 남겨 두면 아래한글이 옛 배치로 그린다."""
            for lsa in node.findall(f".//{{{HP_NS}}}linesegarray"):
                for parent in node.iter():
                    if lsa in list(parent):
                        parent.remove(lsa)
            return node

        if per_chapter_band:
            print("[*] 절마다 표제부를 답니다 — 제목 띠는 절 이름으로 채웁니다")
        else:
            for hc in header_children:
                new_body_root.append(strip_linesegs(hc))
        본문바닥[id(new_body_root)] = len(new_body_root)

        # 양식별 스타일 ID 프로파일 (옛 양식에 맞춰 둔 값)
        # 단일형 A: paraPr 16(□), 22(ㅇ), 23(-), 15(*) | charPr 31(□), 42(ㅇ), 42(-), 50(*)
        # 표지형 양식 B: paraPr 28(□), 19(ㅇ), 20(-), 21(*) | charPr 27(□), 36(ㅇ), 36(-), 57(*)
        # 단일형 양식 C: paraPr 25(□), 18(ㅇ), 19(-), 20(*) | charPr 22(□), 31(ㅇ), 31(-), 47(*)
        if legacy_form:
            p_profile = {
                "level0": {"paraPr": "16", "charPr": "31"},
                "level1": {"paraPr": "22", "charPr": "42"},
                "level2": {"paraPr": "23", "charPr": "42"},
                "level3": {"paraPr": "15", "charPr": "50"},
                "spacer": {"paraPr": "16", "charPr": "31"}
            }
            target_para_ids = {"16": "level0", "22": "level1", "23": "level2", "15": "level3"}
        elif is_full:
            p_profile = {
                "level0": {"paraPr": "28", "charPr": "27"},
                "level1": {"paraPr": "19", "charPr": "36"},
                "level2": {"paraPr": "20", "charPr": "36"},
                "level3": {"paraPr": "21", "charPr": "57"},
                "spacer": {"paraPr": "28", "charPr": "27"}
            }
            target_para_ids = {"28": "level0", "19": "level1", "20": "level2", "21": "level3"}
        else:
            p_profile = {
                "level0": {"paraPr": "25", "charPr": "22"},
                "level1": {"paraPr": "18", "charPr": "31"},
                "level2": {"paraPr": "19", "charPr": "31"},
                "level3": {"paraPr": "20", "charPr": "47"},
                "spacer": {"paraPr": "25", "charPr": "22"}
            }
            target_para_ids = {"25": "level0", "18": "level1", "19": "level2", "20": "level3"}

        # ── 템플릿에서 스타일 ID 자동 검출 (하드코딩 표보다 우선) ──────────────
        # 위의 하드코딩 표는 템플릿을 아래한글에서 한 번이라도 편집·저장하면
        # 무효가 된다. 아래한글이 저장할 때 paraPr/charPr 번호를 재배치하기
        # 때문이다. (실제로 사용자가 본문 정렬을 양쪽정렬로 바꿔 저장하자
        #  표지형 양식 기준 대제목 16→30, 중항목 22→21, 소항목 23→22,
        #  세부항목 15→31 로 전부 바뀌어, 코드가 엉뚱한 문단에 서식을 적용하고
        #  정작 진짜 대제목은 손도 대지 않고 있었다.)
        # 따라서 템플릿 본문에 들어 있는 □/ㅇ/-/* 예시행이 실제로 참조하는
        # 번호를 직접 읽어서 쓴다. 이렇게 하면 번호가 어떻게 바뀌든, 또 앞으로
        # 어떤 새 템플릿이 오든 그대로 대응된다.
        if detected:
            for lvl, cfg in detected.items():
                p_profile[lvl] = cfg
            # 검출되지 않은 레벨은 내장 기본 프로파일(다른 양식의 번호)에
            # 남겨 두면 안 된다. 이 양식 안에서 새로 만들어 준다.
            p_profile = self._fill_missing_levels(hdr_root, p_profile, detected)
            p_profile["spacer"] = p_profile["level0"]
            # 글머리표로 계층을 지시하는 레벨은 아래한글이 기호와 내어쓰기를
            # 직접 그린다. 여백을 덮어쓰면 양식이 정한 위치가 무너지고,
            # 불릿을 글자로 넣으면 기호가 둘로 보인다. 통째로 손대지 않는다.
            autobullet = {lvl for lvl in self.LEVEL_ORDER
                          if p_profile.get(lvl, {}).get("autobullet")}
            target_para_ids = {p_profile[lvl]["paraPr"]: lvl
                               for lvl in self.LEVEL_ORDER
                               if lvl in p_profile and lvl not in autobullet}
            if autobullet:
                print("[*] 글머리표 사용 레벨(서식 유지): " + ", ".join(sorted(autobullet)))
            print(f"[*] 템플릿 스타일 자동 검출: "
                  + ", ".join(f"{l}=paraPr{c['paraPr']}/charPr{c['charPr']}"
                              for l, c in sorted(detected.items())))
        else:
            autobullet = set()
            print("[!] 템플릿에서 □/ㅇ/-/* 예시행을 찾지 못해 내장 기본 프로파일을 사용합니다.")

        # ── 접두문자에서 공백 문자를 제거하기 위한 준비 ────────────────────────
        # 양쪽정렬은 "공백 문자"를 늘리거나 줄여서 줄을 맞춘다. 그래서 접두문자
        # ("□ ", " ㅇ " 등) 안에 공백이 들어 있으면 그 폭이 문단마다 달라지고,
        # 첫 줄의 본문 시작 위치도 따라서 달라진다. (실측: 같은 대제목인데도
        # 문단마다 20.7 / 21.5 / 22.3 / 24.9 pt 로 제각각이었다. 자연 상태
        # 21.38pt 기준으로 90%~150% 사이에서 압축·확장된 값들이다.)
        #
        # 따라서 접두문자에서 공백 문자를 아예 없앤다. 대신
        #   · 불릿 앞의 공백들 -> 문단 왼쪽 여백(margin.left)
        #   · 불릿 뒤의 간격   -> 불릿 글자만의 자간(charPr spacing)
        # 으로 옮긴다. 둘 다 "문자"가 아니라 서식 값이므로 양쪽정렬이 건드리지
        # 못하고, 결과적으로 본문 시작 위치가 모든 문단에서 완전히 동일해진다.
        LEADING_SPACES = {"level0": 0, "level1": 1, "level2": 3, "level3": 5}
        HANGUL_BULLETS = ("□", "ㅇ", "o", "O", "○")   # 전각(1em) 글자
        MAX_SPACING = 50   # 아래한글 자간 상한(%)

        bullet_char_prs = {}   # level -> 불릿 전용 charPr id
        para_margins = {}      # level -> (left, intent)
        bullet_glyph = {}      # level -> 양식이 정한 기호 글자

        char_props = hdr_root.find(f".//{{{HH_NS}}}charProperties")
        next_char_id = max(
            (int(cp.attrib["id"]) for cp in hdr_root.findall(f".//{{{HH_NS}}}charPr")
             if cp.attrib.get("id", "").isdigit()),
            default=0) + 1

        DEFAULT_BULLETS = {"level0": "□", "level1": "ㅇ", "level2": "-", "level3": "*"}

        # ── 글머리표 레벨을 우리가 그리는 방식으로 돌린다 ───────────────
        # 아래한글이 기호를 그리면 넘어간 줄의 자리도 한글이 정하는데, 그 자리가
        # 첫 줄의 본문 시작과 어긋난다(ICT동향 양식 ◯ 실측 +3.60pt).
        # 기호를 글자로 넣고 불릿 run 을 따로 두면 첫 줄은 여백+기호폭,
        # 넘어간 줄은 여백+내어쓰기가 되므로, 둘을 같은 값으로 두면 어긋날 수
        # 없다. 기호 폭은 짐작하지 않고 잰 값(AUTOBULLET_GLYPH_EM)을 쓴다 —
        # 어림값 1.0em 으로 두었다가 ■ -4.20 / ◯ -9.12pt 로 어긋난 적이 있다.
        그린레벨 = set()      # 글머리표 대신 우리가 기호를 찍는 레벨
        바꾼레벨 = {}
        for lvl in sorted(autobullet):
            pid = p_profile[lvl]["paraPr"]
            글자 = p_profile[lvl].get("bullet")
            비율 = self.AUTOBULLET_GLYPH_EM.get(글자)
            face = self._bullet_face(hdr_root, pid)
            if not (글자 and 비율 and face):
                if 글자:
                    print("[!] %s 기호 %r 의 폭을 재 둔 적이 없어 그대로 둡니다 "
                          "— dev_scripts/measure_bullet_width.py 로 재십시오" % (lvl, 글자))
                continue
            기호크기 = self._char_height(hdr_root, face)
            원하는폭 = self._autobullet_gap(hdr_root, pid, p_profile[lvl]["charPr"])
            if not (기호크기 and 원하는폭):
                continue
            기호폭 = 기호크기 * 비율
            자간 = int(round((원하는폭 / 기호폭 - 1) * 100))
            자간 = max(-50, min(50, 자간))         # 아래한글 자간 한계
            폭 = int(round(기호폭 * (1 + 자간 / 100.0)))
            바꾼레벨[lvl] = (글자, face, 자간, 폭, self._para_left(hdr_root, pid))

        for lvl, (글자, face, 자간, 폭, 왼쪽) in sorted(바꾼레벨.items()):
            새 = self._clone_char_pr_with_spacing(hdr_root, char_props, face,
                                                  자간, next_char_id)
            if 새 is None:
                continue
            bullet_char_prs[lvl] = str(next_char_id)
            bullet_glyph[lvl] = 글자
            next_char_id += 1
            그린레벨.add(lvl)
            target_para_ids[p_profile[lvl]["paraPr"]] = lvl
            para_margins[lvl] = (왼쪽, -폭)
            self._drop_heading(hdr_root, p_profile[lvl]["paraPr"])
            self._write_margin(hdr_root, p_profile[lvl]["paraPr"], 왼쪽, -폭)
            print("[*] %s 글머리표를 글자로 그립니다 %r · 자간 %d%% → "
                  "불릿 %d / 본문 %d (넘어간 줄도 같은 자리)"
                  % (lvl, 글자, 자간, 왼쪽, 왼쪽 + 폭))

        for lvl in self.PREFIX_MULTIPLIER:
            if lvl not in p_profile or lvl in autobullet:
                continue
            base_id = p_profile[lvl]["charPr"]
            base_cp = None
            for cp in hdr_root.findall(f".//{{{HH_NS}}}charPr"):
                if cp.attrib.get("id") == base_id:
                    base_cp = cp
                    break
            if base_cp is None or char_props is None:
                continue
            em = int(base_cp.attrib.get("height", "1500"))

            # 들여쓰기 칸수와 불릿 글자는 양식이 정한다. 양식이 말해 주지
            # 않은 레벨(예시행이 없는 경우)만 내장 기본값으로 메운다.
            cfg = p_profile[lvl]
            leading = cfg.get("leading", LEADING_SPACES[lvl])
            bullet_ch = cfg.get("bullet", DEFAULT_BULLETS[lvl])

            # 불릿 글자 자체의 폭: 전각(□/ㅇ)은 1em, 반각(-/*)은 0.5em
            glyph = em if bullet_ch in HANGUL_BULLETS else em / 2

            # 접두문자 전체 폭 = 선행 공백 + 불릿 + 한 칸
            # 글자 크기도 양식의 charPr에서 온 값(em)이므로, 글꼴 크기가 다른
            # 양식은 자동으로 다른 폭이 나온다.
            left = round(leading * (em / 2) * self.SPACING_FACTOR)
            prefix_total = round((leading * (em / 2) + glyph + em / 2) * self.SPACING_FACTOR)
            gap = prefix_total - left                     # 불릿이 차지해야 할 폭

            spacing_pct = round((gap / glyph - 1) * 100)
            if spacing_pct > MAX_SPACING:
                # 자간이 상한(50%)을 넘는 경우 — 불릿이 영문 반각(-, *)이라
                # 필요한 간격이 글자폭의 2배 가까이 될 때 발생한다.
                # 이때 불릿을 오른쪽으로 밀어 본문 위치를 억지로 맞추면
                # 불릿 자체가 제자리를 벗어난다(세부항목 * 가 한 칸 밀려 보이던
                # 원인). 불릿 위치가 더 중요하므로 left는 원래 자리에 두고,
                # 본문 시작을 그만큼 앞당긴다. 첫 줄과 다음 줄은 여전히
                # left + |intent| 로 정확히 일치하므로 열 정렬은 유지된다.
                spacing_pct = MAX_SPACING
                gap = round(glyph * (1 + MAX_SPACING / 100))

            new_cp = copy.deepcopy(base_cp)
            new_cp.set("id", str(next_char_id))
            sp = new_cp.find(f"{{{HH_NS}}}spacing")
            if sp is None:
                sp = ET.SubElement(new_cp, f"{{{HH_NS}}}spacing")
            for attr in ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user"):
                sp.set(attr, str(spacing_pct))
            char_props.append(new_cp)
            char_props.set("itemCnt", str(len(char_props.findall(f"{{{HH_NS}}}charPr"))))

            bullet_char_prs[lvl] = str(next_char_id)
            para_margins[lvl] = (left, -gap)
            source = "양식" if "leading" in cfg else "기본값"
            print(f"[*]   {lvl}: {bullet_ch} 선행공백 {leading}칸({source}) "
                  f"{em/100:g}pt → 불릿 {left} / 본문 {left + gap}")
            next_char_id += 1

        # 외톨이 줄 방지에 필요한 값들
        body_width = self._body_width(body_root)
        spaced_cache = {}
        font_sizes_by_id = {
            cp.attrib.get("id"): int(cp.attrib.get("height", "1500"))
            for cp in hdr_root.findall(f".//{{{HH_NS}}}charPr")
            if (cp.attrib.get("height") or "").isdigit()}

        # 세 줄을 넘는 항목을 문장 끝에서 가른다. 폭과 글자 크기를 알아야
        # 몇 줄이 될지 셀 수 있으므로 여기서 한다(원고를 읽는 자리에서는
        # 아직 양식을 모른다).
        def _em_of(lv):
            이름 = "level%d" % lv
            cfg = p_profile.get(이름) or {}
            return font_sizes_by_id.get(str(cfg.get("charPr")), 1500)

        def _avail_of(lv):
            left, intent = para_margins.get("level%d" % lv, (0, 0))
            return max(1000, body_width - (left + abs(intent)))

        def _sp_of(lv):
            cfg = p_profile.get("level%d" % lv) or {}
            return self._effective_spacing(hdr_root, cfg.get("charPr"), p_profile)

        sections = self._긴항목_가르기(sections, _em_of, _avail_of, _sp_of)

        # 표제부 제목도 본문과 같은 규칙을 적용한다. 제목이 두 줄로 넘어가면서
        # 뒷줄에 몇 글자만 남는 모양("… 공공 한글문서 / 자동 작성")을 막는다.
        # 표제부 문단은 new_body_root 에 참조로 담기므로 여기서 고쳐도 반영된다.
        self._tighten_title(body_root, hdr_root, doc_title, spaced_cache,
                            font_sizes_by_id, body_width)

        # 소제목처럼 '-' 로 시작하는 표제부 줄은 접힌 줄을 첫 글자에 맞춘다
        # (AGENTS.md 10-8). 표지와 본문 표제부 양쪽에 있을 수 있다.
        self._hang_dashed_lines(body_root, hdr_root, font_sizes_by_id)
        if is_full and "Contents/section0.xml" in files:
            cover = ET.fromstring(files["Contents/section0.xml"])
            if self._hang_dashed_lines(cover, hdr_root, font_sizes_by_id):
                files["Contents/section0.xml"] = ET.tostring(
                    cover, encoding="utf-8", xml_declaration=True)

        def create_p(para_pr_id, char_pr_id, text="", column_break="0", level=None):
            p = ET.Element(f"{{{HP_NS}}}p")
            p.set("id", "0")
            p.set("paraPrIDRef", str(para_pr_id))
            p.set("styleIDRef", "0")
            p.set("pageBreak", "0")
            p.set("columnBreak", str(column_break))
            p.set("merged", "0")

            # 불릿이 있는 문단은 [불릿 전용 run] + [본문 run] 두 개로 나눠서,
            # 접두문자의 공백을 텍스트에서 제거한다.
            # 글머리표 레벨은 아래한글이 기호를 그리므로, 원고의 표시 문자는
            # 떼어 내고 내용만 넣는다. 그대로 두면 기호가 둘로 보인다.
            if level in autobullet and level not in 그린레벨 and text:
                stripped = text.lstrip(" ")
                if stripped and stripped[0] in self._LEVEL_SYMBOLS:
                    text = stripped[1:].lstrip(" ")

            bullet_cp = bullet_char_prs.get(level) if level else None
            if bullet_cp and text:
                stripped = text.lstrip(" ")
                if stripped and stripped[0] in self._LEVEL_SYMBOLS:
                    # 글머리표를 글자로 바꾼 레벨은 양식이 정한 기호를 쓴다.
                    # 원고의 표시 문자(□/ㅇ)를 그대로 찍으면 모양이 달라진다.
                    bullet = bullet_glyph.get(level, stripped[0])
                    body = stripped[1:].lstrip(" ")
                    r1 = ET.SubElement(p, f"{{{HP_NS}}}run")
                    r1.set("charPrIDRef", bullet_cp)
                    ET.SubElement(r1, f"{{{HP_NS}}}t").text = bullet
                    r2 = ET.SubElement(p, f"{{{HP_NS}}}run")
                    # 마지막 줄에 몇 글자만 남으면 자간을 좁혀 윗줄로 끌어올린다.
                    key = self.widow_key(body)
                    if key in self.widow_overrides:
                        sp = self.widow_overrides[key]      # 렌더링으로 정한 값
                    else:
                        avail = body_width - (para_margins.get(level, (0, 0))[0]
                                              + abs(para_margins.get(level, (0, 0))[1]))
                        em = font_sizes_by_id.get(str(char_pr_id), 1500)
                        sp = self._widow_spacing(
                            body, em, avail,
                            기본자간=self._effective_spacing(
                                hdr_root, char_pr_id, p_profile))
                    r2.set("charPrIDRef", self._spaced_char_pr(
                        hdr_root, spaced_cache, char_pr_id, sp))
                    if body:
                        ET.SubElement(r2, f"{{{HP_NS}}}t").text = body
                    return p

            r = ET.SubElement(p, f"{{{HP_NS}}}run")
            # 글머리표 레벨은 불릿 run 이 없어 위쪽 갈래를 타지 않는다.
            # 그래서 여태 이 레벨들만 짧은 마지막 줄 처리를 못 받고 있었다.
            cp_id = str(char_pr_id)
            if level and text and level in para_margins:
                key = self.widow_key(text)
                if key in self.widow_overrides:
                    sp = self.widow_overrides[key]
                else:
                    left, intent = para_margins[level]
                    avail = body_width - (left + abs(intent))
                    em = font_sizes_by_id.get(str(char_pr_id), 1500)
                    sp = self._widow_spacing(
                        text, em, avail,
                        기본자간=self._effective_spacing(
                            hdr_root, char_pr_id, p_profile))
                if sp:
                    cp_id = self._spaced_char_pr(hdr_root, spaced_cache,
                                                 char_pr_id, sp)
            r.set("charPrIDRef", cp_id)
            if text:
                t = ET.SubElement(r, f"{{{HP_NS}}}t")
                t.text = text
            return p

        # 빈 줄에 쓸 문단서식. 대제목 서식을 그대로 쓰면 안 된다 — 글머리표를
        # 쓰는 양식에서는 아래한글이 빈 문단에도 기호를 그려서, 내용 없는 ■ 가
        # 줄줄이 찍힌다. 글머리표가 붙지 않은 서식을 따로 마련한다.
        spacer_cfg = dict(p_profile["spacer"])
        if p_profile.get("level0", {}).get("autobullet"):
            plain = self._clone_para_pr(hdr_root, spacer_cfg["paraPr"])
            if plain:
                for pp in hdr_root.findall(f".//{{{HH_NS}}}paraPr"):
                    if pp.attrib.get("id") == plain:
                        head = pp.find(f"{{{HH_NS}}}heading")
                        if head is not None:
                            head.set("type", "NONE")
                        break
                spacer_cfg["paraPr"] = plain
                print(f"[*] 빈 줄용 서식 신설(글머리표 제거): paraPr{plain}")

        center_para_pr = self._center_para_pr(hdr_root)
        # 표 제목은 표와 한 쪽에 있어야 한다(AGENTS.md 10-4).
        keep_cache = {}
        caption_para_pr = self._keep_with_next_para_pr(hdr_root, keep_cache, center_para_pr)

        # 표를 넣을 준비. 양식에 들어 있는 표를 본으로 삼고, 서식은 글꼴·크기로
        # 찾는다(docs/표_서식_규칙.md). 양식에 표가 없으면 표는 건너뛴다.
        # 표 본은 양식의 표에서 뜬다. 쓸 만한 표가 없으면 등록된 다른 양식
        # (full 우선)에서 빌려 온다(AGENTS.md 10-7).
        tbl_proto = table_builder.find_prototype(hdr_root, body_root)
        if tbl_proto is None:
            tbl_proto = table_builder.borrow_prototype(hdr_root)
        tbl_style = (table_builder.detect_styles(hdr_root, p_profile["level1"]["charPr"])
                     if tbl_proto is not None else None)
        # 표 본의 가로를 기억해 둔다. 그림을 같은 폭으로 넣기 위한 것이다.
        self.table_width = None
        if tbl_proto is not None:
            sz = tbl_proto.find(f"{{{HP_NS}}}sz")
            if sz is not None and sz.attrib.get("width", "").isdigit():
                self.table_width = int(sz.attrib["width"])
            print("[*] 표 본: %s열 · 제목=charPr%s 열제목=charPr%s 내용=charPr%s%s"
                  % (tbl_proto.attrib.get("colCnt"), tbl_style["title"],
                     tbl_style["head"], tbl_style["body"],
                     (" · 가로 %d (그림도 이 폭)" % self.table_width)
                     if self.table_width else ""))

        # 절 번호 박스는 위에서 찾아 두었다. "절 : 제목" 마다 하나씩 복제해 넣는다.
        chapter_no = 0
        chapter_labels = []
        current_chapter = object()      # 첫 비교에서 반드시 달라지도록

        # 한 줄을 띄우는 높이. 빈 문단 하나가 차지하던 만큼이다.
        line_gap = self._block_gap()
        gapped_cache = {}

        def add_spacer(target):
            """앞 문단의 아래 여백으로 한 줄만큼을 벌린다.

            빈 문단을 넣는 방식은 오래 썼지만 쪽 경계에서 무너진다. 빈 문단이
            쪽 끝에 걸리면 다음 쪽 맨 위로 넘어가 쪽이 빈 줄로 시작한다(실제로
            여러 쪽에서 그랬다). 빈 줄을 지우면 뒤쪽 쪽 나눔이 통째로 밀려
            다른 자리에 같은 일이 생겨, 고칠수록 자리만 옮겨 다녔다.

            아래 여백은 쪽 끝에서 그대로 사라진다. 그래서 어느 자리에 걸리든
            다음 쪽 맨 위에 빈 줄이 생기지 않는다. 벌어지는 높이는 같다.
            """
            if not len(target):
                return
            last = target[-1]
            if last.tag != f"{{{HP_NS}}}p":
                return
            base = last.attrib.get("paraPrIDRef")
            if base is None:
                return
            # 양식이 이미 빈 문단으로 사이를 벌려 둔 자리가 있다(참고1 표제부
            # 아래가 그렇다). 거기에 여백까지 더하면 간격이 두 배가 된다.
            empty = (not "".join(t.text or "" for t in last.iter(f"{{{HP_NS}}}t")).strip()
                     and last.find(f".//{{{HP_NS}}}pic") is None
                     and last.find(f".//{{{HP_NS}}}tbl") is None)
            if empty:
                return
            last.set("paraPrIDRef", self._gapped_para_pr(
                hdr_root, gapped_cache, base, line_gap))

        # 절 표제부 아래를 띄우는 빈 문단. 양식의 참고1 쪽이 쓰는 그 서식을
        # 그대로 가져다 쓴다. 없는 양식에서만 15pt 로 만들어 쓴다.
        band_spacer = self._band_spacer(files, is_full)
        if band_spacer:
            # 예외: 절 띠와 참고1 띠는 서로 다른 표(3행1열 vs 1행3열)여서 높이가
            # 다르다. 같은 15pt 빈 줄을 넣어도 눈에 보이는 간격이 4pt 벌어진다
            # (참고1 31.3pt vs 절 띠 35.2pt). 절 띠 쪽만 그만큼 깎아 맞춘다.
            # 재서 정한 값이므로 양식별로 template_geometry.json 에서 바꿀 수 있다.
            band_spacer = self._trim_band_spacer(hdr_root, band_spacer)
            if per_chapter_band:
                print("[*] 절 표제부 아래 빈 줄: 양식의 참고 쪽 서식에서 %.1fpt 깎아 씁니다"
                      " (paraPr%s/charPr%s)" % ((self._band_trim() / 100.0,) + band_spacer))
        else:
            band_spacer = (
                table_builder.clone_para_pr(hdr_root, spacer_cfg["paraPr"], 160),
                table_builder.clone_char_pr(hdr_root, spacer_cfg["charPr"], height=1500)
                or spacer_cfg["charPr"])
            if per_chapter_band:
                print("[*] 절 표제부 아래 빈 줄: 양식에 본이 없어 15pt 로 만듭니다")

        def 표로끝남(target):
            """바로 앞에 놓인 것이 표인가. 빈 여백 문단은 건너뛰고 본다."""
            바닥 = 본문바닥.get(id(target), 0)
            for el in reversed(list(target)[바닥:]):
                if el.tag != f"{{{HP_NS}}}p":
                    continue
                if el.find(f".//{{{HP_NS}}}tbl") is not None:
                    return True
                글 = "".join(t.text or "" for t in el.iter(f"{{{HP_NS}}}t")).strip()
                if 글 or el.find(f".//{{{HP_NS}}}pic") is not None:
                    return False
            return False

        def thin_blank(target):
            """표제부 아래를 빈 줄 하나로 띄운다.

            **쪽 맨 위가 확정된 자리**여서 빈 줄을 써도 안전하다. 띠에 쪽 넘김이
            걸려 있어 그 빈 줄이 다음 쪽으로 밀려날 수가 없다. 아래 여백 대신
            빈 줄을 쓰는 까닭은 손질 때문이다 — 지우려면 엔터 한 번이면 된다.
            """
            target.append(create_p(band_spacer[0], band_spacer[1], ""))

        def emit_items(target, items):
            """항목 하나하나를 문단·그림·표로 바꿔 붙인다.

            본문과 참고1이 같은 원고 문법을 쓰므로 같은 함수로 처리한다.
            따로 두었더니 참고1 쪽만 그림·표를 몰라 원고에 넣으면 터졌다.
            """
            앞항목 = {"level": None}

            def 표그림사이(target, 이번):
                """표 뒤에 덩어리나 대제목이 오면 그 사이에 빈 줄을 하나 둔다.

                여백만으로는 표 격자와 그림이 서로 붙어 보인다. 이 자리는
                앞뒤가 모두 덩어리(표·그림)여서 빈 줄이 쪽 맨 위로 밀려나도
                그 쪽은 어차피 덩어리로 시작한다 — 10-1 이 빈 줄을 꺼리는
                까닭(쪽이 빈 줄로 시작함)이 여기서는 성립하지 않는다.
                """
                앞 = 앞항목["level"]
                # 표 다음에 대제목(□)이 바로 오면 여백 6pt 만으로는 표 격자에
                # 붙어 보인다. 표·그림 사이와 같은 기준으로 한 줄 띄운다.
                붙음 = ({앞, 이번} == {"table", "image"}
                        or (앞 == "table" and 이번 == "대제목"))
                if 붙음:
                    # 본문 글자 크기로 둔다. 표 칸 글자(12pt)로 두면 줄이 얕아
                    # 한 줄만큼 벌어지지 않는다(재 보니 22pt 뿐이었다).
                    target.append(create_p(center_para_pr,
                                           p_profile["level1"]["charPr"], ""))

            for item in items:
                if item["level"] == "image":
                    표그림사이(target, "image")
                    pic_p = self._make_picture(files, item["path"],
                                               p_profile["level1"]["charPr"],
                                               center_para_pr,
                                               scale=item.get("scale", 1.0),
                                               image_width=getattr(self, "table_width", None))
                    if pic_p is not None:
                        # 그림 앞뒤로 한 줄씩 띄워 본문과 붙지 않게 한다.
                        add_spacer(target)
                        target.append(pic_p)
                        add_spacer(target)
                        앞항목["level"] = "image"
                    continue

                if item["level"] == "table":
                    표그림사이(target, "table")
                    if tbl_proto is None or not item["rows"]:
                        왜 = "행이 없습니다" if not item["rows"] else (
                            "이 양식에 표가 없고 빌려 올 양식도 없습니다 — "
                            "표가 있는 양식을 하나 등록하시면 그 서식을 그대로 씁니다")
                        print(f"[!] 표를 넣지 못했습니다({왜}): "
                              f"{item.get('caption', '')[:30]}")
                        continue
                    tbl = table_builder.make_table(tbl_proto, tbl_style, item["rows"])
                    # 표 앞의 빈 줄도 쪽 맨 위에 떨어질 수 있다. 그 자리로
                    # 지목된 표에서는 넣지 않는다(AGENTS.md 10-1).
                    if self.widow_key(item.get("caption", "")) not in self.blank_suppress:
                        add_spacer(target)
                    # 앞 쪽에 머리행만 남기고 갈린 표는 제목부터 넘긴다.
                    넘김 = self.widow_key(item.get("caption", "")) in self.page_break_before
                    if item.get("caption"):
                        # 제목만 쪽 끝에 남고 표가 넘어가지 않도록 붙여 둔다.
                        cap = create_p(caption_para_pr, tbl_style["title"],
                                       item["caption"])
                        if 넘김:
                            cap.set("pageBreak", "1")
                        target.append(cap)
                    holder = create_p(center_para_pr, tbl_style["body"], "")
                    if 넘김 and not item.get("caption"):
                        holder.set("pageBreak", "1")
                    holder.find(f"{{{HP_NS}}}run").append(tbl)
                    target.append(holder)
                    add_spacer(target)
                    앞항목["level"] = "table"
                    continue

                if item["level"] == 0:
                    표그림사이(target, "대제목")
                lvl_key = f"level{item['level']}"
                lvl_cfg = p_profile.get(lvl_key, p_profile["level1"])
                target.append(create_p(para_pr_id=lvl_cfg["paraPr"],
                                       char_pr_id=lvl_cfg["charPr"],
                                       text=item["text"], level=lvl_key))
                앞항목["level"] = "text"

        # 본문 문단 주입
        for s_idx, sec in enumerate(sections):
            chapter = sec.get("chapter")
            if chapter != current_chapter and chapter is not None:
                chapter_no += 1
                if per_chapter_band:
                    # 절마다 쪽을 새로 열고 그 절의 이름을 표제부에 단다.
                    # 절의 분량은 내용이 정한다. 쪽수를 맞추려고 늘리거나
                    # 줄이지 않는다.
                    label = self.chapter_label(chapter_no, chapter)
                    chapter_labels.append(label)
                    new_body_root.append(self._chapter_header(
                        title_band, doc_title, label, page_break=chapter_no > 1))
                    if chapter_no == 1:
                        # 소속·연락처가 있는 쪽은 양식이 정한 간격을 그대로 쓴다.
                        for hc in header_rest:
                            new_body_root.append(strip_linesegs(hc))
                    else:
                        # 소속·연락처가 없는 띠 아래는 6pt 빈 줄로 띄운다.
                        # 여백이 아니라 빈 줄인 까닭은 AGENTS.md 10-1 참고.
                        thin_blank(new_body_root)
                elif number_box is not None:
                    상자 = self._make_number_box(number_box, chapter_no, chapter)
                    # 번호 박스가 쪽 맨 끝에 걸리면 제목만 덩그러니 남고 내용은
                    # 다음 쪽으로 넘어간다. 표 제목에 쓰던 것과 같은 장치로
                    # 뒤 문단과 함께 넘어가게 한다.
                    상자.set("paraPrIDRef", self._keep_with_next_para_pr(
                        hdr_root, keep_cache, 상자.attrib.get("paraPrIDRef", "0")))
                    new_body_root.append(상자)
                    # 번호 박스와 첫 대제목이 붙으면 답답하다. 양식도 그 사이를
                    # 한 줄 띄워 두었으므로 같은 간격을 만든다.
                    add_spacer(new_body_root)
                else:
                    # 절을 담을 자리가 양식에 없다(표제부 띠도 번호 박스도 없음).
                    # 그렇다고 버리면 원고에 적은 절 이름이 문서에서 사라진다.
                    # 대제목 서식으로 이름만 한 줄 넣는다. 글머리(□)는 붙이지
                    # 않아 대제목과 구분된다.
                    label = self.chapter_label(chapter_no, chapter)
                    chapter_labels.append(label)
                    h = p_profile["level0"]
                    new_body_root.append(create_p(h["paraPr"], h["charPr"], label))
                    add_spacer(new_body_root)
                    if chapter_no == 1:
                        print("[*] 양식에 절 자리가 없어 절 이름을 대제목 서식으로 넣습니다")
                # 절 띠(표)도 본문의 표가 아니다. 그 뒤부터 다시 센다.
                본문바닥[id(new_body_root)] = len(new_body_root)
                current_chapter = chapter

            h_cfg = p_profile["level0"]
            # 앞 묶음이 표로 끝났으면 대제목(□) 앞에 빈 줄을 하나 둔다.
            # 여백 6pt 만으로는 표 격자에 제목이 붙어 보인다(2·3쪽이 그랬다).
            if 표로끝남(new_body_root):
                new_body_root.append(create_p(center_para_pr, h_cfg["charPr"], ""))
            new_body_root.append(create_p(para_pr_id=h_cfg["paraPr"], char_pr_id=h_cfg["charPr"],
                                          text=sec["title"], level="level0"))

            emit_items(new_body_root, sec["items"])

            if s_idx < len(sections) - 1:
                # 쪽이 빈 줄로 시작하지 않도록, 지정된 자리에서는 건너뛴다.
                nxt = sections[s_idx + 1]["title"]
                if self.widow_key(nxt.lstrip("□■▪◼ ")) not in self.blank_suppress:
                    add_spacer(new_body_root)

        # 절 표제부에 들어간 이름도 본문과 같은 꼬리 규칙을 적용한다. 문서
        # 제목이 아니라 절 이름이 들어가므로 위에서 한 번 한 것으로는 모자란다.
        for label in chapter_labels:
            self._tighten_title(new_body_root, hdr_root, label, spaced_cache,
                                font_sizes_by_id, body_width)

        files[body_sec_name] = ET.tostring(new_body_root, encoding="utf-8", xml_declaration=True)

        # -------------------------------------------------------------
        # 3. 참고1 섹션 처리 (section1.xml 또는 section2.xml)
        # 원본 문서에서 REF_TITLE_MARKERS로 시작하는 대제목이 있으면 그 내용을 그대로 옮기고,
        # 없으면 하드코딩된 대체 문구 없이 "별도 참고자료 없음"만 표시한다 (내용 날조 금지).
        # -------------------------------------------------------------
        ref_sec_name = "Contents/section2.xml" if is_full else ("Contents/section1.xml" if "Contents/section1.xml" in files else None)

        # 참고 자료가 없으면 참고 쪽을 만들지 않는다(AGENTS.md 10-6).
        # 예전에는 "별도 참고자료 없음"이라고 적힌 쪽을 한 장 넣었는데,
        # 읽는 사람에게는 아무것도 알려 주지 않으면서 쪽수만 한 장 늘었다.
        if ref_sec_name and not ref_sections:
            if self._drop_section(files, ref_sec_name, hdr_root):
                print("[*] 참고 자료가 없어 참고 쪽을 만들지 않습니다")
            ref_sec_name = None

        if ref_sec_name and ref_sec_name in files:
            ref_root = ET.fromstring(files[ref_sec_name])

            first_title = (ref_sections[0]["title"][2:].strip()
                           if ref_sections[0]["title"].startswith("□")
                           else ref_sections[0]["title"])
            ref_title = first_title

            # 상단 참고 헤더 표 텍스트 치환 ("참고1" 라벨은 고정 문구이므로 유지, "제목" 자리만 교체)
            for t_el in ref_root.findall(f".//{{{HP_NS}}}t"):
                if t_el.text:
                    stripped = t_el.text.strip()
                    if stripped == "제목":
                        t_el.text = ref_title
                    elif "HY헤드라인M" in t_el.text:
                        t_el.text = t_el.text.replace("HY헤드라인M", ref_title)
                    elif "16Point" in t_el.text:
                        t_el.text = t_el.text.replace("16Point", "").strip()

            # 상단 헤더 표 추출 (□ 등장 전까지)
            ref_header_children = []
            for child in list(ref_root):
                c_text = "".join([t.text for t in child.findall(f".//{{{HP_NS}}}t") if t.text])
                if "□" in c_text:
                    break
                ref_header_children.append(child)

            new_ref_root = ET.Element(ref_root.tag, ref_root.attrib)
            for hc in ref_header_children:
                for lsa in hc.findall(f".//{{{HP_NS}}}linesegarray"):
                    for parent in hc.iter():
                        if lsa in list(parent):
                            parent.remove(lsa)
                new_ref_root.append(hc)
            본문바닥[id(new_ref_root)] = len(new_ref_root)

            for s_idx, sec in enumerate(ref_sections):
                # 첫 참고 섹션의 제목은 이미 참고1 페이지 머리표에 들어갔다.
                # 여기서 또 찍으면 같은 문구가 두 줄 연달아 나온다. 제목 줄만
                # 건너뛰고 그 아래 항목들은 그대로 넣는다.
                if s_idx > 0:
                    h_cfg = p_profile["level0"]
                    new_ref_root.append(create_p(para_pr_id=h_cfg["paraPr"],
                                                 char_pr_id=h_cfg["charPr"],
                                                 text=sec["title"], level="level0"))
                emit_items(new_ref_root, sec["items"])
                if s_idx < len(ref_sections) - 1:
                    add_spacer(new_ref_root)

            files[ref_sec_name] = ET.tostring(new_ref_root, encoding="utf-8", xml_declaration=True)

        # -------------------------------------------------------------
        # 3. header.xml 스타일 및 정밀 1:1 수직 일치 내어쓰기 패치 (공공문서 표준 일치)
        # -------------------------------------------------------------

        # [내어쓰기 모델 - 실측으로 확정]
        # 실제 사람이 아래한글로 작성한 원본 문서(uploads/1.hwp)의 DocInfo
        # HWPTAG_PARA_SHAPE를 직접 파싱한 결과, □/ㅇ/* 문단이 예외 없이
        # left=0 이고 indent만 음수(대제목 약 -4000, 중항목 약 -5400 등)였다.
        # 이 사실과 그동안 관찰된 현상들을 종합하면 실제 동작 모델은 다음과 같다:
        #
        #     첫 줄(□/ㅇ/-/* 위치) = left
        #     다음 줄(줄바꿈 후)     = left + |intent|
        #
        # 이 모델은 지금까지의 모든 관찰과 일치한다:
        #  - 템플릿 대제목(left=0)에서 커서가 "1칸"으로 표시됨 (첫 줄 = left = 0)
        #  - left를 -1330으로 바꿨을 때 "-2칸"이 표시됨 (첫 줄이 음수 위치가 됨)
        #  - 대제목 |intent|=3580 인데 접두문자 "□ " 폭은 2250 이므로,
        #    다음 줄이 1330 만큼 오른쪽으로 밀려 보이던 현상과 정확히 일치
        #
        # 따라서 수정 방법: left는 0 그대로 두어 첫 글자 절대 위치를 보존하고
        # (지금까지 세 번 실패한 원인이 바로 left를 건드린 것), |intent|만
        # 접두문자 폭과 같게 맞춘다. 접두문자 폭 = 글자크기 x 배율이며,
        # 배율은 core/build_perfect_doc.py가 쓰던 값과 동일하다
        # (전각 □/ㅇ = 1.0, 반각 공백/-/* = 0.5 로 계산한 결과).
        #   대제목 '□ '     = 1.5배 -> 15pt: 2250
        #   중항목 ' ㅇ '    = 2.0배 -> 15pt: 3000
        #   소항목 '   - '   = 2.5배 -> 15pt: 3750
        #   세부항목 '     * ' = 3.5배 -> 13pt: 4550
        # case/default 두 분기의 원래 1:2 비율은 그대로 유지한다.
        PREFIX_MULTIPLIER = self.PREFIX_MULTIPLIER

        # 자간(%) — 아래한글 Alt+Shift+N 효과. 아래 두 곳에서 함께 쓰인다:
        #   (1) charPr의 hh:spacing 값
        #   (2) 접두문자 폭 계산 — 자간을 줄이면 접두문자(□/ㅇ/-/* 와 공백들)의
        #       실제 폭도 그만큼 줄어들므로, intent도 같은 비율로 줄여야 다음 줄이
        #       본문 첫 글자와 정확히 맞는다.
        # 두 값이 어긋나면 정확히 그 비율만큼 다음 줄이 밀리므로 반드시 한 상수를
        # 공유한다. (실제로 자간만 -5%로 바꾸고 접두폭에 반영하지 않아, 중항목
        # 기준 150 HWPUNIT = 글자폭의 0.1배 만큼 밀렸던 버그가 있었다.)
        CHAR_SPACING = self.CHAR_SPACING
        SPACING_FACTOR = self.SPACING_FACTOR

        # [최소 공백 - 양쪽정렬 벌어짐 해소의 핵심]
        # paraPr@condense = 아래한글 문단모양의 "최소 공백". 공백을 최대 몇 %까지
        # 줄여도 되는지를 지정한다(0 = 전혀 못 줄임 = 최소공백 100%).
        # 0이면 양쪽정렬 시 공백을 늘리는 것만 가능해서, 긴 영어단어/특수기호 때문에
        # 단어가 다음 줄로 밀리면 남은 줄의 어절 간격이 눈에 띄게 벌어진다.
        # 값을 주면 아래한글이 공백을 줄여 다음 줄 첫 단어를 윗줄로 끌어올린다 —
        # 사용자가 Alt+Shift+N으로 손수 하던 작업을 아래한글 자체 엔진이 수행하며,
        # 실제 폰트 메트릭으로 계산하므로 줄바꿈 위치를 우리가 추정할 필요가 없다.
        # 값 20은 추측이 아니라 이 템플릿 자신의 관례다: 개요 1~7 스타일이 쓰는
        # paraPr 8~14가 모두 condense=20 이다(대상 문단 16/22/23/15만 0이었음).
        CONDENSE = "30"

        font_sizes = {}
        for cp in hdr_root.findall(f".//{{{HH_NS}}}charPr"):
            cid = cp.attrib.get("id")
            ht = cp.attrib.get("height")
            if ht and ht.isdigit():
                font_sizes[cid] = int(ht)

        # 문단 아래 여백을 주려고 복제한 서식들도 원본과 같은 계층이다.
        # 여기에 넣지 않으면 복제본만 양식의 옛 여백을 그대로 지녀, 그 문단의
        # 불릿과 다음 줄이 다른 열에 선다(각 묶음의 마지막 중항목이 한 칸
        # 왼쪽으로 밀려 보이던 원인). 복제는 이 패치보다 먼저 일어난다.
        for (base_id, _gap), clone_id in gapped_cache.items():
            if base_id in target_para_ids:
                target_para_ids[clone_id] = target_para_ids[base_id]

        for pp in hdr_root.findall(f".//{{{HH_NS}}}paraPr"):
            pid = pp.attrib.get("id")
            if pid in target_para_ids:
                lvl = target_para_ids[pid]
                pp.set("condense", CONDENSE)

                # 정렬 방식은 템플릿이 지정한 값을 그대로 둔다 — 절대 JUSTIFY로
                # 덮어쓰지 않는다.
                # 표지형_양식.hwpx 원본은 대제목(16)과 세부항목(15)을 LEFT로,
                # 중항목(22)과 소항목(23)만 JUSTIFY로 지정해 두었다. 과거 코드는
                # 네 레벨을 전부 JUSTIFY로 덮어썼는데, 양쪽정렬은 접두문자
                # ("□ " 의 공백)까지 늘리기 때문에 첫 줄의 본문 시작 위치가
                # 문단마다 달라지고, 고정된 intent 값과 어긋나 열이 안 맞았다.
                # (실제 사람이 만든 1.hwp에서 문단마다 indent가 -4028/-4134/
                #  -3924 처럼 제각각인 것도, 사람이 Shift+Tab으로 문단별
                #  늘어난 폭을 일일이 따라 맞춘 흔적이다.)
                # LEFT로 두면 공백이 늘어나지 않으므로 intent = 접두폭이
                # 모든 문단에서 정확히 맞는다.
                bs = pp.find(f"{{{HH_NS}}}breakSetting")
                if bs is not None:
                    # 한글은 아무 자리에서나 줄을 바꿔도 되지만(양쪽 정렬이
                    # 그래야 선다), **영문 낱말은 가운데를 자르면 안 된다.**
                    # 둘 다 BREAK_WORD 로 두었더니 "실험(Tanp / opo)의" 처럼
                    # 갈렸다. 양식도 영문은 KEEP_WORD 로 적어 두고 있었다.
                    bs.set("breakNonLatinWord", "BREAK_WORD")
                    bs.set("breakLatinWord", "KEEP_WORD")
                    # 대제목이 쪽 맨 끝줄에 홀로 남으면 다음 쪽으로 넘긴다.
                    # 제목만 남고 내용이 넘어가면 쪽이 어정쩡하게 끝난다.
                    # 복제본도 같이 걸리도록 이 패치 안에서 지정한다.
                    if lvl == "level0":
                        bs.set("keepWithNext", "1")

                # 접두문자에서 공백을 없애고 그만큼을 여백/자간으로 옮겼으므로,
                # 여기서는 그때 계산해 둔 (left, intent)를 그대로 기록한다.
                #   첫 줄(불릿) 위치 = left
                #   다음 줄 위치     = left + |intent|  (= 본문 시작 위치)
                # 공백 문자가 하나도 없으므로 양쪽정렬이 이 값을 흔들 수 없다.
                if lvl not in para_margins:
                    continue
                left_v, intent_v = para_margins[lvl]

                for case_el in pp.findall(f".//{{{HP_NS_SWITCH}}}case"):
                    for m in case_el.findall(f"{{{HH_NS}}}margin"):
                        for el in m.findall(f"{{{HC_NS}}}intent"):
                            el.set("value", str(intent_v))
                        for el in m.findall(f"{{{HC_NS}}}left"):
                            el.set("value", str(left_v))
                for default_el in pp.findall(f".//{{{HP_NS_SWITCH}}}default"):
                    for m in default_el.findall(f"{{{HH_NS}}}margin"):
                        for el in m.findall(f"{{{HC_NS}}}intent"):
                            el.set("value", str(intent_v * 2))
                        for el in m.findall(f"{{{HC_NS}}}left"):
                            el.set("value", str(left_v * 2))

        # 자간 -5% 최적화 (아래한글 Alt+Shift+N 효과, core/build_perfect_doc.py와 동일 수치)
        # 사용자가 실제 한글에서 확인한 절차: 대제목/중항목/소항목/세부항목 전체를
        # 선택해 Alt+Shift+N으로 자간을 줄이면, 압축된 폭만큼 다음 줄의 첫 단어가
        # 현재 줄로 100% 끌어올려진다 — 이게 "□/ㅇ/-/* 와 다음 단어 사이 간격이
        # 넓어 보이는" 문제의 실제 해결 절차였다. margin.left/intent를 건드리는
        # 대신, 실제 아래한글 사용자가 쓰는 이 방식을 그대로 재현한다.
        target_char_ids = {p_profile[lvl]["charPr"] for lvl in target_para_ids.values()}
        for cp in hdr_root.findall(f".//{{{HH_NS}}}charPr"):
            if cp.attrib.get("id") in target_char_ids:
                sp = cp.find(f"{{{HH_NS}}}spacing")
                if sp is not None:
                    for attr_name in ["hangul", "latin", "hanja", "japanese", "other", "symbol", "user"]:
                        sp.set(attr_name, str(CHAR_SPACING))
                else:
                    sp_el = ET.SubElement(cp, f"{{{HH_NS}}}spacing")
                    for attr_name in ["hangul", "latin", "hanja", "japanese", "other", "symbol", "user"]:
                        sp_el.set(attr_name, str(CHAR_SPACING))

        files["Contents/header.xml"] = ET.tostring(hdr_root, encoding="utf-8", xml_declaration=True)

        # -------------------------------------------------------------
        # 4. 안전한 HWPX 파일 저장
        # -------------------------------------------------------------
        os.makedirs(os.path.dirname(os.path.abspath(self.output_path)) or ".", exist_ok=True)
        final_output_path = self.output_path
        zf_out = None
        base, ext = os.path.splitext(self.output_path)
        for attempt in range(10):
            try:
                candidate = self.output_path if attempt == 0 else f"{base}_v{attempt}{ext}"
                zf_out = zipfile.ZipFile(candidate, "w", compression=zipfile.ZIP_DEFLATED)
                final_output_path = candidate
                if attempt > 0:
                    print(f"[!] 파일이 열려 있어 대체 파일명으로 저장합니다: {final_output_path}")
                break
            except PermissionError:
                continue

        if zf_out is None:
            import time
            final_output_path = f"{base}_{int(time.time())}{ext}"
            zf_out = zipfile.ZipFile(final_output_path, "w", compression=zipfile.ZIP_DEFLATED)

        with zf_out:
            if "mimetype" in files:
                zinfo = zipfile.ZipInfo("mimetype")
                zinfo.compress_type = zipfile.ZIP_STORED
                zinfo.flag_bits = 0
                zinfo.extra = b""
                zf_out.writestr(zinfo, files["mimetype"])

            for name, data in files.items():
                if name == "mimetype":
                    continue
                zf_out.writestr(name, data)

        print(f"[+] HWPX 빌드 성공: {final_output_path}")
        return final_output_path


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="공공 HWPX 통합 순정 빌더")
    parser.add_argument("--template", "-t", default="templates/기본_보고서.hwpx", help="템플릿 파일 경로")
    parser.add_argument("--data", "-d", default="1_analyzed_structured.txt", help="데이터 파일 경로")
    parser.add_argument("--output", "-o", default="output_docs/완성본.hwpx", help="출력 파일 경로")
    args = parser.parse_args()

    builder = UnifiedHwpxBuilder(template_path=args.template, data_path=args.data, output_path=args.output)
    res = builder.build()
    print(f"[+] 최종 생성 파일: {res} ({os.path.getsize(res)} bytes)")
