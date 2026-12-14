#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
EasyPlanning Studio - Universal Document Text Extractor
다양한 원천 문서 포맷(HWP, HWPX, PDF, PPT/PPTX, DOC/DOCX, TXT/MD/CSV/JSON)으로부터
텍스트를 자동 추출하고 공공문서 규격 구조로 정제하는 모듈.
"""

import os
import sys
import re
import json
import zlib
import struct
import zipfile
import xml.etree.ElementTree as ET
from typing import Optional, Tuple, List

# 지원 확장자 목록
SUPPORTED_EXTENSIONS = {
    # 텍스트 계열
    ".txt", ".md", ".csv", ".tsv", ".json", ".log", ".yaml", ".yml",
    # 한글 문서 계열
    ".hwp", ".hwpx",
    # PDF 계열
    ".pdf",
    # 워드 문서 계열
    ".docx", ".doc",
    # 파워포인트 계열
    ".pptx", ".ppt"
}


def is_supported_file(filename: str) -> bool:
    """지원하는 파일 형식인지 확인"""
    ext = os.path.splitext(filename)[1].lower()
    return ext in SUPPORTED_EXTENSIONS


def get_file_type_category(filename: str) -> str:
    """파일 형식 카테고리 반환 (hwp, pdf, ppt, doc, txt 등)"""
    ext = os.path.splitext(filename)[1].lower()
    if ext in [".hwp", ".hwpx"]:
        return "hwp"
    elif ext == ".pdf":
        return "pdf"
    elif ext in [".ppt", ".pptx"]:
        return "ppt"
    elif ext in [".doc", ".docx"]:
        return "doc"
    elif ext in [".txt", ".md", ".csv", ".tsv", ".json", ".log", ".yaml", ".yml"]:
        return "txt"
    return "unknown"


def extract_text_from_file(file_path: str) -> str:
    """
    파일 확장자에 맞춰 최적의 추출 엔진으로 텍스트를 추출
    """
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"파일을 찾을 수 없습니다: {file_path}")

    ext = os.path.splitext(file_path)[1].lower()

    if ext in [".txt", ".md", ".csv", ".tsv", ".log", ".yaml", ".yml"]:
        return _extract_plain_text(file_path)
    elif ext == ".json":
        return _extract_json_text(file_path)
    elif ext == ".pdf":
        return _extract_pdf_text(file_path)
    elif ext == ".docx":
        return _extract_docx_text(file_path)
    elif ext == ".doc":
        return _extract_doc_text(file_path)
    elif ext == ".pptx":
        return _extract_pptx_text(file_path)
    elif ext == ".ppt":
        return _extract_ppt_text(file_path)
    elif ext == ".hwpx":
        return _extract_hwpx_text(file_path)
    elif ext == ".hwp":
        return _extract_hwp_text(file_path)
    else:
        # 미지정 확장자 시 텍스트 파싱 시도
        return _extract_plain_text(file_path)


# ==========================================
# 1. Plain Text / JSON / CSV Extractor
# ==========================================
def _extract_plain_text(file_path: str) -> str:
    """다중 인코딩(UTF-8, UTF-8-sig, CP949, EUC-KR, UTF-16) 자동 감지 텍스트 추출"""
    encodings = ["utf-8", "utf-8-sig", "cp949", "euc-kr", "utf-16", "latin1"]
    
    with open(file_path, "rb") as f:
        raw_bytes = f.read()

    for enc in encodings:
        try:
            text = raw_bytes.decode(enc)
            return text.replace("\r\n", "\n").replace("\r", "\n")
        except UnicodeDecodeError:
            continue

    return raw_bytes.decode("utf-8", errors="ignore")


def _extract_json_text(file_path: str) -> str:
    """JSON 파일 구조 파싱 및 텍스트 변환"""
    content = _extract_plain_text(file_path)
    try:
        data = json.loads(content)
        lines = []
        if isinstance(data, dict):
            for k, v in data.items():
                if isinstance(v, (dict, list)):
                    lines.append(f"□ {k}")
                    lines.append(f"ㅇ {json.dumps(v, ensure_ascii=False)}")
                else:
                    lines.append(f"ㅇ {k}: {v}")
        elif isinstance(data, list):
            for item in data:
                if isinstance(item, dict):
                    title = item.get("title") or item.get("name") or "항목"
                    lines.append(f"□ {title}")
                    for ik, iv in item.items():
                        lines.append(f"ㅇ {ik}: {iv}")
                else:
                    lines.append(f"ㅇ {item}")
        return "\n".join(lines)
    except Exception:
        return content


# ==========================================
# 2. PDF Extractor
# ==========================================
def _extract_pdf_text(file_path: str) -> str:
    """PyMuPDF (fitz) 기반 고성능 PDF 텍스트 추출"""
    try:
        import fitz
        doc = fitz.open(file_path)
        pages_text = []
        for page_idx in range(len(doc)):
            page = doc[page_idx]
            text = page.get_text("text")
            if text.strip():
                pages_text.append(text.strip())
        doc.close()
        return "\n\n".join(pages_text)
    except ImportError:
        # Fallback: pdfminer or pdfplumber if fitz not present
        try:
            import pdfplumber
            with pdfplumber.open(file_path) as pdf:
                return "\n\n".join(page.extract_text() or "" for page in pdf.pages)
        except Exception as e:
            raise RuntimeError(f"PDF 파일 텍스트 추출 실패 (fitz/pdfplumber 필요): {e}")


# ==========================================
# 3. DOCX & DOC Extractor
# ==========================================
def _extract_docx_text(file_path: str) -> str:
    """python-docx 기반 Word(.docx) 텍스트 추출"""
    try:
        import docx
        doc = docx.Document(file_path)
        lines = []

        # 단락 텍스트
        for p in doc.paragraphs:
            txt = p.text.strip()
            if txt:
                lines.append(txt)

        # 표 텍스트
        for tbl in doc.tables:
            for row in tbl.rows:
                row_cells = [cell.text.strip().replace("\n", " ") for cell in row.cells if cell.text.strip()]
                if row_cells:
                    lines.append(" | ".join(row_cells))

        return "\n".join(lines)
    except ImportError:
        raise RuntimeError("python-docx 라이브러리가 필요합니다.")


def _extract_doc_text(file_path: str) -> str:
    """Word 97-2003 (.doc) 텍스트 추출 (win32com 우선, OLE 텍스트 폴백)"""
    # 1. Windows COM 연동 시도
    if sys.platform == "win32":
        try:
            import win32com.client
            word = win32com.client.Dispatch("Word.Application")
            word.Visible = False
            doc = word.Documents.Open(os.path.abspath(file_path))
            text = doc.Content.Text
            doc.Close(False)
            word.Quit()
            return text.replace("\r", "\n")
        except Exception:
            pass

    # 2. 바이너리 OLE 스트림 문자열 추출 폴백
    with open(file_path, "rb") as f:
        raw = f.read()

    # UTF-16 및 ASCII 한국어/영문 문자열 패턴 추출
    text_chunks = []
    # UTF-16LE 텍스트 검색
    for match in re.finditer(rb'(?:[\x20-\x7E\x0A\x0D]\x00|[\x00-\xFF][\xac-\xd7]){3,}', raw):
        try:
            chunk = match.group(0).decode("utf-16le", errors="ignore").strip()
            if len(chunk) > 2 and any(ord(c) >= 0xAC00 for c in chunk):
                text_chunks.append(chunk)
        except Exception:
            pass

    if text_chunks:
        return "\n".join(text_chunks)

    return _extract_plain_text(file_path)


# ==========================================
# 4. PPTX & PPT Extractor
# ==========================================
def _extract_pptx_text(file_path: str) -> str:
    """python-pptx 기반 PowerPoint(.pptx) 텍스트 추출"""
    try:
        import pptx
        prs = pptx.Presentation(file_path)
        slides_text = []

        for slide_idx, slide in enumerate(prs.slides, 1):
            slide_lines = []
            
            # 슬라이드 내 각 도형 및 텍스트 상자
            for shape in slide.shapes:
                if shape.has_text_frame:
                    for p in shape.text_frame.paragraphs:
                        txt = p.text.strip()
                        if txt:
                            slide_lines.append(txt)
                elif shape.has_table:
                    for row in shape.table.rows:
                        row_cells = [cell.text.strip().replace("\n", " ") for cell in row.cells if cell.text.strip()]
                        if row_cells:
                            slide_lines.append(" | ".join(row_cells))

            if slide_lines:
                slides_text.append(f"□ [슬라이드 {slide_idx}] " + slide_lines[0])
                for line in slide_lines[1:]:
                    slides_text.append(f"ㅇ {line}")

        return "\n".join(slides_text)
    except ImportError:
        raise RuntimeError("python-pptx 라이브러리가 필요합니다.")


def _extract_ppt_text(file_path: str) -> str:
    """PowerPoint 97-2003 (.ppt) 텍스트 추출 (win32com 우선, OLE 텍스트 폴백)"""
    if sys.platform == "win32":
        try:
            import win32com.client
            ppt = win32com.client.Dispatch("PowerPoint.Application")
            prs = ppt.Presentations.Open(os.path.abspath(file_path), WithWindow=False)
            slides_text = []
            for slide_idx, slide in enumerate(prs.Slides, 1):
                slide_lines = []
                for shape in slide.Shapes:
                    if shape.HasTextFrame:
                        txt = shape.TextFrame.TextRange.Text.strip()
                        if txt:
                            slide_lines.append(txt)
                if slide_lines:
                    slides_text.append(f"□ [슬라이드 {slide_idx}] " + slide_lines[0])
                    for l in slide_lines[1:]:
                        slides_text.append(f"ㅇ {l}")
            prs.Close()
            ppt.Quit()
            return "\n".join(slides_text)
        except Exception:
            pass

    # 바이너리 추출 폴백
    with open(file_path, "rb") as f:
        raw = f.read()
    text_chunks = []
    for match in re.finditer(rb'(?:[\x20-\x7E\x0A\x0D]\x00|[\x00-\xFF][\xac-\xd7]){3,}', raw):
        try:
            chunk = match.group(0).decode("utf-16le", errors="ignore").strip()
            if len(chunk) > 2 and any(ord(c) >= 0xAC00 for c in chunk):
                text_chunks.append(chunk)
        except Exception:
            pass
    return "\n".join(text_chunks) if text_chunks else _extract_plain_text(file_path)


# ==========================================
# 5. HWPX Extractor
# ==========================================
def _extract_hwpx_text(file_path: str) -> str:
    """HWPX (ZIP + XML) 파일 내부 텍스트 추출"""
    HP_NS = "http://www.hancom.co.kr/hwpml/2011/paragraph"
    extracted_lines = []

    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            sec_names = [n for n in zf.namelist() if n.startswith("Contents/section") and n.endswith(".xml")]
            sec_names.sort()

            for sec_name in sec_names:
                sec_xml = zf.read(sec_name).decode("utf-8", errors="ignore")
                root = ET.fromstring(sec_xml)

                for p in root.findall(f".//{{{HP_NS}}}p"):
                    t_nodes = p.findall(f".//{{{HP_NS}}}t")
                    p_text = "".join([t.text for t in t_nodes if t.text]).strip()
                    if p_text:
                        extracted_lines.append(p_text)

        return "\n".join(extracted_lines)
    except Exception as e:
        raise RuntimeError(f"HWPX 텍스트 파싱 오류: {e}")


# ==========================================
# 6. HWP (바이너리 OLE2) Extractor
# ==========================================
def _extract_hwp_text(file_path: str) -> str:
    """HWP 5.0 OLE2 복합 바이너리 파일 텍스트 추출 (olefile + zlib/HWPTAG_PARA_TEXT 직접 파싱)"""
    # 1. olefile 기반 고속 스트림 파싱
    try:
        import olefile
        if olefile.isOleFile(file_path):
            ole = olefile.OleFileIO(file_path)

            # BodyText/Section* 스트림 파싱 (전체 본문 - 우선 시도)
            sections = [s for s in ole.listdir() if len(s) == 2 and s[0] == "BodyText" and s[1].startswith("Section")]
            sections.sort()
            extracted = []
            for sec_path in sections:
                raw_sec = ole.openstream(sec_path).read()
                try:
                    decompressed = zlib.decompress(raw_sec, -15)
                except Exception:
                    try:
                        decompressed = zlib.decompress(raw_sec)
                    except Exception:
                        decompressed = raw_sec
                
                offset = 0
                while offset < len(decompressed) - 4:
                    header = struct.unpack_from("<I", decompressed, offset)[0]
                    tag_id = header & 0x3FF
                    size = (header >> 20) & 0xFFF
                    offset += 4
                    if size == 0xFFF and offset < len(decompressed) - 4:
                        size = struct.unpack_from("<I", decompressed, offset)[0]
                        offset += 4
                    if offset + size > len(decompressed):
                        break
                    record_data = decompressed[offset : offset + size]
                    offset += size
                    
                    # HWPTAG_PARA_TEXT = 0x33 (51 / 67)
                    if tag_id in (51, 67):
                        txt = record_data.decode("utf-16le", errors="ignore")
                        clean = "".join(c for c in txt if ord(c) in (10, 13) or ord(c) >= 32)
                        # 인라인 컨트롤(각주 등, char code 11)의 컨트롤 ID 접두가
                        # 일반 텍스트로 잘못 디코딩되며 항상 "†普"로 나타남 — 실제
                        # 각주 파싱을 구현하지 않는 한 피할 수 없는 잔재라 제거한다.
                        clean = clean.replace("†普", "")
                        if clean.strip():
                            extracted.append(clean.strip())
            
            if extracted:
                return "\n".join(extracted)

            # BodyText 파싱 실패/공백 시에만 PrvText(요약 미리보기)로 대체
            if ole.exists("PrvText"):
                data = ole.openstream("PrvText").read()
                txt = data.decode("utf-16le", errors="ignore").strip()
                if txt:
                    return txt
    except Exception as e:
        print(f"[Warn] olefile extraction failed: {e}")

    return _extract_plain_text(file_path)


# ==========================================
# 7. Document Auto-Structuring Formatter
# ==========================================
def format_to_public_doc_structure(raw_text: str, filename: str) -> str:
    """
    추출된 원천 텍스트가 이미 공공문서 기호(제목, □, ㅇ)를 가지고 있는지 검사하고,
    비정형 텍스트인 경우 제목과 □ 대제목, ㅇ 소항목으로 자동 정제/구조화
    """
    clean_text = raw_text.strip()
    if not clean_text:
        base_name = os.path.splitext(filename)[0]
        return f"제목 : {base_name}\n\n□ 주요 내용\nㅇ 내용이 비어있거나 텍스트를 추출할 수 없습니다."

    lines = [l.strip() for l in clean_text.split("\n") if l.strip()]

    # 이미 표준 공공문서 기호(□, ㅇ 등)로 구조화되어 있는지 확인
    has_title = any(l.startswith("제목") or l.startswith("제목 :") for l in lines[:5])
    has_square_headings = any(re.match(r'^(?:[□■◆◇▶ㅁㅂ])', l) for l in lines)
    has_bullets = any(re.match(r'^(?:[ㅇ○●◎•·\-\*])', l) for l in lines)

    # 이미 □ 대제목과 ㅇ 소항목이 명확히 존재하는 경우
    if has_square_headings and has_bullets:
        if not has_title:
            base_name = os.path.splitext(filename)[0].replace("_", " ").replace("-", " ")
            return f"제목 : {base_name}\n\n" + clean_text
        return clean_text

    # 비정형 문서 -> 표준 공공문서(제목, □, ㅇ) 구조화 변환
    base_name = os.path.splitext(filename)[0].replace("_", " ").replace("-", " ")
    doc_title = f"{base_name} 추진 계획(안)" if "계획" not in base_name else f"{base_name}(안)"

    structured_lines = [f"제목 : {doc_title}", ""]

    current_section = "□ 1. 개요 및 추진 배경"
    section_bullets = []

    for idx, line in enumerate(lines):
        # 짧은 줄이거나 번호/헤딩성 텍스트인 경우 대제목으로 변환
        if len(line) < 40 and (line.endswith(":") or re.match(r'^[0-9]+[.\)]\s*', line) or line.startswith("[") or line.startswith("#") or re.match(r'^(?:[□■◆◇▶ㅁㅂ])', line)):
            # 기존 섹션 방출
            if section_bullets:
                structured_lines.append(current_section)
                structured_lines.extend(section_bullets)
                structured_lines.append("")
                section_bullets = []

            clean_head = re.sub(r'^[#\[\]0-9\.\)\s□■◆◇▶ㅁㅂ]+', '', line).rstrip(":")
            current_section = f"□ {clean_head or '주요 사항'}"
        else:
            # 본문 항목
            clean_item = re.sub(r'^[ㅇ○●•·\-\*\s]+', '', line)
            if clean_item.strip():
                section_bullets.append(f"ㅇ {clean_item}")

    if section_bullets:
        structured_lines.append(current_section)
        structured_lines.extend(section_bullets)
    elif len(structured_lines) == 2:
        structured_lines.append("□ 주요 내용")
        for line in lines:
            structured_lines.append(f"ㅇ {line}")

    return "\n".join(structured_lines)
