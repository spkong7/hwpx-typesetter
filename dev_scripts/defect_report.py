#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""두 문서의 조판 결함을 세어 견준다.

"빨라졌다"는 사람마다 다르다는 말로 반박된다. **결함 개수**는 파일만 있으면
누구나 같은 숫자를 얻는다. 그래서 업무개선 효과를 시간이 아니라 결함 수로
보이려 할 때 이 도구를 쓴다.

세는 것은 모두 **눈으로 확인할 수 있는 것**이며, 짐작이 들어가지 않는다.

  * 규격에 없는 글머리 — 'ㅁ'(한글 자모)과 '□'(도형)은 다른 글자다
  * 계층별 문단서식 분리 — 한 서식을 여러 계층이 나눠 쓰면 들여쓰기가 무너진다
  * 열에서 벗어난 줄 — 계층마다 첫 글자가 같은 열에 서야 한다
  * 짧은 마지막 줄 — 문단 끝에 몇 글자만 남은 줄
  * 빈 줄로 시작하는 쪽
  * 쪽 끝에 홀로 남은 제목

    python dev_scripts/defect_report.py 적용전.hwpx 적용후.hwpx
    python dev_scripts/defect_report.py 전.hwpx 후.hwpx --pdf 전.pdf 후.pdf

렌더된 PDF 를 함께 주면 화면에서만 드러나는 것(열·꼬리·쪽)까지 센다.
주지 않으면 파일만 봐서 알 수 있는 것만 센다.
"""

import os
import sys
import json
import zipfile
import argparse
import collections
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import measure_from_pdf as M                                   # noqa: E402

HP_NS = "http://www.hancom.co.kr/hwpml/2011/paragraph"

# 공공문서 규격의 글머리와, 눈으로는 비슷하지만 다른 글자들
SPEC_MARKS = {"□": "대제목", "ㅇ": "중항목", "-": "소항목", "*": "세부항목"}
LOOKALIKE = {"ㅁ": "□", "○": "ㅇ", "◦": "ㅇ", "ㆍ": "-", "·": "-"}


def _body_paragraphs(path):
    """본문 섹션의 문단들을 (글, 문단서식) 로 돌려준다."""
    with zipfile.ZipFile(path) as z:
        names = sorted(n for n in z.namelist()
                       if n.startswith("Contents/section") and n.endswith(".xml"))
        # 본문은 section1 이 있으면 그것, 없으면 section0 이다. "섹션이 3개
        # 이상이면 section1" 로 판별하면, 참고 쪽을 뺀 full 양식(섹션 2개)에서
        # **표지를 본문으로 읽는다.** 결함을 하나도 못 세게 된다.
        body = "Contents/section1.xml" if "Contents/section1.xml" in names else names[0]
        root = ET.fromstring(z.read(body))
    out = []
    for p in root.findall(f"{{{HP_NS}}}p"):
        text = "".join(t.text or "" for t in p.iter(f"{{{HP_NS}}}t")).strip()
        if text:
            out.append((text, p.attrib.get("paraPrIDRef")))
    return out


def file_defects(path):
    """파일만 봐서 알 수 있는 결함."""
    paras = _body_paragraphs(path)
    wrong = [t for t, _ in paras if t[:1] in LOOKALIKE]

    # 한 문단서식을 여러 계층이 나눠 쓰면 계층마다 들여쓰기를 줄 수 없다
    by_style = collections.defaultdict(set)
    for text, ref in paras:
        if text[:1] in SPEC_MARKS:
            by_style[ref].add(text[:1])
    merged = [ref for ref, marks in by_style.items() if len(marks) > 1]

    return {
        "규격에 없는 글머리": {"count": len(wrong),
                       "examples": [t[:30] for t in wrong[:3]]},
        "계층이 뒤섞인 문단서식": {"count": len(merged),
                          "examples": ["paraPr%s = %s" % (r, "".join(sorted(by_style[r])))
                                       for r in merged[:3]]},
        "_문단수": len(paras),
    }


def render_defects(pdf):
    """렌더해야만 드러나는 결함."""
    lines = M.read_lines(pdf)
    right = M.column_right(lines)
    cols = M.column_alignment(pdf)
    # 계층마다 열이 달라야 단계가 눈에 보인다. 여러 계층이 한 열에 겹치면
    # 들여쓰기가 없다는 뜻이다.
    heads = {c["level"]: c["column"] for c in cols if c["kind"] == "글머리"}
    overlap = len(heads) - len(set(heads.values()))
    tops = [t for t in M.page_tops(pdf) if t["blank_top"]]
    return {
        "계층이 같은 열에 겹침": {"count": max(overlap, 0),
                          "examples": ["%d단계 %.1f" % (k, v) for k, v in sorted(heads.items())]},
        "열에서 벗어난 줄": {"count": sum(c["off"] for c in cols),
                      "examples": [f"{e['page']}쪽 x={e['x0']} {e['text']}"
                                   for c in cols for e in c["examples"]][:3]},
        "짧은 마지막 줄": {"count": len(M.widows(lines, right)),
                     "examples": [f"{w['page']}쪽 '{w['tail']}'"
                                  for w in M.widows(lines, right)[:3]]},
        "빈 줄로 시작하는 쪽": {"count": len(tops),
                        "examples": [f"{t['page']}쪽" for t in tops[:3]]},
        "쪽 끝에 홀로 남은 제목": {"count": len(M.page_orphans(pdf)),
                          "examples": [f"{o['page']}쪽 {o['text'][:24]}"
                                       for o in M.page_orphans(pdf)[:3]]},
        "_줄수": len(lines),
    }


def collect(hwpx, pdf=None):
    out = dict(file_defects(hwpx))
    if pdf and os.path.exists(pdf):
        out.update(render_defects(pdf))
    return out


def report(before, after, labels=("적용 전", "적용 후")):
    keys = [k for k in before if not k.startswith("_")]
    width = max(len(k) for k in keys)
    print("%-*s %10s %10s" % (width, "결함", labels[0], labels[1]))
    print("-" * (width + 22))
    total = [0, 0]
    for k in keys:
        b, a = before[k]["count"], after.get(k, {}).get("count", 0)
        total[0] += b
        total[1] += a
        mark = "  ←" if b and not a else ""
        print("%-*s %10d %10d%s" % (width, k, b, a, mark))
    print("-" * (width + 22))
    print("%-*s %10d %10d" % (width, "합계", total[0], total[1]))
    for tag, d in ((labels[0], before), (labels[1], after)):
        size = " · ".join("%s %s" % (k.lstrip("_"), v)
                          for k, v in d.items() if k.startswith("_"))
        if size:
            print("   %s: %s" % (tag, size))
    return total


def main():
    ap = argparse.ArgumentParser(description="두 문서의 조판 결함을 세어 견줌")
    ap.add_argument("before")
    ap.add_argument("after")
    ap.add_argument("--pdf", nargs=2, default=None,
                    help="렌더된 PDF 두 개(적용 전, 적용 후)")
    ap.add_argument("--json", default=None)
    args = ap.parse_args()

    pdfs = args.pdf or (None, None)
    before = collect(args.before, pdfs[0])
    after = collect(args.after, pdfs[1])
    if not args.pdf:
        print("[*] PDF 를 주지 않아 파일만 봐서 알 수 있는 것만 셉니다.\n")
    total = report(before, after)

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"before": before, "after": after,
                       "total": {"before": total[0], "after": total[1]}},
                      f, ensure_ascii=False, indent=1)
        print("\n저장:", args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
