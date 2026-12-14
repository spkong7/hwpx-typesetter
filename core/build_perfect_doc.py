#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
공공문서 완벽 조판 HWPX 적응형 빌더 (AdaptiveDocBuilder)
- 공공기관 표준 양식 규격 준수
- 머리말(Header) 완전 보존
- 4단계 계층(□ -> ㅇ -> - -> *) 완벽 내어쓰기 및 2행 수직 정렬
- 폰트 크기/서식 100% 보존 (임의 굵게/강조 절대 금지)
- 제목 제외 전 단락 양쪽 정렬(JUSTIFY) 및 자간 -5% 최적화
"""

import os
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

HP_NS = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HS_NS = "http://www.hancom.co.kr/hwpml/2011/section"
HH_NS = "http://www.hancom.co.kr/hwpml/2011/head"
HC_NS = "http://www.hancom.co.kr/hwpml/2011/core"
HP_NS_SWITCH = "http://www.hancom.co.kr/hwpml/2011/paragraph"


class TypographyOptimizer:
    @staticmethod
    def clean_text(text: str) -> str:
        text = re.sub(r'[ \t]+', ' ', text)
        # 한국어 조사 접착
        text = re.sub(r'([A-Za-z0-9)\]\}])\s+(이|가|을|를|의|에|에서|로|으로|와|과|는|은|도|만|뿐|과의|대로)\b', r'\1\2', text)
        return text.strip()


class TemplateProfileAnalyzer:
    """HWPX 템플릿의 header.xml/section0.xml에서 본문 글자 크기와 표 포함 여부를 읽어낸다.

    app_server.py의 /api/templates 가 요구하는 인터페이스: files 딕셔너리
    ({"Contents/header.xml": bytes, "Contents/section0.xml": bytes})를 받아
    analyze() -> {"body_font_size": int(1/100pt 단위), "has_table": bool} 를 반환한다.
    """

    DEFAULT_BODY_FONT_SIZE = 1000  # 10pt, charPr id="0"을 못 찾을 때의 안전한 기본값

    def __init__(self, files: dict):
        self.header_xml = files.get("Contents/header.xml", b"").decode("utf-8", errors="replace")
        self.section_xml = files.get("Contents/section0.xml", b"").decode("utf-8", errors="replace")

    def analyze(self) -> dict:
        return {
            "body_font_size": self._detect_body_font_size(),
            "has_table": "<hp:tbl" in self.section_xml,
        }

    def _detect_body_font_size(self) -> int:
        # charPr id="0"이 관례적으로 본문 기본 서식이다.
        m = re.search(r'<hh:charPr\s+id="0"[^>]*\bheight="(\d+)"', self.header_xml)
        if m:
            return int(m.group(1))
        # id="0"이 없으면 문서에 등장하는 첫 charPr height를 사용
        m = re.search(r'<hh:charPr\b[^>]*\bheight="(\d+)"', self.header_xml)
        if m:
            return int(m.group(1))
        return self.DEFAULT_BODY_FONT_SIZE


class AdaptiveDocBuilder:
    def __init__(self, template_path: str, data_path: str, output_path: str):
        self.template_path = template_path
        self.data_path = data_path
        self.output_path = output_path

    def parse_data(self):
        if not os.path.exists(self.data_path):
            raise FileNotFoundError(f"Data file not found: {self.data_path}")

        with open(self.data_path, "r", encoding="utf-8") as f:
            lines = f.readlines()

        doc_title = ""
        sections = []
        current_sec = None

        for raw in lines:
            line = raw.strip()
            if not line:
                continue

            # 1. 제목 감지
            if line.startswith("제목") or "제목 :" in line or "제목:" in line:
                parts = line.split(":", 1)
                if len(parts) > 1:
                    doc_title = parts[1].strip()
                continue

            if not doc_title and not line.startswith("□") and not line.startswith("ㅇ") and not line.startswith("o") and not line.startswith("-") and not line.startswith("*"):
                doc_title = line
                continue

            # 2. 대제목 (□)
            if line.startswith("□"):
                cleaned = TypographyOptimizer.clean_text(line)
                body = re.sub(r'^[□\s]+', '', cleaned).strip()
                sec_title = "□ " + body
                current_sec = {"title": sec_title, "items": []}
                sections.append(current_sec)
                continue

            # 3. 소항목 1단계 (ㅇ)
            if line.startswith("ㅇ") or line.startswith("o"):
                cleaned = TypographyOptimizer.clean_text(line)
                body = re.sub(r'^[ㅇo\s]+', '', cleaned).strip()
                item = {"level": 1, "text": " ㅇ " + body}
                if current_sec is None:
                    current_sec = {"title": "□ 주요 내용", "items": []}
                    sections.append(current_sec)
                current_sec["items"].append(item)
                continue

            # 4. 소항목 2단계 (-)
            if line.startswith("-"):
                cleaned = TypographyOptimizer.clean_text(line)
                body = re.sub(r'^[\-\s]+', '', cleaned).strip()
                item = {"level": 2, "text": "   - " + body}
                if current_sec is None:
                    current_sec = {"title": "□ 주요 내용", "items": []}
                    sections.append(current_sec)
                current_sec["items"].append(item)
                continue

            # 5. 소항목 3단계 (*)
            if line.startswith("*"):
                cleaned = TypographyOptimizer.clean_text(line)
                body = re.sub(r'^[\*\s]+', '', cleaned).strip()
                item = {"level": 3, "text": "     * " + body}
                if current_sec is None:
                    current_sec = {"title": "□ 주요 내용", "items": []}
                    sections.append(current_sec)
                current_sec["items"].append(item)
                continue

        if not doc_title:
            doc_title = "공공 기획 보고서(안)"

        return doc_title, sections

    def build(self, start_offset: int = -750):
        doc_title, sections = self.parse_data()
        print(f"[*] 템플릿 적응 엔진 가동: {self.template_path}")
        print(f"[*] 파싱된 제목: {doc_title} | 섹션 수: {len(sections)}개")

        with zipfile.ZipFile(self.template_path, "r") as zf_in:
            files = {name: zf_in.read(name) for name in zf_in.namelist()}

        # 1. 템플릿 원본 스타일 프로파일 분석
        orig_sec0 = ET.fromstring(files["Contents/section0.xml"])
        hdr_root = ET.fromstring(files["Contents/header.xml"])

        # 기본값 설정
        p_profile = {
            "level0": {"paraPr": "17", "charPr": "11"},  # □
            "level1": {"paraPr": "0",  "charPr": "10"},  # ㅇ
            "level2": {"paraPr": "0",  "charPr": "10"},  # -
            "level3": {"paraPr": "0",  "charPr": "10"},  # *
            "spacer": {"paraPr": "17", "charPr": "12"}
        }

        # 템플릿 section0.xml에서 각 기호별 paraPr/charPr 자동 감지
        found = {}
        for p in orig_sec0.findall(f".//{{{HP_NS}}}p"):
            p_text = "".join([t.text for t in p.findall(f".//{{{HP_NS}}}t") if t.text])
            runs = p.findall(f".//{{{HP_NS}}}run")
            c_id = runs[0].attrib.get("charPrIDRef") if runs else None
            p_id = p.attrib.get("paraPrIDRef")

            if "□" in p_text and "level0" not in found:
                p_profile["level0"] = {"paraPr": p_id or "17", "charPr": c_id or "11"}
                p_profile["spacer"] = {"paraPr": p_id or "17", "charPr": c_id or "12"}
                found["level0"] = True
            elif ("ㅇ" in p_text or "o" in p_text) and "level1" not in found:
                p_profile["level1"] = {"paraPr": p_id or "0", "charPr": c_id or "10"}
                found["level1"] = True
            elif "-" in p_text and "level2" not in found:
                p_profile["level2"] = {"paraPr": p_id or "0", "charPr": c_id or "10"}
                found["level2"] = True
            elif "*" in p_text and "level3" not in found:
                p_profile["level3"] = {"paraPr": p_id or "0", "charPr": c_id or "10"}
                found["level3"] = True

        print(f"[*] 스타일 프로파일 감지: {p_profile}")

        # 2. 폰트 크기(height HWPUNIT) 추출
        font_sizes = {}
        for cp in hdr_root.findall(f".//{{{HH_NS}}}charPr"):
            cid = cp.attrib.get("id")
            ht = cp.attrib.get("height")
            if ht and ht.isdigit():
                font_sizes[cid] = int(ht)

        # 3. header.xml 패치: 대제목 기준점(I_BOX) 읽기
        h_para_id = p_profile["level0"]["paraPr"]
        I_BOX_CASE = -2996
        I_BOX_DEFAULT = -5992

        for pp in hdr_root.findall(f".//{{{HH_NS}}}paraPr"):
            if pp.attrib.get("id") == h_para_id:
                for case_el in pp.findall(f".//{{{HP_NS_SWITCH}}}case"):
                    for m in case_el.findall(f"{{{HH_NS}}}margin"):
                        for el in m.findall(f"{{{HC_NS}}}intent"):
                            v = el.attrib.get("value")
                            if v is not None and int(v) < -100:
                                I_BOX_CASE = int(v)
                for default_el in pp.findall(f".//{{{HP_NS_SWITCH}}}default"):
                    for m in default_el.findall(f"{{{HH_NS}}}margin"):
                        for el in m.findall(f"{{{HC_NS}}}intent"):
                            v = el.attrib.get("value")
                            if v is not None and int(v) < -100:
                                I_BOX_DEFAULT = int(v)
                break

        # 4. 각 계층별 너비 및 내어쓰기(Hanging Indent) 계산
        # level 0 (□): font_sz * 1.5  (예: 15pt -> 2250, 13pt -> 1950)
        # level 1 (ㅇ): font_sz * 2.0  (예: 15pt -> 3000, 13pt -> 2600)
        # level 2 (-): font_sz * 2.5  (예: 15pt -> 3750, 13pt -> 3250)
        # level 3 (*): font_sz * 3.5  (예: 15pt -> 5250, 13pt -> 4550)
        multipliers = {
            "level0": 1.5,
            "level1": 2.0,
            "level2": 2.5,
            "level3": 3.5
        }

        margin_configs = {}
        for lvl, mult in multipliers.items():
            cid = p_profile[lvl]["charPr"]
            fsz = font_sizes.get(cid, 1500)
            p_width = int(fsz * mult)
            margin_configs[lvl] = {
                "width": p_width,
                "intent": str(-p_width),
                "left_case": str(I_BOX_CASE + p_width),
                "left_default": str(I_BOX_DEFAULT + p_width),
                "paraPr": p_profile[lvl]["paraPr"]
            }
            print(f"[*] {lvl} 정렬: 접두너비={p_width}, left={I_BOX_DEFAULT + p_width}, intent={-p_width}")

        # 'ㅇ'(level1) 시작 위치 미세 조정 (프런트엔드 select-offset, 기본 -750)
        # left+intent == I_BOX(□ 대제목 시작선) 이 되도록 폭이 설계되어 있으므로,
        # level1의 left 값에 offset을 더하면 ㅇ의 시작 위치만 I_BOX 기준으로 그만큼 이동한다.
        margin_configs["level1"]["left_case"] = str(int(margin_configs["level1"]["left_case"]) + start_offset)
        margin_configs["level1"]["left_default"] = str(int(margin_configs["level1"]["left_default"]) + start_offset)

        # 5. header.xml 내 paraPr 및 charPr 일괄 패치
        for pp in hdr_root.findall(f".//{{{HH_NS}}}paraPr"):
            pid = pp.attrib.get("id")
            for lvl, cfg in margin_configs.items():
                if pid == cfg["paraPr"]:
                    # 양쪽 정렬(JUSTIFY) 및 단어 분절(BREAK_WORD) 설정
                    align = pp.find(f"{{{HH_NS}}}align")
                    if align is not None and pid != "18":  # 18은 제목 가운데 정렬
                        align.set("horizontal", "JUSTIFY")
                    bs = pp.find(f"{{{HH_NS}}}breakSetting")
                    if bs is not None:
                        bs.set("breakNonLatinWord", "BREAK_WORD")
                        bs.set("breakLatinWord", "BREAK_WORD")

                    # case 마진 패치
                    for case_el in pp.findall(f".//{{{HP_NS_SWITCH}}}case"):
                        for m in case_el.findall(f"{{{HH_NS}}}margin"):
                            for el in m.findall(f"{{{HC_NS}}}intent"):
                                el.set("value", cfg["intent"])
                            for el in m.findall(f"{{{HC_NS}}}left"):
                                el.set("value", cfg["left_case"])

                    # default 마진 패치
                    for default_el in pp.findall(f".//{{{HP_NS_SWITCH}}}default"):
                        for m in default_el.findall(f"{{{HH_NS}}}margin"):
                            for el in m.findall(f"{{{HC_NS}}}intent"):
                                el.set("value", cfg["intent"])
                            for el in m.findall(f"{{{HC_NS}}}left"):
                                el.set("value", cfg["left_default"])

                    # 직접 margin 패치
                    for m in pp.findall(f"{{{HH_NS}}}margin"):
                        for el in m.findall(f"{{{HC_NS}}}intent"):
                            el.set("value", cfg["intent"])
                        for el in m.findall(f"{{{HC_NS}}}left"):
                            el.set("value", cfg["left_default"])

        # 6. 자간 -5% 최적화 (Alt+Shift+N 효과)
        target_char_ids = {p_profile[lvl]["charPr"] for lvl in multipliers.keys()}
        target_char_ids.update({"0", "10", "11", "16", "17", "20", "22", "24", "25", "28", "31", "32", "39"})
        for cp in hdr_root.findall(f".//{{{HH_NS}}}charPr"):
            if cp.attrib.get("id") in target_char_ids:
                sp = cp.find(f"{{{HH_NS}}}spacing")
                if sp is not None:
                    for attr_name in ["hangul", "latin", "hanja", "japanese", "other", "symbol", "user"]:
                        sp.set(attr_name, "-5")
                else:
                    sp_el = ET.SubElement(cp, f"{{{HH_NS}}}spacing")
                    for attr_name in ["hangul", "latin", "hanja", "japanese", "other", "symbol", "user"]:
                        sp_el.set(attr_name, "-5")

        files["Contents/header.xml"] = ET.tostring(hdr_root, encoding="utf-8", xml_declaration=True)

        # 7. section0.xml 파싱 및 치환
        sec0_str = files["Contents/section0.xml"].decode("utf-8")

        # 20Point 볼드 머리글 표 치환
        if "HY헤드라인M" in sec0_str:
            sec0_str = re.sub(r'(<hp:t>)\s*HY헤드라인M\s*(</hp:t>)', rf'\g<1>{xml_escape(doc_title)}\g<2>', sec0_str)
            sec0_str = re.sub(r'(<hp:t>)\s*20Point\s*(</hp:t>)', r'\g<1>\g<2>', sec0_str)

        # 로마자 번호 분리 치환 (템플릿3, 4 등)
        roman_match = re.match(r'^([ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ\d\.]+\s*)(.*)$', doc_title)
        if roman_match and any(c in doc_title for c in "ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ"):
            roman_part = roman_match.group(1).strip()
            title_part = " " + roman_match.group(2).strip()
            sec0_str = re.sub(r'(<hp:t>)\s*Ⅰ\.\s*(</hp:t>)', rf'\g<1>{xml_escape(roman_part)}\g<2>', sec0_str, count=1)
            sec0_str = re.sub(r'(<hp:t>)\s*제목\s*(</hp:t>)', rf'\g<1>{xml_escape(title_part)}\g<2>', sec0_str, count=1)
        else:
            sec0_str = re.sub(r'(<hp:t>)\s*제목\s*(</hp:t>)', rf'\g<1>{xml_escape(doc_title)}\g<2>', sec0_str, count=1)

        ET.register_namespace("hp", HP_NS)
        ET.register_namespace("hs", HS_NS)
        root = ET.fromstring(sec0_str)

        # 상단 헤더 영역(□ 대제목 등장 전까지의 모든 문단, 표, 머리말)을 완벽 보존
        header_children = []
        body_start_idx = None
        for idx, child in enumerate(list(root)):
            c_text = "".join([t.text for t in child.findall(f".//{{{HP_NS}}}t") if t.text])
            if "□" in c_text:
                body_start_idx = idx
                break
            header_children.append(child)

        # 기존 자식 제거 후 헤더 영역 복원
        for child in list(root):
            root.remove(child)

        for hc in header_children:
            # linesegarray 정리
            for lsa in hc.findall(f".//{{{HP_NS}}}linesegarray"):
                for parent in hc.iter():
                    if lsa in list(parent):
                        parent.remove(lsa)
            root.append(hc)

        def create_p(para_pr_id, char_pr_id, text="", column_break="0"):
            p = ET.Element(f"{{{HP_NS}}}p")
            p.set("id", "0")
            p.set("paraPrIDRef", str(para_pr_id))
            p.set("styleIDRef", "0")
            p.set("pageBreak", "0")
            p.set("columnBreak", str(column_break))
            p.set("merged", "0")

            r = ET.SubElement(p, f"{{{HP_NS}}}run")
            r.set("charPrIDRef", str(char_pr_id))
            if text:
                t = ET.SubElement(r, f"{{{HP_NS}}}t")
                t.text = text
            return p

        # 단 나누기 자동 계산
        n_sections = len(sections)
        col_break_idx = -1
        if n_sections >= 3:
            col_break_idx = n_sections - 1
        elif n_sections == 2:
            col_break_idx = 1

        for s_idx, sec in enumerate(sections):
            h_cfg = p_profile["level0"]
            col_brk = "1" if s_idx == col_break_idx else "0"
            # 1. 대제목 (□)
            root.append(create_p(para_pr_id=h_cfg["paraPr"], char_pr_id=h_cfg["charPr"],
                                 text=sec["title"], column_break=col_brk))

            # 2. 세부 항목들 (계층별 주입)
            for item in sec["items"]:
                lvl_key = f"level{item['level']}"
                lvl_cfg = p_profile.get(lvl_key, p_profile["level1"])
                root.append(create_p(para_pr_id=lvl_cfg["paraPr"], char_pr_id=lvl_cfg["charPr"],
                                     text=item["text"]))

            # 3. 섹션 간 여백
            if s_idx < len(sections) - 1:
                sp_cfg = p_profile["spacer"]
                root.append(create_p(para_pr_id=sp_cfg["paraPr"], char_pr_id=sp_cfg["charPr"], text=""))

        files["Contents/section0.xml"] = ET.tostring(root, encoding="utf-8", xml_declaration=True)

        # 8. 안전한 HWPX 파일 저장 (output_docs 디렉토리 보장)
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

        print(f"[+] HWPX 빌드 완료: {final_output_path}")
        return final_output_path


def build_perfect_hwpx(template_path: str, data_path: str, output_path: str, start_offset: int = -750):
    builder = AdaptiveDocBuilder(template_path, data_path, output_path)
    return builder.build(start_offset=start_offset)


if __name__ == "__main__":
    tmpl = sys.argv[1] if len(sys.argv) > 1 else "templates/기본_보고서.hwpx"
    src  = sys.argv[2] if len(sys.argv) > 2 else "자료2.txt"
    out  = sys.argv[3] if len(sys.argv) > 3 else "output_docs/완성본.hwpx"
    build_perfect_hwpx(tmpl, src, out)
