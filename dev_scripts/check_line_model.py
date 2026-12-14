#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""줄 나눔 모델을 실측과 대조한다.

아래한글이 어디서 줄을 끊는지는 렌더링을 해 봐야 안다. 그래서 화면에서 관찰한
줄 나눔을 `calibration/line_break_cases.json` 에 모아 두고, 빌더가 쓰는 모델이
그것과 맞는지 여기서 확인한다.

    python dev_scripts/check_line_model.py            # 현재 모델 점검
    python dev_scripts/check_line_model.py --fit      # 맞는 공백계수 범위 탐색

실측 사례를 늘릴수록 모델이 정확해진다. 새로 어긋나는 것을 발견하면
JSON 에 한 줄 보태고 이 스크립트를 돌려 상수를 다시 맞추면 된다.
"""

import os
import sys
import json
import argparse

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from core.unified_hwpx_builder import UnifiedHwpxBuilder as B

CASES = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "calibration", "line_break_cases.json")


def load_cases():
    with open(CASES, encoding="utf-8") as f:
        return json.load(f)


def _w(text, em, space_ratio, latin_ratio):
    """폭 계산. 비율을 바꿔 가며 맞출 수 있게 여기서 직접 센다."""
    return sum(em * space_ratio if c == " "
               else (em if ord(c) > 0x2E80 else em * latin_ratio)
               for c in text)


def check(cases, squeeze=None, effect=None, latin=None):
    """각 사례에서 '1행은 들어가고 다음 낱말은 밀린다'가 재현되는지 본다."""
    sq = B.SPACE_RATIO if squeeze is None else squeeze
    ef = B.SPACING_EFFECT if effect is None else effect
    la = B.LATIN_RATIO if latin is None else latin
    ok = 0
    rows = []
    for c in cases:
        em = c["pt"] * 100
        f = 1 + ef * c["applied"] / 100.0
        w1 = _w(c["line1"], em, sq, la) * f
        w2 = _w(c["line1"] + " " + c["pushed"], em, sq, la) * f
        good = w1 <= c["avail"] < w2
        ok += good
        rows.append((c["id"], good, w1, w2, c["avail"]))
    return ok, rows


def fit(cases):
    """모든 사례를 만족하는 (공백계수, 자간효과, 영문계수) 조합을 찾는다.

    영문계수를 함께 맞추는 까닭 — 처음 모은 18건은 **모두 한글 문장**이어서
    영문계수를 한 번도 검증하지 않았다. 영문이 든 줄을 넣고 나서야 0.54가
    이 글꼴에 너무 넓다는 것이 드러났다(AGENTS.md 10-13).
    """
    best, top = [], 0
    for lai in range(38, 61):
        for sqi in range(20, 61):
            for efi in range(30, 131):
                ok = check(cases, sqi / 100.0, efi / 100.0, lai / 100.0)[0]
                if ok > top:
                    top, best = ok, []
                if ok == top:
                    best.append((sqi / 100.0, efi / 100.0, lai / 100.0))
    return top, best


def main():
    ap = argparse.ArgumentParser(description="줄 나눔 모델 점검")
    ap.add_argument("--fit", action="store_true", help="맞는 공백계수 구간 탐색")
    args = ap.parse_args()

    cases = load_cases()
    ok, rows = check(cases)
    print("실측 %d건 · 현재 공백비율 %.2f → %d건 일치" % (len(cases), B.SPACE_RATIO, ok))
    for cid, good, w1, w2, avail in rows:
        if not good:
            print("   [어긋남] %-9s 1행 %6.0f / +낱말 %6.0f / 가용 %6d"
                  % (cid, w1, w2, avail))

    if args.fit:
        import statistics
        top, band = fit(cases)
        print()
        print("최대 일치 %d/%d건" % (top, len(cases)))
        print("  공백계수 %.2f ~ %.2f  /  자간효과 %.2f ~ %.2f  /  영문계수 %.2f ~ %.2f"
              % (min(b[0] for b in band), max(b[0] for b in band),
                 min(b[1] for b in band), max(b[1] for b in band),
                 min(b[2] for b in band), max(b[2] for b in band)))
        print("  권장(중앙값) → SPACE_RATIO %.2f / SPACING_EFFECT %.2f / LATIN_RATIO %.2f"
              % (statistics.median([b[0] for b in band]),
                 statistics.median([b[1] for b in band]),
                 statistics.median([b[2] for b in band])))
    return 0 if ok == len(cases) else 1


if __name__ == "__main__":
    sys.exit(main())
