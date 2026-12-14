#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""그림의 바깥 여백을 잘라 키를 줄인다. 원본은 건드리지 않는다.

    python dev_scripts/그림_여백잘라.py <그림폴더> -o <잘라낸폴더>

표가 쪽을 넘어 갈릴 때 앞의 그림을 줄여야 하는데(AGENTS.md 10-10), 배율을
낮추면 가로까지 함께 줄어 '그림 가로 = 표 가로' 규칙이 깨진다. 세로만 눌러
맞추면 그림이 늘어나 보인다. **먼저 할 일은 여백을 잘라 내는 것이다** —
가로를 지키고 비율도 지키면서 키만 준다. 이 저장소의 그림들은 바깥 여백이
15~48% 였다.
"""

import os
import sys
import glob
import argparse


def 잘라내기(들어온, 나갈, 여유=6):
    from PIL import Image, ImageChops
    os.makedirs(나갈, exist_ok=True)
    결과 = []
    for p in sorted(glob.glob(os.path.join(들어온, "*.png"))
                    + glob.glob(os.path.join(들어온, "*.jpg"))):
        im = Image.open(p).convert("RGB")
        배경 = Image.new("RGB", im.size, im.getpixel((0, 0)))
        상자 = ImageChops.difference(im, 배경).getbbox()
        이름 = os.path.basename(p)
        if not 상자:
            im.save(os.path.join(나갈, 이름))
            결과.append((이름, im.height, im.height))
            continue
        x0, y0, x1, y1 = 상자
        # 여백을 조금 남긴다. 바싹 자르면 글자가 테두리에 붙어 답답하다.
        x0 = max(0, x0 - 여유); y0 = max(0, y0 - 여유)
        x1 = min(im.width, x1 + 여유); y1 = min(im.height, y1 + 여유)
        새 = im.crop((x0, y0, x1, y1))
        새.save(os.path.join(나갈, 이름))
        결과.append((이름, im.height, 새.height))
    return 결과


def main():
    ap = argparse.ArgumentParser(description="그림 바깥 여백 잘라 내기")
    ap.add_argument("폴더")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--여유", type=int, default=6)
    a = ap.parse_args()
    결과 = 잘라내기(a.폴더, a.out, a.여유)
    전 = sum(h for _, h, _ in 결과); 후 = sum(h for _, _, h in 결과)
    print("그림 %d장 · 높이 합계 %d → %d (%.1f%% 줄어듦)"
          % (len(결과), 전, 후, (1 - 후 / 전) * 100 if 전 else 0))
    for 이름, h0, h1 in 결과:
        if h1 < h0 * 0.97:
            print("   %-40s %4d → %4d (%.0f%%)" % (이름[:40], h0, h1, (1 - h1 / h0) * 100))
    return 0


if __name__ == "__main__":
    sys.exit(main())
