#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""렌더된 PDF 한 장에서 조판 실측값을 뽑는다.

아래한글은 외부에서 문서를 열 때마다 승인 창을 띄우고 사람이 눌러 주어야
한다. 그래서 "조금 고치고 다시 그려 본다"를 여러 번 반복할 수 없다.
대신 **한 번 그린 결과에서 최대한 많이 재서** 계산을 정확하게 만든다.

무엇을 재는가

  * 본문 오른쪽 끝 — 페이지 폭에서 여백을 뺀 값과 실제가 다르다(746 차이).
  * 글자 폭 — 한글은 글자 크기와 같지만, 영문과 공백의 비율은 글꼴마다 다르다.
    양쪽 정렬로 늘어나지 않은 **마지막 줄**들만 골라 역산한다.
  * 짧은 마지막 줄 — 실제로 그렇게 그려진 것만 센다. 짐작이 아니다.

    python dev_scripts/measure_from_pdf.py <렌더된.pdf>
"""

import os
import re
import sys
import json
import argparse

BULLETS = set("□■▪◼ㅇoO○◯●-*※")


def read_lines(pdf_path):
    """줄마다 (쪽, 글, x0, x1, 글자크기)를 뽑는다."""
    import fitz
    out = []
    with fitz.open(pdf_path) as doc:
        for pno, page in enumerate(doc):
            for blk in page.get_text("dict")["blocks"]:
                for ln in blk.get("lines", []):
                    spans = ln.get("spans", [])
                    txt = "".join(s["text"] for s in spans).strip()
                    if not txt:
                        continue
                    size = max((s["size"] for s in spans), default=0)
                    out.append({"page": pno + 1, "text": txt,
                                "x0": ln["bbox"][0], "x1": ln["bbox"][2],
                                "pt": size})
    return out


def column_right(lines, tol=1.0):
    """본문 오른쪽 끝. 양쪽 정렬로 꽉 찬 줄들이 만드는 경계."""
    xs = sorted((l["x1"] for l in lines), reverse=True)
    if not xs:
        return 0.0
    top = xs[0]
    same = [x for x in xs if top - x <= tol]
    return sum(same) / len(same)


def unstretched(lines, right, gap=6.0):
    """양쪽 정렬로 늘어나지 않은 줄 — 오른쪽 끝에 닿지 않은 줄."""
    return [l for l in lines if l["x1"] < right - gap]


def fit_glyph(lines):
    """마지막 줄들의 실제 폭에서 영문·공백의 폭 비율을 역산한다.

    한글 한 글자는 글자 크기와 같다고 두고(전각), 영문과 공백만 맞춘다.
    폭 = pt * (한글수 + latin*영문수 + space*공백수)
    """
    rows = []
    for l in lines:
        t, pt = l["text"], l["pt"]
        if pt <= 0 or len(t) < 6:
            continue
        han = sum(1 for c in t if ord(c) > 0x2E80)
        sp = t.count(" ")
        lat = len(t) - han - sp
        w = l["x1"] - l["x0"]
        rows.append((han, lat, sp, w / pt))
    if len(rows) < 5:
        return None

    best, err_best = None, None
    for li in range(30, 81):                 # 영문 0.30~0.80
        for si in range(15, 71):             # 공백 0.15~0.70
            lat_r, sp_r = li / 100.0, si / 100.0
            err = sum(abs(h + lat_r * la + sp_r * s - w) for h, la, s, w in rows)
            if err_best is None or err < err_best:
                err_best, best = err, (lat_r, sp_r)
    return {"latin": best[0], "space": best[1],
            "avg_err_pt": round(err_best / len(rows), 3), "samples": len(rows)}


def widows(lines, right, max_chars=4, gap=6.0):
    """실제로 짧게 남은 마지막 줄."""
    out = []
    for i, l in enumerate(lines):
        if i == 0:
            continue
        if len(l["text"].replace(" ", "")) > max_chars:
            continue
        if l["text"][0] in BULLETS:
            continue
        prev = lines[i - 1]
        if prev["x1"] < right - gap:          # 앞줄이 꽉 차야 꼬리다
            continue
        out.append({"page": l["page"], "tail": l["text"], "pt": l["pt"],
                    "tail_w": round(l["x1"] - l["x0"], 1),
                    "start_x": round(l["x0"], 1),
                    "prev": prev["text"]})
    return out


MIN_FIGURE_PT = 250.0      # 본문에 넣은 그림의 최소 가로 폭. 양식 로고(127pt)와 가른다
MIN_RULE_PT = 120.0        # 표 격자로 볼 가로선의 최소 길이
# 300pt 로 두었더니 칸이 좁은 표를 통째로 놓쳤다. 단일형 양식 B 의 2열 표는
# 테두리가 칸마다 따로 그려져 가장 긴 선이 141pt 였고, 표가 바로 아래 있는데도
# "표 제목만 홀로 남았다"고 잘못 짚었다. 길이를 낮추는 대신 **여러 줄이 모여
# 있을 때만** 표로 본다(가로선 3개 이상).


def page_content(page):
    """한 쪽에서 눈에 보이는 것들의 맨 위 좌표를 종류별로 모은다.

    글만 봐서는 안 된다. 그림이나 표로 시작하는 쪽은 첫 글자가 한참
    아래에 있어서, 글만 재면 "빈 줄로 시작했다"고 잘못 읽는다.
    """
    text_y, text_s = None, ""
    for blk in page.get_text("dict")["blocks"]:
        for ln in blk.get("lines", []):
            s = "".join(sp["text"] for sp in ln["spans"]).strip()
            if s and (text_y is None or ln["bbox"][1] < text_y):
                text_y, text_s = ln["bbox"][1], s
    figs = [i["bbox"] for i in page.get_image_info()
            if i["bbox"][2] - i["bbox"][0] > MIN_FIGURE_PT]
    rules = [d["rect"] for d in page.get_drawings()
             if d["rect"].height < 3 and d["rect"].width > MIN_RULE_PT]
    # 가로선 하나는 표가 아니라 양식의 머리말 구분선일 수 있다. 그것을 내용의
    # 맨 위로 치면 그 쪽만 기준이 위로 올라가, 나머지 쪽이 모두 "빈 줄로 시작"
    # 으로 잘못 잡힌다(글머리표 양식에서 실제로 두 쪽이 그랬다).
    # 표로 볼 만큼 줄이 모여 있을 때만 맨 위 후보로 삼는다.
    rule_top = min((r.y0 for r in rules), default=None) if len(rules) >= 3 else None
    return {"text_y": text_y, "text": text_s,
            "fig_y": min((b[1] for b in figs), default=None), "figs": len(figs),
            "rule_y": rule_top, "rules": len(rules)}


# 빈 줄 하나는 본문 한 줄만큼(약 24pt) 밀어낸다. 그보다 작은 어긋남은 빈 줄이
# 아니라 글자 크기가 다른 줄이나 표제부 띠가 조금 아래에서 시작한 것이다.
# 여유를 8pt로 잡았더니 절 표제부(기준+9.6)가 모두 걸렸다.
PAGE_TOP_SLACK = 14.0


def page_tops(pdf_path, slack=PAGE_TOP_SLACK):
    """쪽마다 맨 위의 것이 어디서 시작하는지 잰다.

    빈 줄은 PDF 에 아무 자국도 남기지 않는다. 그래서 "쪽이 빈 줄로 시작했는가"
    는 내용을 봐서는 알 수 없고, **맨 위의 것이 평소보다 아래에서 시작하는지**
    로 안다. 여러 쪽의 값 가운데 가장 위를 기준으로 삼는다.
    """
    import fitz
    rows = []
    with fitz.open(pdf_path) as doc:
        for pno, page in enumerate(doc):
            c = page_content(page)
            tops = [v for v in (c["text_y"], c["fig_y"], c["rule_y"]) if v is not None]
            if not tops:
                continue
            top = min(tops)
            rows.append({"page": pno + 1, "y": round(top, 1), "text": c["text"],
                         "text_y": c["text_y"],
                         "opens_with": ("글" if top == c["text_y"]
                                        else ("그림" if top == c["fig_y"] else "표"))})
    if not rows:
        return []
    # 기준은 **글**의 맨 위에서 잡는다. 표나 그림까지 넣어 기준을 잡으면,
    # 머리말 구분선처럼 본문 영역 위에 그려지는 것이 기준을 끌어내려
    # 나머지 쪽이 모두 "빈 줄로 시작"으로 잡힌다(ICT동향보고서가 그랬다).
    # 그림·표는 "그 쪽이 무엇으로 시작하는가"를 가릴 때만 쓴다.
    base = min((r["text_y"] for r in rows if r["text_y"] is not None),
               default=min(r["y"] for r in rows))
    # 표지와, 표지 제목이 되풀이되는 본문 표제부는 원래 아래에서 시작한다.
    # 대제목으로만 걸러 냈더니 표 제목으로 시작하는 쪽을 놓쳤다(실제로
    # 빈 줄 세 줄을 이고 시작한 쪽이 통과했다). 제목이 같은 쪽만 뺀다.
    cover_text = rows[0]["text"]
    for r in rows:
        r["gap"] = round(r["y"] - base, 1)
        exempt = r["page"] == 1 or r["text"] == cover_text
        # 그림이나 표로 시작하는 쪽은 그 자체가 맨 윗줄을 차지하므로 대상이 아니다.
        r["blank_top"] = (r["opens_with"] == "글" and not exempt
                          and r["gap"] > slack)
    return rows


def page_visuals(pdf_path):
    """쪽마다 그림이나 표가 있는지 센다.

    "쪽마다 그림 또는 표를 하나 이상" 같은 요구는 원고를 봐서는 확인할 수
    없다. 쪽 나눔은 렌더해야 정해지기 때문이다. 표지와 표제부만 있는 쪽은
    본디 그림이 없어도 되므로 세되 따로 표시한다.
    """
    import fitz
    rows = []
    with fitz.open(pdf_path) as doc:
        for pno, page in enumerate(doc):
            c = page_content(page)
            rows.append({"page": pno + 1, "figures": c["figs"],
                         "table_rules": c["rules"],
                         "has_visual": c["figs"] > 0 or c["rules"] >= 3,
                         "first_text": c["text"][:40]})
    return rows


LOW_FILL_RATIO = 0.40      # 이보다 덜 찬 쪽은 눈에 띄게 비어 보인다


def _furniture_ys(doc, tol=2.0):
    """쪽마다 같은 자리에 되풀이되는 줄 — 머리말과 쪽번호.

    본문이 어디까지인지 재려면 이것들을 빼야 한다. 쪽번호를 본문으로 세면
    어느 쪽이든 아래끝까지 찬 것으로 나와, 한 줄만 있는 쪽도 꽉 찬 것처럼
    보인다(실제로 모든 쪽이 106%로 나왔다).
    """
    from collections import Counter
    seen = Counter()
    for page in doc:
        ys = set()
        for b in page.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                t = "".join(sp["text"] for sp in l["spans"]).strip()
                if t and len(t) <= 15:            # 쪽번호·머리말은 짧다
                    ys.add(round(l["bbox"][1] / tol) * tol)
        seen.update(ys)
    need = max(2, int(len(doc) * 0.6))
    return {y for y, n in seen.items() if n >= need}


def page_fill(pdf_path, top=None, bottom=None):
    """쪽마다 내용이 세로로 얼마나 차지하는지 잰다.

    한 쪽이 너무 비면 읽는 사람은 "여기서 끝났나" 하고 멈칫한다. 절이 바뀌는
    자리라면 어쩔 수 없지만, 그렇지 않은데 비어 있다면 앞 쪽으로 당길 수 있는
    것이 남아 있다는 뜻이다. 쪽 나눔이 정해진 뒤에야 알 수 있다.
    """
    import fitz
    rows = []
    with fitz.open(pdf_path) as doc:
        # 본문 영역은 양식마다 다르다. 쪽마다 되풀이되는 머리말·쪽번호를 뺀
        # 나머지 글의 범위를 그 문서의 본문 영역으로 삼는다.
        furniture = _furniture_ys(doc)

        def body_lines(page):
            out = []
            for b in page.get_text("dict")["blocks"]:
                for l in b.get("lines", []):
                    if not "".join(sp["text"] for sp in l["spans"]).strip():
                        continue
                    if round(l["bbox"][1] / 2.0) * 2.0 in furniture:
                        continue
                    out.append(l["bbox"])
            return out

        spans = [bb for page in doc for bb in body_lines(page)]
        if top is None:
            top = min((bb[1] for bb in spans), default=0.0)
        if bottom is None:
            bottom = max((bb[3] for bb in spans), default=top + 1)
        area = max(bottom - top, 1.0)

        for pno, page in enumerate(doc, 1):
            ys = []
            for bb in body_lines(page):
                ys += [bb[1], bb[3]]
            ys += [v for i in page.get_image_info()
                   if i["bbox"][2] - i["bbox"][0] > MIN_FIGURE_PT
                   for v in (i["bbox"][1], i["bbox"][3])]
            ys += [v for d in page.get_drawings()
                   if d["rect"].width > MIN_RULE_PT
                   for v in (d["rect"].y0, d["rect"].y1)]
            if not ys:
                rows.append({"page": pno, "fill": 0.0, "bottom": top, "free": area})
                continue
            end = max(ys)
            rows.append({"page": pno,
                         "fill": round((end - top) / area, 3),
                         "bottom": round(end, 1),
                         "free": round(bottom - end, 1)})

        # 절이 끝나는 쪽은 덜 차는 것이 정상이다(AGENTS.md 10-3). 다음 쪽이
        # 절 표제부나 참고 쪽으로 시작하면 이 쪽이 그 자리다. 규칙에는 적어
        # 두고 검사는 몰라서, 정상인 쪽을 결함으로 세고 있었다.
        starts = {}
        for pno, page in enumerate(doc, 1):
            first, top_y = "", None
            for b in page.get_text("dict")["blocks"]:
                for l in b.get("lines", []):
                    t = "".join(sp["text"] for sp in l["spans"]).strip()
                    if t and (top_y is None or l["bbox"][1] < top_y):
                        top_y, first = l["bbox"][1], t
            starts[pno] = first
        for r in rows:
            nxt = starts.get(r["page"] + 1, "")
            r["chapter_end"] = bool(re.match(r"^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]\s*[.·]", nxt)
                                    or nxt.startswith(("참고", "붙임", "별첨")))
    return rows


# 규격 글자와, 눈으로는 비슷하지만 다른 글자들을 함께 넣는다. 글자가 틀린
# 것은 따로 세고(defect_report 의 "규격에 없는 글머리"), 여기서는 **글쓴이가
# 무엇을 대제목으로 뜻했는지**만 본다. 넣지 않으면 그 줄이 앞 계층의 "이어지는
# 줄"로 잘못 묶여, 열에서 벗어난 줄이 실제보다 부풀려진다(실제로 17개가 나왔다).
# 절 제목 — "4." "4-1." "Ⅱ." 로 시작하고 짧다.
_CHAPTER_TITLE = re.compile(r"^\s*(?:\d+(?:-\d+)*\.|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+\s*\.)\s+\S")
LEVEL_OF = {"□": 0, "■": 0, "▪": 0, "◼": 0, "ㅁ": 0, "ᄆ": 0,
            # 글머리표 양식이 쓰는 윙딩 글자. PDF 에는 n / l 로 나온다.
            "": 0, "n": 0, "": 1,
            "ㅇ": 1, "o": 1, "O": 1, "○": 1, "◯": 1, "●": 1, "◦": 1,
            "-": 2, "–": 2, "ㆍ": 2,
            "*": 3, "※": 3}
COLUMN_TOL = 1.5           # 이만큼 어긋나면 눈에 띈다(본문 글자 폭의 1/10)


def _table_line_ys(pdf_path):
    """표 격자 안에 들어 있는 글줄을 가려낸다.

    가로선이 위아래로 감싸고 있고 그 선이 그 줄의 가로 범위를 덮으면 표 안이다.
    """
    import fitz
    marked = set()
    with fitz.open(pdf_path) as doc:
        for pno, page in enumerate(doc, 1):
            rules = [d["rect"] for d in page.get_drawings()
                     if d["rect"].height < 3 and d["rect"].width > MIN_RULE_PT]
            if len(rules) < 3:
                continue
            for blk in page.get_text("dict")["blocks"]:
                for ln in blk.get("lines", []):
                    txt = "".join(sp["text"] for sp in ln["spans"]).strip()
                    if not txt:
                        continue
                    x0, y0, x1, y1 = ln["bbox"]
                    above = [r for r in rules if r.y0 <= y0 and r.x0 <= x0 and r.x1 >= x1]
                    below = [r for r in rules if r.y0 >= y1 and r.x0 <= x0 and r.x1 >= x1]
                    if above and below and (y0 - max(r.y0 for r in above)) < 60:
                        size = max((sp["size"] for sp in ln["spans"]), default=0)
                        marked.add((pno, round(x0, 1), round(size, 1)))
    return marked


def column_alignment(pdf_path, tol=COLUMN_TOL):
    """계층마다 첫 글자와 이어지는 줄이 같은 열에 서는지 센다.

    "열이 맞았는가"는 사람이 문서를 받아 들고 가장 먼저 보는 것이고,
    조판을 손으로 할 때 가장 자주 어긋나는 곳이다. 계층마다 가장 흔한
    x 좌표를 그 계층의 열로 보고, 거기서 벗어난 줄을 센다.
    """
    from collections import Counter, defaultdict
    lines = read_lines(pdf_path)

    # 쪽마다 되풀이되는 줄(머리말·표제부 부제)은 본문이 아니다. 빼지 않으면
    # 앞 계층의 "이어지는 줄"로 묶여 열에서 벗어난 것처럼 세어진다.
    pages = len({l["page"] for l in lines}) or 1
    seen = Counter(l["text"] for l in lines)
    repeated = {t for t, n in seen.items() if n >= max(2, pages * 0.6)}

    # 표 안의 글은 본문의 열과 상관이 없다. 표 제목과 쪽번호도 마찬가지다.
    # 빼지 않으면 표가 많은 문서에서 "열에서 벗어난 줄"이 통째로 부풀려진다
    # (표 27개짜리 문서에서 550줄 가운데 379줄이 걸렸다).
    in_table = _table_line_ys(pdf_path)

    xs = defaultdict(list)                 # (레벨, 종류) -> [x0]
    level = None
    level_size = 0.0
    for l in lines:
        if l["text"] in repeated:
            continue
        if (l["page"], round(l["x0"], 1), round(l["pt"], 1)) in in_table:
            continue
        t = l["text"].strip()
        if t.startswith("<") and ">" in t:             # 표 제목
            continue
        if re.fullmatch(r"-\s*\d+\s*-", t):            # 쪽번호
            continue
        # 한 글자짜리 줄은 본문의 이어지는 줄이 아니다. 참고1 표처럼 글자를
        # 세로로 세워 놓은 자리가 그렇게 잡혀 열을 어지럽힌다.
        if len(l["text"].strip()) <= 1 and l["text"][:1] not in LEVEL_OF:
            continue
        head = l["text"][:1]
        if head in LEVEL_OF:
            level = LEVEL_OF[head]
            level_size = l["pt"]
            xs[(level, "글머리")].append(l)
        elif _CHAPTER_TITLE.match(l["text"]):
            # 절 제목("4. 인공위성 제작"). 단일 섹션 양식에서는 본문과 같은
            # 크기로 찍혀 크기로는 걸러지지 않고, 왼쪽 끝에서 시작하므로 앞
            # 계층의 이어지는 줄로 묶여 열을 어지럽힌다. 실제로 어느 양식에서
            # 12개 중 10개가 이것이었다 — 하마터면 결함으로 셀 뻔했다.
            level = None
        elif level is not None and abs(l["pt"] - level_size) < 0.6:
            # 글자 크기가 다르면 그 계층의 이어지는 줄이 아니다. 절 제목처럼
            # 크게 찍히는 줄이 앞 계층의 이어지는 줄로 묶여 열을 어지럽힌다.
            xs[(level, "이어지는 줄")].append(l)

    out = []
    for (lvl, kind), items in sorted(xs.items()):
        # 표본이 서넛뿐이면 최빈값이 열을 대표하지 못한다.
        if len(items) < 4:
            continue
        mode = Counter(round(i["x0"] * 2) / 2 for i in items).most_common(1)[0][0]
        off = [i for i in items if abs(i["x0"] - mode) > tol]
        out.append({"level": lvl, "kind": kind, "column": mode,
                    "lines": len(items), "off": len(off),
                    "examples": [{"page": i["page"], "x0": round(i["x0"], 1),
                                  "text": i["text"][:34]} for i in off[:3]]})
    return out


def page_orphans(pdf_path):
    """쪽 끝에 홀로 남은 제목을 찾는다.

    두 가지를 본다.

      * 쪽의 **마지막 줄이 대제목**인 경우. 제목만 남고 내용은 다음 쪽으로
        넘어가 쪽이 어정쩡하게 끝난다.
      * **표 제목 아래에 표가 없는** 경우. 제목은 이 쪽에 남고 표만 다음
        쪽으로 넘어간 것이다.

    둘 다 쪽 나눔이 정해진 뒤에야 알 수 있어 렌더 결과에서만 잴 수 있다.
    """
    import fitz
    out = []
    with fitz.open(pdf_path) as doc:
        for pno, page in enumerate(doc, 1):
            lines = [("".join(sp["text"] for sp in l["spans"]).strip(), l["bbox"][1])
                     for b in page.get_text("dict")["blocks"] for l in b.get("lines", [])
                     if "".join(sp["text"] for sp in l["spans"]).strip()]
            if not lines:
                continue
            lines.sort(key=lambda r: r[1])
            rules = [d["rect"] for d in page.get_drawings()
                     if d["rect"].height < 3 and d["rect"].width > MIN_RULE_PT]
            figs = [i["bbox"] for i in page.get_image_info()
                    if i["bbox"][2] - i["bbox"][0] > MIN_FIGURE_PT]

            last = lines[-1][0]
            if last[:1] in "□■▪◼":
                out.append({"page": pno, "kind": "대제목", "text": last[:44]})

            for text, y in lines:
                if not (text.startswith("<") and text.endswith(">")):
                    continue
                below = ([r for r in rules if r.y0 > y]
                         + [b for b in figs if b[1] > y])
                if not below:
                    out.append({"page": pno, "kind": "표·그림 제목", "text": text[:44]})
    return out


def measure(pdf_path):
    lines = read_lines(pdf_path)
    right = column_right(lines)
    free = unstretched(lines, right)
    return {
        "pdf": os.path.basename(pdf_path),
        "lines": len(lines),
        "column_right_pt": round(right, 1),
        "column_right_hwpunit": round(right * 100),
        "glyph": fit_glyph(free),
        "widows": widows(lines, right),
        "page_tops": page_tops(pdf_path),
        "page_visuals": page_visuals(pdf_path),
        "page_orphans": page_orphans(pdf_path),
        "page_fill": page_fill(pdf_path),
        "columns": column_alignment(pdf_path),
    }


def main():
    ap = argparse.ArgumentParser(description="렌더된 PDF에서 조판 실측값 뽑기")
    ap.add_argument("pdf")
    ap.add_argument("--json", default=None, help="결과를 JSON 으로 저장")
    args = ap.parse_args()

    m = measure(args.pdf)
    print("줄 %d개 · 본문 오른쪽 끝 %.1fpt (%d HWPUNIT)"
          % (m["lines"], m["column_right_pt"], m["column_right_hwpunit"]))
    if m["glyph"]:
        g = m["glyph"]
        print("글자 폭 실측 : 영문 %.2f · 공백 %.2f  (표본 %d줄, 평균 오차 %.3fpt)"
              % (g["latin"], g["space"], g["samples"], g["avg_err_pt"]))
    else:
        print("글자 폭 실측 : 표본이 모자랍니다")
    tops = [t for t in m.get("page_tops", []) if t["blank_top"]]
    print("빈 줄로 시작하는 쪽 %d개" % len(tops))
    for t in tops:
        print("   %d쪽 (기준+%.1f)  %s" % (t["page"], t["gap"], t["text"][:44]))
    bare = [v for v in m.get("page_visuals", []) if not v["has_visual"]]
    print("그림도 표도 없는 쪽 %d개" % len(bare))
    for v in bare:
        print("   %d쪽  %s" % (v["page"], v["first_text"]))
    cols = m.get("columns", [])
    off = sum(c["off"] for c in cols)
    print("열에서 벗어난 줄 %d개 / %d개" % (off, sum(c["lines"] for c in cols)))
    for c in cols:
        if c["off"]:
            print("   %d단계 %s: %d개 (열 %.1f)" % (c["level"], c["kind"], c["off"], c["column"]))
            for e in c["examples"]:
                print("      %d쪽 x=%.1f %s" % (e["page"], e["x0"], e["text"]))

    low = [f for f in m.get("page_fill", [])
           if f["fill"] < LOW_FILL_RATIO and f["page"] != 1]
    thin = [f for f in low if not f.get("chapter_end")]
    ends = [f for f in low if f.get("chapter_end")]
    print("%.0f%% 미만만 찬 쪽 %d개" % (LOW_FILL_RATIO * 100, len(thin)))
    for f in thin:
        print("   %d쪽 %3.0f%% (아래 %.0fpt 빔)" % (f["page"], f["fill"] * 100, f["free"]))
    if ends:
        # 절이 끝나는 쪽은 덜 차는 것이 정상이다(AGENTS.md 10-3). 세되 가른다.
        print("   (절이 끝나는 쪽 %d개는 뺐습니다: %s)"
              % (len(ends), ", ".join("%d쪽 %.0f%%" % (f["page"], f["fill"] * 100)
                                      for f in ends)))
    orph = m.get("page_orphans", [])
    print("쪽 끝에 홀로 남은 제목 %d개" % len(orph))
    for o in orph:
        print("   %d쪽 [%s] %s" % (o["page"], o["kind"], o["text"]))
    print("짧은 마지막 줄 %d개" % len(m["widows"]))
    for w in m["widows"]:
        print("   %d쪽 %-8s %4.1fpt  ← %s" % (w["page"], w["tail"], w["tail_w"], w["prev"][:44]))

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False, indent=1)
        print("\n저장:", args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
