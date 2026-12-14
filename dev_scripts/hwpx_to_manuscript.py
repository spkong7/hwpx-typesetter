#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""이미 조판된 HWPX에서 원고(.txt)를 되뽑는다.

    python dev_scripts/hwpx_to_manuscript.py <문서.hwpx> -o <원고.txt> --그림 <폴더>

한 양식으로 만든 문서를 다른 양식으로 다시 만들려면 원고가 있어야 한다.
`core.document_extractor` 는 글자만 뽑아 주므로 계층·표·그림이 무너진다.
여기서는 문단 차례를 그대로 따라가며 다음을 지킨다.

* 계층 — 불릿이 본문과 다른 run 으로 갈라져 있으므로 첫 run 이 곧 기호다
* 표   — 표 바로 앞의 `< … >` 줄을 표 제목으로 삼는다
* 그림 — BinData 에서 꺼내 파일로 두고 그 자리에 경로를 적는다
* 절   — 섹션마다 첫 줄이 절 이름이고, 표제부에 두 번 되풀이된다

표 안의 문단까지 훑으면 칸 글자가 본문으로 새어 나오므로 **섹션의 바로 아래
문단만** 본다.
"""

import io
import os
import re
import sys
import argparse
import zipfile
import xml.etree.ElementTree as ET

HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HH = "http://www.hancom.co.kr/hwpml/2011/head"
# 그림의 속 알맹이(img·sz·pos)는 문단이 아니라 core 이름공간에 있다.
HC = "http://www.hancom.co.kr/hwpml/2011/core"

기호단계 = {"□": "□", "■": "□", "▪": "□",
            "ㅇ": " ㅇ", "○": " ㅇ", "●": " ㅇ", "o": " ㅇ", "O": " ㅇ",
            "-": "   -", "–": "   -", "‑": "   -",
            "*": "     *", "※": "     *"}
그림확장자 = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif",
              "image/bmp": ".bmp", "image/x-emf": ".emf"}


def _글(el):
    return "".join(t.text for t in el.findall(f".//{{{HP}}}t") if t.text)


def _표읽기(tbl):
    """표를 [[칸, 칸], …] 로. 칸 안의 문단은 여기서만 훑는다."""
    행들 = []
    for tr in tbl.findall(f"{{{HP}}}tr"):
        칸 = []
        for tc in tr.findall(f"{{{HP}}}tc"):
            글 = " ".join(_글(p).strip() for p in tc.findall(f".//{{{HP}}}p"))
            칸.append(re.sub(r"\s+", " ", 글).strip())
        if 칸:
            행들.append(칸)
    return 행들


def _그림저장(z, 문서, 폴더, 차례):
    """문단에 든 그림을 파일로 꺼내고 경로를 돌려준다."""
    ids = []
    for pic in 문서.findall(f".//{{{HP}}}pic"):
        img = None
        for ns in (HC, HP):
            img = pic.find(f".//{{{ns}}}img")
            if img is not None:
                break
        if img is not None and img.attrib.get("binaryItemIDRef"):
            ids.append(img.attrib["binaryItemIDRef"])
    나온것 = []
    for bid in ids:
        이름 = None
        for n in z.namelist():
            if n.startswith("BinData/") and os.path.splitext(os.path.basename(n))[0].lower() \
                    == bid.lower():
                이름 = n
                break
        if 이름 is None:                      # 이름이 안 맞으면 차례대로 집는다
            bins = sorted(n for n in z.namelist() if n.startswith("BinData/"))
            if 차례[0] < len(bins):
                이름 = bins[차례[0]]
        if 이름 is None:
            continue
        os.makedirs(폴더, exist_ok=True)
        대상 = os.path.join(폴더, "%02d%s" % (차례[0] + 1, os.path.splitext(이름)[1]))
        with open(대상, "wb") as f:
            f.write(z.read(이름))
        나온것.append(대상.replace("\\", "/"))
        차례[0] += 1
    return 나온것


def 되뽑기(path, 그림폴더):
    z = zipfile.ZipFile(path)
    secs = sorted((n for n in z.namelist() if n.startswith("Contents/section")),
                  key=lambda s: int("".join(c for c in s if c.isdigit()) or 0))

    제목 = None
    줄 = []
    차례 = [0]
    for si, s in enumerate(secs):
        root = ET.fromstring(z.read(s))
        # 표 안의 문단까지 훑으면 칸 글자가 본문으로 새어 나온다.
        # ElementTree 에는 부모 찾기가 없으므로 섹션 바로 아래만 고른다.
        문단 = [e for e in list(root) if e.tag == f"{{{HP}}}p"]

        # 이 섹션의 이름 — 처음 나오는 글이 곧 절 이름이고 표제부에 되풀이된다.
        절이름 = ""
        for p in 문단:
            t = _글(p).strip()
            if t:
                절이름 = t.split("2026")[0].strip()
                break
        # 표제부는 제목을 여러 번 담는다. 앞부분이 겹쳐 붙은 것을 잘라 낸다.
        절이름 = re.sub(r"^(.{6,}?)\1+$", r"\1", 절이름)

        if si == 0 and len(secs) > 1:                 # 표지 (여러 섹션일 때만)
            제목 = 절이름
            continue
        if si == 0:
            # 단일 섹션 양식은 표지가 따로 없다. 첫 섹션이 곧 본문이므로
            # 건너뛰면 원고가 통째로 비어 버린다(실제로 그랬다).
            제목 = 절이름
            참고쪽 = False
            표제목 = None
            for p in 문단:
                tbl = p.find(f".//{{{HP}}}tbl")
                pic = p.find(f".//{{{HP}}}pic")
                글 = _글(p).strip()
                if pic is not None:
                    for g in _그림저장(z, p, 그림폴더, 차례):
                        줄.append("그림 : %s | 80%%" % g)
                    continue
                if tbl is not None:
                    행 = _표읽기(tbl)
                    평평 = re.sub(r"\s+", "", " ".join(c for r in 행 for c in r))
                    이름 = re.sub(r"\s+", "", 제목)
                    # 표제부 띠와 장 번호 상자는 표로 되어 있지만 표가 아니다.
                    띠 = (len(행) <= 3 and all(len(r) <= 2 for r in 행)
                          and (평평.startswith(이름[:10]) if 이름 else False))
                    번호상자 = (len(행) <= 2 and len(평평) < 40
                                and bool(re.match(r"^\d", 평평)))
                    if not 평평 or 띠 or 번호상자:
                        if 번호상자:
                            # "1 개요 및 선정 기준" → 절 이름.
                            # 띄어쓰기를 지운 평평 대신 원문에서 뽑는다.
                            원문 = " ".join(c for r in 행 for c in r if c).strip()
                            이름2 = re.sub(r"^\d+\s*", "", 원문).strip()
                            반 = len(이름2) // 2
                            if 이름2[:반].strip() == 이름2[반:].strip():   # 번호와 제목이 겹쳐 들어간다
                                이름2 = 이름2[:반].strip()
                            줄.append("")
                            줄.append("절 : " + 이름2)
                            줄.append("")
                        continue
                    if 표제목:
                        줄.append("표 : " + 표제목); 표제목 = None
                    else:
                        줄.append("표 : < 표 >")
                    for r in 행:
                        if any(c for c in r):
                            줄.append("| " + " | ".join(r) + " |")
                    continue
                if not 글:
                    continue
                if 제목 and 글.startswith(제목[:12]):
                    continue
                if re.fullmatch(r"[-\s]*\d+[-\s]*", 글) or re.fullmatch(r"\(.{0,30}\)", 글):
                    continue
                m = re.match(r"^\s*([□■▪ㅇ○●oO\-–‑*※])\s*(.+)$", 글)
                if m and m.group(1) in 기호단계:
                    줄.append("%s %s" % (기호단계[m.group(1)], m.group(2).strip()))
                    continue
                if 글.startswith("<") and 글.endswith(">"):
                    표제목 = 글
            continue

        참고쪽 = 절이름.startswith("참고") or 절이름.startswith("붙임")
        if 참고쪽:
            # "참고1 참고 용어 정리" → "참고 용어 정리". 대제목이 없으면
            # 앞 절의 끝에 붙어 버리므로 여기서 세운다.
            이름 = re.sub(r"^(참고|붙임|별첨)\s*\d*\s*", "", 절이름).strip()
            줄.append("")
            줄.append("□ 참고 " + 이름 if not 이름.startswith("참고") else "□ " + 이름)
        if not 참고쪽:
            줄.append("")
            줄.append("절 : " + 절이름)
            줄.append("")

        표제목 = None
        for p in 문단:
            tbl = p.find(f".//{{{HP}}}tbl")
            pic = p.find(f".//{{{HP}}}pic")
            글 = _글(p).strip()

            if pic is not None:
                for g in _그림저장(z, p, 그림폴더, 차례):
                    줄.append("그림 : %s | 80%%" % g)
                continue

            if tbl is not None:
                # 표제부의 제목 띠도 표다. 칸이 하나뿐이고 절 이름을 담고 있으면 건너뛴다.
                행 = _표읽기(tbl)
                평평 = " ".join(c for r in 행 for c in r)
                이름 = re.sub(r"\s+", "", 절이름)
                평평 = re.sub(r"\s+", "", 평평)
                # 제목 띠도 표다. 절 이름 말고 든 것이 없으면 건너뛴다.
                # 절 안에서 다시 나오는 제목 띠("8-1. …")도 표가 아니다.
                띠 = (len(행) <= 3 and all(len(r) <= 1 for r in 행)
                      and bool(re.match(r"^\d+(-\d+)?\.", 평평)))
                if not 평평 or (이름 and 평평.replace(이름, "") == "") or 띠:
                    continue
                if 표제목:
                    줄.append("표 : " + 표제목)
                    표제목 = None
                else:
                    줄.append("표 : < 표 >")
                for r in 행:
                    if any(c for c in r):
                        줄.append("| " + " | ".join(r) + " |")
                continue

            if not 글:
                continue
            if 글.startswith(절이름[:12]) and len(글) <= len(절이름) + 8:
                continue                               # 표제부에 되풀이된 절 이름
            if re.fullmatch(r"[-\s]*\d+[-\s]*", 글):
                continue                               # 쪽 번호

            m = re.match(r"^\s*([□■▪ㅇ○●oO\-–‑*※])\s*(.+)$", 글)
            if m and m.group(1) in 기호단계:
                본문 = m.group(2).strip()
                if 참고쪽 and m.group(1) in "□■▪":
                    줄.append(" ㅇ " + 본문)          # 참고 쪽 대제목은 이미 세웠다
                else:
                    줄.append("%s %s" % (기호단계[m.group(1)], 본문))
                continue

            if 글.startswith("<") and 글.endswith(">"):
                표제목 = 글
                continue

            if 참고쪽:
                줄.append(" ㅇ " + 글)

    # 참고 쪽이 아예 없으면 만들지 않는다(규칙).
    머리 = ["제목 : " + (제목 or os.path.splitext(os.path.basename(path))[0]), ""]
    본 = [l for l in 줄]
    while 본 and not 본[0].strip():
        본.pop(0)
    return "\n".join(머리 + 본) + "\n"


def main():
    ap = argparse.ArgumentParser(description="조판된 HWPX에서 원고를 되뽑는다")
    ap.add_argument("src")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--그림", dest="pics", default=None,
                    help="그림을 꺼내 둘 폴더 (없으면 원고 옆 _그림)")
    a = ap.parse_args()

    폴더 = a.pics or os.path.join(os.path.dirname(a.out) or ".", "_그림",
                                  os.path.splitext(os.path.basename(a.src))[0])
    글 = 되뽑기(a.src, 폴더)
    with io.open(a.out, "w", encoding="utf-8") as f:
        f.write(글)
    줄수 = 글.count("\n")
    print("[+] 원고 %s (%d줄, %d자)" % (a.out, 줄수, len(글)))
    print("    그림 %s" % 폴더)
    return 0


if __name__ == "__main__":
    sys.exit(main())
