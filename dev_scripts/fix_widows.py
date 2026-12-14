#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""렌더링을 보고 짧은 마지막 줄을 없앤다.

지금까지는 줄이 어디서 끊길지 **계산으로 짐작**했다. 아래한글이 공백을
필요한 만큼만 압축하기 때문에 그 짐작은 번번이 빗나갔고, 화면을 보신 분이
알려 주어야만 어긋난 것을 알 수 있었다.

이 도구는 그 고리를 끊는다. 아래한글에게 직접 그리게 하고(PDF), 그 결과에서
짧은 마지막 줄을 찾아, 그 문단만 조인 뒤 **다시 그려서 확인**한다. 사람이
화면을 보며 Alt+Shift+N 을 누르는 절차와 같되, 눈 대신 렌더링 결과를 본다.

    python dev_scripts/fix_widows.py <원고.txt> <양식.hwpx> <결과.hwpx>
    python dev_scripts/fix_widows.py ... --max-round 6 --step 2

멈추는 조건
  * 짧은 마지막 줄이 없어지거나
  * 더 조여도 하한(-17%)을 넘게 되거나
  * 정해진 횟수를 다 돌면
"""

import os
import sys
import argparse

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from core.unified_hwpx_builder import UnifiedHwpxBuilder as B
from hwp_render import to_pdf

# 문단 첫 줄임을 알리는 표시. 이 글자로 시작하는 줄은 꼬리가 아니다.
BULLETS = set("□■▪◼ㅇoO○◯●-*※")


def read_lines(pdf_path):
    """렌더된 PDF에서 줄 단위로 (쪽, 글, 왼쪽x, 오른쪽x)를 뽑는다."""
    import fitz
    out = []
    with fitz.open(pdf_path) as doc:
        for pno, page in enumerate(doc):
            for blk in page.get_text("dict")["blocks"]:
                for ln in blk.get("lines", []):
                    txt = "".join(sp["text"] for sp in ln["spans"]).strip()
                    if txt:
                        out.append((pno, txt, ln["bbox"][0], ln["bbox"][2]))
    return out


def find_widows(lines, max_chars=4):
    """짧은 마지막 줄과 그 앞줄을 찾는다.

    문단 첫 줄은 글머리 기호로 시작하므로 꼬리가 아니다. 표제부처럼 원래
    짧은 줄과 구별하기 위해 **앞줄이 오른쪽 끝까지 찬 경우**만 꼬리로 본다.
    """
    right = max((x1 for _, _, _, x1 in lines), default=0)
    found = []
    for i, (pno, txt, x0, x1) in enumerate(lines):
        if i == 0:
            continue
        if len(txt.replace(" ", "")) > max_chars:
            continue
        if txt[0] in BULLETS:
            continue
        prev = lines[i - 1]
        if prev[3] < right - 12:        # 앞줄이 꽉 차지 않았으면 자연스러운 끝
            continue
        found.append({"page": pno + 1, "tail": txt, "prev": prev[1]})
    return found


def build(src, template, out, overrides):
    B(template, data_path=src, output_path=out, widow_overrides=overrides).build()
    return out


def run(src, template, out, max_round=6, step=2, quiet_build=True):
    import io as _io
    import contextlib

    overrides = {}
    history = []
    for rnd in range(1, max_round + 1):
        buf = _io.StringIO()
        with contextlib.redirect_stdout(buf) if quiet_build else contextlib.nullcontext():
            build(src, template, out, overrides)
        pdf = to_pdf(out, timeout_note=(rnd == 1))
        widows = find_widows(read_lines(pdf))
        history.append(len(widows))
        print("[%d회] 짧은 마지막 줄 %d개" % (rnd, len(widows)))
        if not widows:
            print("    → 없음. 마칩니다.")
            return out, []

        # 각 꼬리의 문단을 앞줄 글로 찾아 한 단계 더 조인다.
        stuck = []
        for w in widows:
            key = B.widow_key(w["prev"].lstrip("".join(BULLETS) + " "))
            cur = overrides.get(key, 0)
            nxt = cur - step if cur else -step
            if nxt < B.WIDOW_MIN_SPACING:
                stuck.append(w)
                continue
            overrides[key] = nxt
            print("    %-6s 자간 %d%% ← %s" % (w["tail"][:6], nxt, w["prev"][:40]))
        if len(stuck) == len(widows):
            print("    → 더 조일 수 없습니다(하한 %d%%). 문장을 줄이십시오."
                  % B.WIDOW_MIN_SPACING)
            return out, widows
    return out, widows


def main():
    ap = argparse.ArgumentParser(description="렌더링을 보고 짧은 마지막 줄 없애기")
    ap.add_argument("src"); ap.add_argument("template"); ap.add_argument("out")
    ap.add_argument("--max-round", type=int, default=6)
    ap.add_argument("--step", type=int, default=2)
    args = ap.parse_args()

    out, left = run(args.src, args.template, args.out, args.max_round, args.step)
    print()
    if left:
        print("남은 꼬리 %d개 — 해당 문장을 줄이는 편이 낫습니다:" % len(left))
        for w in left:
            print("   %d쪽  %-8s  %s" % (w["page"], w["tail"], w["prev"][:44]))
        return 1
    print("완료:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
