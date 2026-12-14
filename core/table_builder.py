#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""표(테이블)를 양식에서 떠서 원하는 크기로 다시 짓는다.

양식마다 서식 번호가 다르고, 사용자가 아래한글에서 저장하면 그 번호가
재배치된다. 그래서 번호를 코드에 적어 두지 않고 **글꼴 이름·크기·굵기·정렬**
로 찾는다(AGENTS.md 8장). 표의 생김새(테두리·음영·여백)는 양식에 들어 있는
표를 **본으로 떠서** 그대로 물려받는다. 새로 그리지 않는다.

서식 규칙은 docs/표_서식_규칙.md 에 있다. 요약하면

  * 표 제목 : 한양중고딕 13pt, 가운데, 표 바로 위
  * 열제목(첫 행) : 맑은 고딕 12pt 굵게·가운데·음영
  * 행제목(첫 열) : 맑은 고딕 12pt 굵게·가운데
  * 그 밖의 셀 : 맑은 고딕 12pt 보통·왼쪽, 줄간격 100%
"""

import re
import copy
import xml.etree.ElementTree as ET

HP_NS = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HH_NS = "http://www.hancom.co.kr/hwpml/2011/head"
HC_NS = "http://www.hancom.co.kr/hwpml/2011/core"


# -- 서식 찾기 -------------------------------------------------------
def hangul_fonts(hdr):
    """한글 글꼴 목록 {번호: 이름}."""
    src = ET.tostring(hdr, encoding="unicode")
    m = re.search(r'lang="HANGUL"[^>]*>(.*?)</hh:fontface>', src, re.S)
    out = {}
    if m:
        for f in re.finditer(r'<hh:font id="(\d+)" face="([^"]*)"', m.group(1)):
            out[f.group(1)] = f.group(2)
    return out


def find_char_pr(hdr, face, height, bold=None, color="#000000"):
    """글꼴 이름·크기·굵기·색으로 글자서식을 찾는다(없으면 None)."""
    fonts = hangul_fonts(hdr)
    for cp in hdr.findall(f".//{{{HH_NS}}}charPr"):
        if cp.attrib.get("height") != str(height):
            continue
        if color and cp.attrib.get("textColor") != color:
            continue
        ref = cp.find(f"{{{HH_NS}}}fontRef")
        if ref is None or fonts.get(ref.attrib.get("hangul", "")) != face:
            continue
        if bold is not None and (cp.find(f"{{{HH_NS}}}bold") is not None) != bold:
            continue
        return cp.attrib["id"]
    return None


def clone_char_pr(hdr, base_id, face=None, height=None, bold=None):
    """글자서식을 복제해 글꼴·크기·굵기만 바꾼 새 서식을 만든다.

    양식에 표 서식이 없을 때 쓴다. 없다고 그만두면 표를 아예 못 넣으므로,
    양식의 본문 서식을 바탕으로 규칙에 맞는 것을 지어 낸다.
    """
    props = hdr.find(f".//{{{HH_NS}}}charProperties")
    base = next((c for c in hdr.findall(f".//{{{HH_NS}}}charPr")
                 if c.attrib.get("id") == str(base_id)), None)
    if base is None or props is None:
        return None
    new_id = max((int(c.attrib["id"]) for c in hdr.findall(f".//{{{HH_NS}}}charPr")
                  if c.attrib.get("id", "").isdigit()), default=0) + 1
    cp = copy.deepcopy(base)
    cp.set("id", str(new_id))
    if height is not None:
        cp.set("height", str(height))
    if face is not None:
        want = next((fid for fid, name in hangul_fonts(hdr).items() if name == face), None)
        ref = cp.find(f"{{{HH_NS}}}fontRef")
        if want and ref is not None:
            for attr in ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user"):
                ref.set(attr, want)
    if bold is not None:
        el = cp.find(f"{{{HH_NS}}}bold")
        if bold and el is None:
            ET.SubElement(cp, f"{{{HH_NS}}}bold")
        elif not bold and el is not None:
            cp.remove(el)
    # 표 셀에서는 본문 자간을 물려받지 않는다. 칸 폭이 좁아 글자가 뭉개진다.
    sp = cp.find(f"{{{HH_NS}}}spacing")
    if sp is not None:
        for attr in list(sp.attrib):
            sp.set(attr, "0")
    props.append(cp)
    props.set("itemCnt", str(len(props.findall(f"{{{HH_NS}}}charPr"))))
    return str(new_id)


def clone_para_pr(hdr, base_id, line_spacing=100):
    """문단서식을 복제해 줄간격만 바꾼 새 서식을 만든다."""
    props = hdr.find(f".//{{{HH_NS}}}paraProperties")
    base = next((pp for pp in hdr.findall(f".//{{{HH_NS}}}paraPr")
                 if pp.attrib.get("id") == str(base_id)), None)
    if base is None or props is None:
        return str(base_id)
    new_id = max((int(pp.attrib["id"]) for pp in hdr.findall(f".//{{{HH_NS}}}paraPr")
                  if pp.attrib.get("id", "").isdigit()), default=0) + 1
    pp = copy.deepcopy(base)
    pp.set("id", str(new_id))
    for ls in pp.iter(f"{{{HH_NS}}}lineSpacing"):
        ls.set("type", "PERCENT")
        ls.set("value", str(line_spacing))
    props.append(pp)
    props.set("itemCnt", str(len(props.findall(f"{{{HH_NS}}}paraPr"))))
    return str(new_id)


def ensure_cell_para_pr(hdr, align, line_spacing=100):
    """표 셀에 쓸 문단서식(여백 0 · 줄간격 100%)을 확보한다."""
    base = next((pp for pp in hdr.findall(f".//{{{HH_NS}}}paraPr")
                 if (pp.find(f"{{{HH_NS}}}align") is not None
                     and pp.find(f"{{{HH_NS}}}align").attrib.get("horizontal") == align)),
                None)
    if base is None:
        base = hdr.find(f".//{{{HH_NS}}}paraPr")
    if base is None:
        return None
    new_id = clone_para_pr(hdr, base.attrib["id"], line_spacing)
    for pp in hdr.findall(f".//{{{HH_NS}}}paraPr"):
        if pp.attrib.get("id") != new_id:
            continue
        al = pp.find(f"{{{HH_NS}}}align")
        if al is None:
            al = ET.SubElement(pp, f"{{{HH_NS}}}align")
        al.set("horizontal", align)
        # 셀 안에서는 내어쓰기가 없어야 한다. 본문 서식을 물려받으면 첫 줄만
        # 들여써져 칸 안이 어긋난다.
        for m in pp.iter(f"{{{HH_NS}}}margin"):
            for tag in ("intent", "left", "right"):
                e = m.find(f"{{{HC_NS}}}{tag}")
                if e is not None:
                    e.set("value", "0")
        break
    return new_id


def detect_styles(hdr, fallback_char_pr=None):
    """표에 쓸 서식 묶음을 양식에서 찾는다. 없는 것은 만들어 채운다."""
    style = {
        "title": (find_char_pr(hdr, "한양중고딕", 1300, bold=True)
                  or find_char_pr(hdr, "한양중고딕", 1300)),
        "head": find_char_pr(hdr, "맑은 고딕", 1200, bold=True),
        "body": find_char_pr(hdr, "맑은 고딕", 1200, bold=False),
    }
    if fallback_char_pr is not None:
        made = []
        if style["title"] is None:
            style["title"] = clone_char_pr(hdr, fallback_char_pr, "한양중고딕", 1300, True)
            made.append("제목")
        if style["head"] is None:
            style["head"] = clone_char_pr(hdr, fallback_char_pr, "맑은 고딕", 1200, True)
            made.append("열제목")
        if style["body"] is None:
            style["body"] = clone_char_pr(hdr, fallback_char_pr, "맑은 고딕", 1200, False)
            made.append("내용")
        if made:
            print("[*] 표 서식을 양식에서 찾지 못해 새로 만듭니다: " + ", ".join(made))
    style["center"] = ensure_cell_para_pr(hdr, "CENTER", 100)
    style["left"] = ensure_cell_para_pr(hdr, "LEFT", 100)
    # 본문 칸은 양쪽 정렬로 둔다. 왼쪽 정렬은 칸마다 오른쪽 끝이 들쭉날쭉해
    # 표가 성글어 보인다(AGENTS.md 10-9).
    style["justify"] = ensure_cell_para_pr(hdr, "JUSTIFY", 100)
    return style


# -- 표 짓기 ---------------------------------------------------------
def _visible_border_count(hdr, fill_id):
    """그 테두리서식이 실제로 그리는 선의 개수(0~4)."""
    for bf in hdr.findall(f".//{{{HH_NS}}}borderFill"):
        if bf.attrib.get("id") != str(fill_id):
            continue
        n = 0
        for side in ("leftBorder", "rightBorder", "topBorder", "bottomBorder"):
            el = bf.find(f"{{{HH_NS}}}{side}")
            if el is not None and el.attrib.get("type", "NONE") != "NONE":
                n += 1
        return n
    return 0


def _table_score(hdr, tbl):
    """자료를 담는 표다운 정도를 매긴다. 높을수록 본으로 삼기 좋다.

    열 수만 보고 고르면 **절 번호 상자**(1행 3열)가 뽑힌다. 실제로 그랬고,
    그 상자의 테두리서식은 네 변이 모두 NONE 이라 표에 선이 하나도 그려지지
    않았다. 게다가 번호가 든 칸만 어두워서 그 칸의 글자가 묻혔다.
    행이 둘 이상이고 테두리가 실제로 보이는 것을 우선한다.
    """
    rows = tbl.findall(f"{{{HP_NS}}}tr")
    if len(rows) < 2:
        return None                       # 한 줄짜리는 상자이지 표가 아니다
    cols = max((len(r.findall(f"{{{HP_NS}}}tc")) for r in rows), default=0)
    if cols < 2:
        return None
    fills = [tc.attrib.get("borderFillIDRef")
             for r in rows for tc in r.findall(f"{{{HP_NS}}}tc")]
    body = fills[cols:] or fills          # 첫 행을 뺀 나머지가 내용 칸
    borders = min(_visible_border_count(hdr, f) for f in body) if body else 0
    head_differs = bool(fills[:cols]) and set(fills[:cols]) != set(body)
    return (borders, head_differs, cols, len(rows))


def find_prototype(hdr, *roots):
    """양식에서 자료를 담는 표를 골라 본으로 삼는다."""
    best, best_score = None, None
    for root in roots:
        if root is None:
            continue
        for tbl in root.iter(f"{{{HP_NS}}}tbl"):
            score = _table_score(hdr, tbl)
            if score is None or score[0] == 0:      # 선이 하나도 없으면 표가 아니다
                continue
            if best_score is None or score > best_score:
                best, best_score = tbl, score
    return best


# 양식에 쓸 만한 표가 없을 때 본을 빌려 올 곳. 앞의 것부터 찾는다.
DONOR_TEMPLATES = ()        # 비워 두면 등록된 양식을 차례로 뒤진다


def borrow_prototype(dst_hdr, templates_dir="templates", donors=DONOR_TEMPLATES):
    """다른 등록 양식에서 표 본을 빌려 오고, 테두리서식도 함께 옮긴다.

    표 본에 붙은 `borderFillIDRef` 는 **그 양식의 머리글 번호**다. 표만
    복제해 오면 이쪽 문서의 엉뚱한 테두리서식을 가리키게 되므로, 쓰이는
    테두리서식을 이쪽 머리글에 옮겨 심고 번호를 다시 매긴다.
    """
    import glob
    import os
    import zipfile

    if not donors:
        # 빌려 올 곳을 이름으로 박아 두지 않는다. 등록된 양식을 차례로 뒤져
        # 쓸 만한 표를 가진 첫 양식에서 빌려 온다.
        donors = [os.path.basename(p)
                  for p in sorted(glob.glob(os.path.join(templates_dir, "*.hwpx")))]
    fills = dst_hdr.find(f".//{{{HH_NS}}}borderFills")
    if fills is None:
        return None
    used = {int(bf.attrib["id"]) for bf in fills.findall(f"{{{HH_NS}}}borderFill")
            if bf.attrib.get("id", "").isdigit()}
    next_id = max(used, default=0) + 1

    for name in donors:
        path = os.path.join(templates_dir, name)
        if not os.path.exists(path):
            continue
        with zipfile.ZipFile(path) as z:
            src_hdr = ET.fromstring(z.read("Contents/header.xml"))
            roots = [ET.fromstring(z.read(n)) for n in sorted(z.namelist())
                     if re.match(r"Contents/section\d+\.xml$", n)]
        proto = find_prototype(src_hdr, *roots)
        if proto is None:
            continue

        proto = copy.deepcopy(proto)
        mapping = {}
        for tc in proto.iter(f"{{{HP_NS}}}tc"):
            ref = tc.attrib.get("borderFillIDRef")
            if ref is None:
                continue
            if ref not in mapping:
                src_bf = next((b for b in src_hdr.findall(f".//{{{HH_NS}}}borderFill")
                               if b.attrib.get("id") == ref), None)
                if src_bf is None:
                    continue
                new_bf = copy.deepcopy(src_bf)
                new_bf.set("id", str(next_id))
                fills.append(new_bf)
                mapping[ref] = str(next_id)
                next_id += 1
            tc.set("borderFillIDRef", mapping[ref])
        fills.set("itemCnt", str(len(fills.findall(f"{{{HH_NS}}}borderFill"))))
        print("[*] 양식에 쓸 만한 표가 없어 %s 의 표를 본으로 빌려 옵니다" % name)
        return proto
    return None


def _display_len(s):
    """칸 폭을 가늠하기 위한 글자 수. 한글·한자는 두 칸으로 센다."""
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s or "")


def _longest_word(s):
    """칸에서 가장 긴 **낱말**의 길이. 띄어쓸 수 없는 덩어리를 뜻한다."""
    return max((_display_len(w) for w in (s or "").split()), default=1)


def column_widths(rows, total, em=1200, cell_margin=1020):
    """열 내용의 길이에 맞춰 칸 폭을 나눈다.

    똑같이 나누면 '구분' 같은 짧은 열이 남아돌고 설명 열이 좁아 여러 줄이
    된다. 열마다 **가장 긴 칸이 한 줄에 들어갈 폭**을 먼저 구한 뒤,

      * 그만한 폭을 줘도 자기 몫보다 적게 쓰는 열은 그 폭을 그대로 주고,
      * 남은 폭은 아직 모자란 열들이 나눠 갖는다.

    짧은 열은 필요한 만큼만 쓰고 설명 열이 나머지를 다 가져간다. 어느 열도
    자기 몫(전체/열수)보다 억울하게 좁아지지 않는다.
    """
    ncol = max(len(r) for r in rows)
    need = []
    for c in range(ncol):
        longest = max((_display_len(r[c]) for r in rows if c < len(r)), default=1)
        need.append(longest * em / 2 + cell_margin)
    bottom = []                              # 열마다 가장 긴 낱말이 들어갈 폭
    for c in range(ncol):
        word = max((_longest_word(r[c]) for r in rows if c < len(r)), default=1)
        bottom.append(word * em / 2 + cell_margin)

    out = [None] * ncol
    left, rest = float(total), list(range(ncol))
    while rest:
        fair = left / len(rest)
        small = [c for c in rest if need[c] <= fair]
        if not small:
            # 남은 열이 모두 모자라다. 여기서 필요량에만 비례해 나누면
            # 유난히 긴 열 하나가 폭을 독차지하고, 나머지가 **낱말 가운데에서
            # 갈릴** 만큼 좁아진다(강의계획서의 '오리엔테이 / 션:', '조 편 / 성').
            # 먼저 **어느 열도 제 가장 긴 낱말보다 좁아지지 않게** 바닥을 깔고,
            # 남은 폭만 필요량에 비례해 얹는다. 바닥은 재서 정하는 값이 아니라
            # 내용이 정하는 값이다.
            floor = {c: min(need[c], bottom[c]) for c in rest}
            if sum(floor.values()) >= left:   # 바닥조차 다 못 깔면 바닥 비율로
                share = sum(floor.values())
                for c in rest:
                    out[c] = left * floor[c] / share
                break
            남은폭 = left - sum(floor.values())
            share = sum(need[c] for c in rest)
            for c in rest:
                out[c] = floor[c] + 남은폭 * need[c] / share
            break
        for c in small:
            out[c] = need[c]
            left -= need[c]
            rest.remove(c)
        if not rest:                        # 모든 열이 한 줄에 들어간다
            # 남는 폭은 필요량에 비례해 고루 얹는다. 한 열에 몰아주면 숫자표
            # 처럼 열마다 필요량이 비슷한 표에서 한 칸만 휑하게 넓어진다.
            share = sum(need)
            for c in range(ncol):
                out[c] += left * need[c] / share
            break

    w = [int(round(x)) for x in out]
    w[-1] = total - sum(w[:-1])              # 반올림 오차는 마지막 열이 흡수
    return w


def make_table(proto, style, rows, total_width=None, bullet_col=None,
               em=1200, cell_margin=1020):
    """본이 되는 표를 떠서 원하는 행·열로 다시 짓는다.

    rows 는 [[문자열, ...], ...] 이고 첫 행이 열제목이다. bullet_col 을 주면
    그 열의 내용 앞에 '·' 를 붙인다(docs/표_서식_규칙.md).

    em 과 cell_margin 은 칸 폭을 나눌 때 쓰는 어림값이다. 두 단으로 짠 글의
    한 단(22,560 HWPUNIT)처럼 좁은 자리에 넣을 때는 글자를 줄이고 칸 여백도
    함께 줄여야 한다. 12pt 어림 그대로 두면 다섯 열짜리 표에서 칸 여백만
    5,100 을 먹어 '참가 자'처럼 두 글자가 갈라진다.
    """
    tbl = copy.deepcopy(proto)
    src_rows = tbl.findall(f"{{{HP_NS}}}tr")
    head_proto = copy.deepcopy(src_rows[0])
    body_proto = copy.deepcopy(src_rows[1] if len(src_rows) > 1 else src_rows[0])
    for tr in src_rows:
        tbl.remove(tr)

    sz = tbl.find(f"{{{HP_NS}}}sz")
    if total_width is None:
        total_width = int(sz.attrib.get("width", "47622")) if sz is not None else 47622
    widths = column_widths(rows, total_width, em, cell_margin)
    ncol = len(widths)

    for r, row in enumerate(rows):
        tr = copy.deepcopy(head_proto if r == 0 else body_proto)
        cells = tr.findall(f"{{{HP_NS}}}tc")
        # 본이 되는 표보다 열이 많으면 마지막 칸을 복제해 늘리고, 적으면 지운다.
        while len(cells) < ncol:
            tr.append(copy.deepcopy(cells[-1]))
            cells = tr.findall(f"{{{HP_NS}}}tc")
        for extra in cells[ncol:]:
            tr.remove(extra)
        cells = tr.findall(f"{{{HP_NS}}}tc")

        for c, cell in enumerate(cells):
            # 머리행은 **제목 셀**로 표시한다. 표에 repeatHeader="1" 이
            # 붙어 있어도 제목 셀이 없으면 되풀이되지 않는다. 쪽을 넘어
            # 이어지는 표(10-9)에서 뒷쪽에 열 이름이 사라져, 어느 칸이
            # 무엇인지 알 수 없었다(강의계획서의 16주 표가 3쪽에 걸침).
            cell.set("header", "1" if r == 0 else "0")
            addr = cell.find(f"{{{HP_NS}}}cellAddr")
            if addr is not None:
                addr.set("colAddr", str(c))
                addr.set("rowAddr", str(r))
            span = cell.find(f"{{{HP_NS}}}cellSpan")
            if span is not None:
                span.set("colSpan", "1")
                span.set("rowSpan", "1")
            csz = cell.find(f"{{{HP_NS}}}cellSz")
            if csz is not None:
                csz.set("width", str(widths[c]))
            sub = cell.find(f"{{{HP_NS}}}subList")
            if sub is None:
                continue
            for p in sub.findall(f"{{{HP_NS}}}p"):
                sub.remove(p)
            txt = row[c] if c < len(row) else ""
            # 열제목(첫 행)과 행제목(첫 열)만 굵게·가운데.
            # 나머지 칸은 양쪽 정렬이다 — 오른쪽 끝이 맞아 표가 단정해진다.
            if r == 0 or c == 0:
                char_pr, para_pr = style["head"], style["center"]
            else:
                char_pr, para_pr = style["body"], style.get("justify", style["left"])
                if bullet_col is not None and c == bullet_col and txt:
                    txt = "· " + txt
            p = ET.SubElement(sub, f"{{{HP_NS}}}p")
            for k, v in (("id", "0"), ("paraPrIDRef", str(para_pr)), ("styleIDRef", "0"),
                         ("pageBreak", "0"), ("columnBreak", "0"), ("merged", "0")):
                p.set(k, v)
            run = ET.SubElement(p, f"{{{HP_NS}}}run")
            run.set("charPrIDRef", str(char_pr))
            ET.SubElement(run, f"{{{HP_NS}}}t").text = txt
        tbl.append(tr)

    tbl.set("rowCnt", str(len(rows)))
    tbl.set("colCnt", str(ncol))
    # 표를 **글자처럼 취급하지 않는다**(treatAsChar=0). 글자로 두면 쪽을 넘길 수
    # 없어, 남은 자리에 못 들어가는 표가 통째로 다음 쪽으로 뛴다. 그 바람에 앞
    # 쪽이 절반씩 비었다(2쪽이 그랬다). pageBreak="CELL" 은 이미 붙어 있었지만
    # 글자 취급이 그것을 무력화하고 있었다.
    tbl.set("pageBreak", "CELL")
    pos = tbl.find(f"{{{HP_NS}}}pos")
    if pos is not None:
        pos.set("treatAsChar", "0")
        pos.set("vertRelTo", "PARA")
        pos.set("horzRelTo", "COLUMN")
        pos.set("flowWithText", "1")
    if sz is not None:
        sz.set("width", str(total_width))
        sz.set("height", str(len(rows) * 2048))
    return tbl
