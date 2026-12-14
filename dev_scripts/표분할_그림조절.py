#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""표가 쪽을 넘어 갈라지면, 그 앞의 그림을 줄여 표를 한 쪽에 담는다.

    python dev_scripts/표분할_그림조절.py <렌더.pdf> <원고.txt>

표는 쪽을 넘어 이어질 수 있다(AGENTS.md 10-9). 이어지는 것이 빈 자리를 남기는
것보다는 낫지만, **한 표가 두 쪽에 걸치면 읽기 어렵다.** 앞 쪽에 그림이 있으면
그 그림을 넘친 만큼 줄이는 것이 가장 싼 해법이다 — 원고의 글을 건드리지 않고
`그림 : <경로> | NN%` 의 숫자만 낮추면 된다(10-5 의 첫째 손질과 같은 수단).

그림이 없는 쪽은 이 방법으로 고칠 수 없다. 그런 쪽은 알리기만 한다.

그림을 줄이면 뒤의 것이 위로 올라와 쪽 나눔이 다시 정해진다. 그래서 한 번에
끝나지 않는다 — 빌드·렌더·측정을 되풀이해야 한다(부르는 쪽에서 돈다).
"""

import io
import re
import sys
import argparse

여유 = 8          # 넘친 높이에 이만큼 더 줄인다. 어림이 모자라면 그대로 갈린다.
최소배율 = 80     # 가로는 표 폭에 고정이므로 퍼센트는 키만 줄인다. 20%를 넘게
                 # 누르면 그림이 눈에 띄게 늘어나 보인다. 그보다 더 줄여야 하면
                 # 그림이 아니라 표나 글에서 자리를 내야 한다.


def 가로선(p):
    return [(r.y0, r.y1) for r in (x["rect"] for x in p.get_drawings())
            if r.width > 200 and r.height < 2]


def 첫글y(p):
    값 = [l["bbox"][1] for b in p.get_text("dict")["blocks"] for l in b.get("lines", [])
          if "".join(s["text"] for s in l["spans"]).strip()]
    return min(값) if 값 else 9999


def 갈린표찾기(doc):
    """(앞쪽 번호, 넘어간 높이) 목록."""
    난것 = []
    for i in range(doc.page_count - 1):
        p, q = doc[i], doc[i + 1]
        s, n = 가로선(p), 가로선(q)
        if not s or not n:
            continue
        표끝 = max(y1 for _, y1 in s)
        첫선 = min(y0 for y0, _ in n)
        글 = 첫글y(q)
        if 표끝 > p.rect.height - 110 and 첫선 <= 글 + 6 and 첫선 < 220:
            뒷끝 = max((y1 for y0, y1 in n if y1 < 글 + 400), default=첫선)
            난것.append((i + 1, 뒷끝 - 첫선))
    return 난것


def 본문그림(p, 최소폭=200, 최소높이=60):
    """그 쪽의 본문 그림.

    폭만으로 거르면 안 된다 — 그림을 줄이고 나면 본문 그림이 그 문턱 아래로
    내려가 목록에서 빠지고, 원고의 몇 번째 그림인지가 어긋난다(실제로 25개가
    21개로 세어져 엉뚱한 그림을 줄였다). 양식이 박아 둔 것은 **납작하다** —
    표제부 로고 127x23, 표지 로고 283x51. 높이로 함께 거른다.
    """
    return [im["bbox"] for im in p.get_image_info()
            if im["bbox"][2] - im["bbox"][0] > 최소폭
            and im["bbox"][3] - im["bbox"][1] > 최소높이]


def 그림차례(doc, 최소폭=200):
    """문서 차례대로 (쪽번호, 네모) — 원고의 '그림 :' 줄과 같은 순서다."""
    난것 = []
    for i, p in enumerate(doc):
        for b in sorted(본문그림(p, 최소폭), key=lambda x: x[1]):
            난것.append((i + 1, b))
    return 난것


def 고치기(pdf, 원고):
    import fitz
    doc = fitz.open(pdf)
    갈린 = 갈린표찾기(doc)
    그림들 = 그림차례(doc)

    줄 = io.open(원고, encoding="utf-8").read().splitlines()
    그림줄 = [i for i, l in enumerate(줄) if l.startswith("그림 :")]
    if len(그림줄) != len(그림들):
        # 차례가 어긋난 채로 고치면 엉뚱한 그림을 줄인다. 그럴 바에는 멈춘다.
        print("[!] 원고의 그림 %d개 · 렌더의 그림 %d개 — 차례가 어긋나 멈춥니다"
              % (len(그림줄), len(그림들)))
        return [], []

    바꾼것, 못고친쪽 = [], []
    for 쪽, 넘침 in 갈린:
        p = doc[쪽 - 1]
        선 = 가로선(p)
        표시작 = min(y0 for y0, _ in 선) if 선 else 0
        # 그 쪽에서 넘친 표보다 위에 있는 그림을 고른다. 표가 쪽 맨 위에서
        # 이어지는 쪽에서는 그 아래 그림이 다음 표를 밀고 있는 것이다.
        후보 = [(k, b) for k, (쪽n, b) in enumerate(그림들) if 쪽n == 쪽]
        if not 후보:
            못고친쪽.append((쪽, 넘침))
            continue
        k, b = 후보[-1]
        높이 = b[3] - b[1]
        현재 = 배율읽기(줄[그림줄[k]])
        새높이 = 높이 - (넘침 + 여유)
        새배율 = max(최소배율, int(현재 * 새높이 / 높이))
        if 새배율 >= 현재:
            못고친쪽.append((쪽, 넘침))
            continue
        줄[그림줄[k]] = 배율쓰기(줄[그림줄[k]], 새배율)
        바꾼것.append((쪽, 넘침, 현재, 새배율, round(높이)))

    if 바꾼것:
        io.open(원고, "w", encoding="utf-8", newline="\n").write("\n".join(줄) + "\n")
    return 바꾼것, 못고친쪽


def 배율읽기(줄):
    m = re.search(r"\|\s*(\d+)\s*%", 줄)
    return int(m.group(1)) if m else 100


def 배율쓰기(줄, 값):
    if re.search(r"\|\s*\d+\s*%", 줄):
        return re.sub(r"\|\s*\d+\s*%", "| %d%%" % 값, 줄)
    return 줄 + " | %d%%" % 값


def 머리행만남은표(doc):
    """갈린 표 가운데 **앞 쪽에 머리행만 남은** 것의 제목을 찾는다.

    머리행 하나만 남고 자료가 통째로 넘어가면 앞 쪽의 그 조각은 읽을 거리가
    없다. 그런 표는 제목부터 다음 쪽으로 넘기는 편이 낫다(AGENTS.md 10-11).
    자료가 여러 행 남아 있는 표는 그대로 둔다 — 넘기면 앞 쪽이 통째로 빈다.
    """
    난것 = []
    for 쪽, _ in 갈린표찾기(doc):
        p = doc[쪽 - 1]
        제목 = [(l["bbox"][1], "".join(s["text"] for s in l["spans"]).strip())
                for b in p.get_text("dict")["blocks"] for l in b.get("lines", [])]
        제목 = [(y, t) for y, t in 제목 if t.startswith("<") and "표" in t]
        if not 제목:
            continue
        기준 = max(y for y, _ in 제목)
        줄 = sorted({round(y0) for y0, _ in 가로선(p) if y0 > 기준})
        if len(줄) < 3:          # 위 테두리 + 머리행 아래 = 자료 행 0개
            난것.append((쪽, 제목[-1][1], len(줄)))
    return 난것


def main():
    ap = argparse.ArgumentParser(description="갈린 표 앞의 그림을 줄인다")
    ap.add_argument("pdf")
    ap.add_argument("원고")
    a = ap.parse_args()
    import fitz, json, os
    머리만 = 머리행만남은표(fitz.open(a.pdf))
    if 머리만:
        길 = os.path.splitext(a.원고)[0] + ".쪽나눔.json"
        쓸것 = sorted({(제목 or "").replace(" ", "")[:40] for _, 제목, _ in 머리만})
        io.open(길, "w", encoding="utf-8", newline=chr(10)).write(
            json.dumps(쓸것, ensure_ascii=False, indent=1))
        print("머리행만 남고 갈린 표 %d건 — 제목부터 다음 쪽으로 넘깁니다" % len(머리만))
        for 쪽, 제목, n in 머리만:
            print("   %2d쪽 (가로선 %d줄) %s" % (쪽, n, 제목[:44]))

    바꾼것, 못고친쪽 = 고치기(a.pdf, a.원고)
    print("갈린 표 %d건 · 그림을 줄인 것 %d건" % (len(바꾼것) + len(못고친쪽), len(바꾼것)))
    for 쪽, 넘침, 옛, 새, h in 바꾼것:
        print("   %2d쪽 넘침 %3dpt · 그림 %dpt %d%% → %d%%" % (쪽, 넘침, h, 옛, 새))
    for 쪽, 넘침 in 못고친쪽:
        print("   %2d쪽 넘침 %3dpt · 앞에 줄일 그림이 없습니다" % (쪽, 넘침))
    return 0 if not 못고친쪽 else 0


if __name__ == "__main__":
    sys.exit(main())
