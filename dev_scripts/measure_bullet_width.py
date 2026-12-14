#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""글머리표 기호가 실제로 차지하는 폭을 잰다.

    python dev_scripts/measure_bullet_width.py templates/기본_보고서.hwpx

왜 재야 하는가. 아래한글의 자간은 **글자의 실제 전진폭**에 곱해진다. 그래서
기호 폭을 어림으로 두면, 자간으로 만든 폭과 실제 폭이 어긋나 첫 줄의 본문
시작과 넘어간 줄이 정확히 그만큼 벌어진다. `-` 는 어림값 0.5em 이 맞았지만
`*` 는 0.425em, 윙딩 `n` 은 또 다른 값이었다 — 짐작할 수 있는 값이 아니다.

재는 방법. 양식으로 문서를 하나 만들고, 기호를 **세 번 잇달아** 적은 줄을
넣는다. 그 줄의 글자 서식을 양식이 글머리표에 쓰는 서식으로 바꿔치기한 뒤
아래한글로 그린다. 글자 사이의 x 간격이 곧 전진폭이다. 같은 글자를 이어
붙였으므로 옆 글자의 폭에 기대지 않는다.

바꿔치기는 `charPrIDRef` 하나만 바이트 단위로 고친다. XML을 다시 써 내면
이름공간 접두가 어긋나 아래한글이 파일을 못 여는 일이 있었다.
"""

import io
import os
import re
import sys
import shutil
import zipfile
import argparse
import subprocess
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HH = "http://www.hancom.co.kr/hwpml/2011/head"

반복 = 3          # 기호를 몇 번 잇달아 적을지


def 글머리표들(template):
    """양식이 계층에 쓰는 글머리표: [(레벨, 기호, 글자서식, 글자크기)]"""
    from core.unified_hwpx_builder import UnifiedHwpxBuilder

    with zipfile.ZipFile(template) as z:
        hdr = ET.fromstring(z.read("Contents/header.xml"))
        secs = sorted(n for n in z.namelist() if n.startswith("Contents/section"))
        body_name = "Contents/section1.xml" if len(secs) >= 3 else "Contents/section0.xml"
        body = ET.fromstring(z.read(body_name))

    높이, 자간 = {}, {}
    for cp in hdr.findall(f".//{{{HH}}}charPr"):
        cid = cp.attrib.get("id")
        if cp.attrib.get("height", "").isdigit():
            높이[cid] = int(cp.attrib["height"])
        sp = cp.find(f"{{{HH}}}spacing")
        자간[cid] = int(sp.attrib.get("hangul", 0)) if sp is not None else 0

    나온것 = []
    for lvl, cfg in UnifiedHwpxBuilder._detect_style_profile(body, hdr).items():
        if not cfg.get("autobullet"):
            continue
        face = None
        for pp in hdr.findall(f".//{{{HH}}}paraPr"):
            if pp.attrib.get("id") != cfg["paraPr"]:
                continue
            head = pp.find(f"{{{HH}}}heading")
            if head is None:
                break
            for b in hdr.findall(f".//{{{HH}}}bullet"):
                if b.attrib.get("id") != head.attrib.get("idRef"):
                    continue
                ph = b.find(f".//{{{HH}}}paraHead")
                cid = ph.attrib.get("charPrIDRef") if ph is not None else None
                if cid and cid != "4294967295":       # 4294967295 = 지정 안 함
                    face = cid
            break
        if face is None:
            face = cfg["charPr"]
        나온것.append((lvl, cfg.get("bullet"), face,
                       높이.get(face) or 높이.get(cfg["charPr"]) or 0,
                       자간.get(face, 0)))
    return 나온것


def 시험문서(template, 기호들, out):
    """기호를 잇달아 적은 줄만 있는 문서를 만든다."""
    from core.unified_hwpx_builder import UnifiedHwpxBuilder

    줄 = ["제목 : 기호 폭 재기", ""]
    for lvl, ch, face, em, sp in 기호들:
        # 소항목 줄로 넣는다. 계층 기호로 시작하지 않는 줄은 빌더가
        # 본문으로 받지 않아 문서에 아예 실리지 않는다(처음에 빈 결과가
        # 나온 이유). 표식(＃n)으로 나중에 그 줄을 찾는다.
        줄.append("   - ＃%s%s" % (lvl[-1], ch * 반복))
    원고 = os.path.splitext(out)[0] + "_원고.txt"
    with io.open(원고, "w", encoding="utf-8") as f:
        f.write("\n".join(줄) + "\n")
    UnifiedHwpxBuilder(template, data_path=원고, output_path=out).build()
    return out


def 서식바꾸기(path, 기호들):
    """잰 줄의 글자 서식을 글머리표 서식으로 바꿔치기한다(바이트 단위)."""
    tmp = path + ".tmp"
    with zipfile.ZipFile(path) as zin, \
            zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for it in zin.infolist():
            data = zin.read(it.filename)
            if it.filename.startswith("Contents/section"):
                for lvl, ch, face, em, sp in 기호들:
                    표식 = ("＃%s%s" % (lvl[-1], ch * 반복)).encode("utf-8")
                    패턴 = re.compile(
                        rb'(<hp:run charPrIDRef=")(\d+)("[^>]*>(?:(?!</hp:run>).)*?'
                        + re.escape(표식) + rb')', re.S)
                    data = 패턴.sub(
                        lambda m: m.group(1) + face.encode() + m.group(3), data)
            zout.writestr(it, data)
    shutil.move(tmp, path)


def 재기(pdf, 기호들):
    import fitz

    글자 = []
    for page in fitz.open(pdf):
        for b in page.get_text("rawdict")["blocks"]:
            for l in b.get("lines", []):
                ch = [c for s in l["spans"] for c in s["chars"]]
                글 = "".join(c["c"] for c in ch)
                글자.append((글, ch))

    결과 = []
    for lvl, ch_, face, em, sp in 기호들:
        표식 = "＃%s" % lvl[-1]
        for 글, ch in 글자:
            if 표식 not in 글:
                continue
            # 표식 바로 뒤의 글자들을 자리로 잰다. 글자를 견주지 않는 까닭은,
            # 윙딩 사설영역(U+F06E) 같은 기호가 PDF에서 다른 글자(n)로 뽑혀
            # 나와 원래 글자와 맞춰 보면 하나도 걸리지 않기 때문이다.
            i = 글.find(표식)
            자리 = ch[i + len(표식): i + len(표식) + 반복]
            if len(자리) < 2 or len({c["c"] for c in 자리}) != 1:
                continue
            간격 = [round(자리[i + 1]["bbox"][0] - 자리[i]["bbox"][0], 3)
                    for i in range(len(자리) - 1)]
            잰폭 = sum(간격) / len(간격)
            맨폭 = 잰폭 / (1 + sp / 100.0)        # 서식에 걸린 자간을 걷어낸다
            결과.append({"레벨": lvl, "기호": ch_, "글자서식": face,
                         "글자크기": em, "서식자간": sp,
                         "잰간격": 잰폭, "맨폭": 맨폭,
                         "em배수": round(맨폭 / (em / 100.0), 4) if em else None})
            break
    return 결과


def main():
    ap = argparse.ArgumentParser(description="글머리표 기호의 실제 폭을 잰다")
    ap.add_argument("template")
    ap.add_argument("--work", default=None, help="작업 폴더")
    a = ap.parse_args()

    작업 = a.work or os.path.join("output_docs", "_기호폭")
    os.makedirs(작업, exist_ok=True)
    기호들 = 글머리표들(a.template)
    if not 기호들:
        print("[!] 이 양식에는 글머리표로 그리는 계층이 없습니다")
        return 1
    print("잴 기호:")
    for lvl, ch, face, em, sp in 기호들:
        print("   %-7s %r  글자서식 %s · %gpt · 서식자간 %d%%"
              % (lvl, ch, face, em / 100.0, sp))

    이름 = os.path.splitext(os.path.basename(a.template))[0]
    doc = os.path.join(작업, "기호폭_%s.hwpx" % 이름)
    시험문서(a.template, 기호들, doc)
    서식바꾸기(doc, 기호들)

    pdf = os.path.splitext(doc)[0] + ".pdf"
    r = subprocess.run([sys.executable, "dev_scripts/hwp_render.py", doc, "--out", pdf],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if not os.path.exists(pdf):
        print("[!] 그리지 못했습니다:", (r.stdout or r.stderr or "")[-300:])
        return 1

    print("\n잰 결과 (같은 기호를 %d번 이어 붙여 x 간격을 잼)" % 반복)
    print("  %-7s %-4s %8s %8s %8s" % ("레벨", "기호", "잰간격", "맨폭", "em배수"))
    for r_ in 재기(pdf, 기호들):
        print("  %-7s %-4s %7.3fpt %7.3fpt %8.4f"
              % (r_["레벨"], r_["기호"], r_["잰간격"], r_["맨폭"], r_["em배수"]))
    print("\n(맨폭 = 잰간격 ÷ (1 + 서식자간). em배수를 표에 적으면 된다.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
