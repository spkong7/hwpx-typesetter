#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""렌더 결과에서 잰 값으로 문단 자간을 정하고 문서를 다시 만든다.

글자 폭을 추정해 계산하는 방식은 번번이 빗나갔다. 여기서는 추정을 쓰지 않고
**렌더된 페이지에서 잰 것만** 쓴다.

    윗줄은 양쪽 정렬로 본문 폭(avail)까지 늘어나 있다.
    꼬리는 늘어나지 않았으므로 그 폭(tail)이 실제 값이다.
    꼬리를 윗줄로 올리려면 (avail + tail + 공백) 이 avail 안에 들어와야 한다.

        더 조여야 할 자간 = (avail / (avail + tail + 공백) - 1) / 자간효과

지금 문서에 이미 들어가 있는 자간에 이 값을 **더한다**.

    python dev_scripts/apply_measured_widows.py <실측.json> <원고> <양식> <결과>
"""

import os
import sys
import json
import zipfile
import argparse
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from core.unified_hwpx_builder import UnifiedHwpxBuilder as B, HP_NS, HH_NS

BULLETS = "□■▪◼ㅇoO○◯●-*※"


def current_spacings(hwpx):
    """문서에 지금 들어가 있는 문단별 자간을 읽는다. {열쇠: 자간}"""
    with zipfile.ZipFile(hwpx) as z:
        hdr = ET.fromstring(z.read("Contents/header.xml"))
        names = sorted(n for n in z.namelist() if n.startswith("Contents/section"))
        # 본문은 section1 이 있으면 그것. "3개 이상이면 section1" 로 보면
        # 참고 쪽을 뺀 full 양식(섹션 2개)에서 표지를 본문으로 읽는다.
        body = ET.fromstring(z.read("Contents/section1.xml"
                                    if "Contents/section1.xml" in names else names[0]))

    spacing = {}
    for cp in hdr.findall(".//{%s}charPr" % HH_NS):
        el = cp.find("{%s}spacing" % HH_NS)
        spacing[cp.attrib.get("id")] = int(el.attrib.get("hangul", "0")) if el is not None else 0

    out = {}
    for p in body.findall(".//{%s}p" % HP_NS):
        runs = p.findall("{%s}run" % HP_NS)
        if not runs:
            continue
        text = "".join(t.text or "" for t in p.findall(".//{%s}t" % HP_NS))
        body_txt = text.lstrip(BULLETS + " ")
        if not body_txt.strip():
            continue
        out[B.widow_key(body_txt)] = spacing.get(runs[-1].attrib.get("charPrIDRef"), 0)
    return out


def needed_extra(widow, effect):
    """이 꼬리를 올리는 데 더 필요한 자간(%). 잰 값만 쓴다."""
    avail = widow["avail"]
    tail = widow["tail_w"]
    space = widow["pt"] * B.SPACE_RATIO
    ratio = avail / (avail + tail + space)
    return (ratio - 1) * 100 / effect


def manuscript_paragraphs(src):
    """원고에서 본문 문단들을 뽑는다(글머리와 앞 공백을 뗀 상태)."""
    out = []
    with open(src, encoding="utf-8") as f:
        for line in f:
            t = line.strip()
            if not t or ":" in t.split(" ")[0]:
                continue
            if t[0] in BULLETS:
                out.append(t.lstrip(BULLETS + " "))
    return out


def match_paragraph(paras, prev, tail):
    """렌더에서 본 앞줄·꼬리로 원고의 문단을 찾는다.

    열쇠를 앞줄만으로 만들면 안 된다. 빌더는 **문단 전체**의 앞부분으로
    열쇠를 만들기 때문에, 두 줄짜리 문단에서 꼬리가 빠지면 열쇠가 어긋나
    지정한 자간이 조용히 무시된다(실제로 그렇게 놓쳤다).
    """
    head = prev.lstrip(BULLETS + " ").replace(" ", "")[:20]
    tail_c = tail.replace(" ", "")
    for para in paras:
        flat = para.replace(" ", "")
        if flat.startswith(head) and flat.endswith(tail_c):
            return para
    return None


def build_overrides(measure_json, hwpx, src, effect=None, margin=2):
    effect = effect or B.SPACING_EFFECT
    with open(measure_json, encoding="utf-8") as f:
        m = json.load(f)
    right = m["column_right_pt"]
    cur = current_spacings(hwpx)
    paras = manuscript_paragraphs(src)

    overrides, skipped, unmatched = {}, [], []
    for w in m["widows"]:
        w = dict(w, avail=right - w["start_x"])
        para = match_paragraph(paras, w["prev"], w["tail"])
        if para is None:
            unmatched.append(w)
            continue
        key = B.widow_key(para)
        now = cur.get(key, 0)
        want = int(now + needed_extra(w, effect)) - margin
        if want < B.WIDOW_MIN_SPACING:
            skipped.append((w, want))
            continue
        overrides[key] = want
    return overrides, skipped, unmatched, m


def main():
    ap = argparse.ArgumentParser(description="실측으로 문단 자간을 정해 다시 만들기")
    ap.add_argument("measure"); ap.add_argument("src")
    ap.add_argument("template"); ap.add_argument("out")
    ap.add_argument("--base", default=None, help="현재 자간을 읽을 문서(기본: out)")
    args = ap.parse_args()

    base = args.base or args.out
    if not os.path.exists(base):
        print("[!] 현재 자간을 읽을 문서가 없습니다:", base)
        return 1

    overrides, skipped, unmatched, m = build_overrides(args.measure, base, args.src)
    print("실측 꼬리 %d개 → 자간 지정 %d개" % (len(m["widows"]), len(overrides)))
    for k, v in overrides.items():
        print("   %4d%%  %s…" % (v, k[:34]))
    for w, want in skipped:
        print("   [넘침] %s%% 필요 — 문장을 줄이십시오: %s" % (want, w["prev"][:40]))
    for w in unmatched:
        print("   [못 찾음] 원고에서 문단을 찾지 못했습니다: %s" % w["prev"][:40])

    B(args.template, data_path=args.src, output_path=args.out,
      widow_overrides=overrides).build()
    return 0


if __name__ == "__main__":
    sys.exit(main())
