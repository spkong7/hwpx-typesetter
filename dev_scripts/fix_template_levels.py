#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""양식에 빠진 계층 예시행을 채워 넣는 수리 도구

`python -m core.template_registry verify` 가 이런 식으로 걸릴 때 씁니다.

    [경고] 계층 4단계 예시행   2/4 검출 · 미검출: 소항목(-), 세부항목(*)
    [실패] 접두문자 공백 제거   3개 문단이 공백으로 시작
    [실패] 불릿 run 분리      미분리: level2, level3

빌더는 양식 본문의 예시행에서 서식 번호를 읽어냅니다(`_detect_style_profile`).
예시행이 없는 레벨은 읽어낼 것이 없어 내장 기본값으로 대체되고, 그 레벨만
열이 어긋납니다. 이 도구는 두 가지를 고칩니다.

  1. **빠진 레벨의 예시행 추가** — 대제목 문단서식을 복제해 새 서식을 만들고,
     그 서식을 쓰는 예시행을 본문에 넣습니다.
  2. **문단서식 독점화** — 어떤 레벨이 문서 기본 서식(paraPr 0)이나 다른
     레벨과 같은 서식을 쓰고 있으면 전용 서식을 따로 만들어 떼어 냅니다.
     빌더는 레벨의 문단서식에 여백을 직접 써 넣기 때문에, 서식을 공유하면
     제목이나 다른 레벨까지 같이 밀립니다.

    python dev_scripts/fix_template_levels.py "요청템플릿/새양식.hwpx"
    python dev_scripts/fix_template_levels.py "요청템플릿/새양식.hwpx" --out "고친양식.hwpx"

고친 뒤에는 반드시 다시 검증하십시오.

    python -m core.template_registry verify "새양식"
"""

import os
import sys
import copy
import shutil
import zipfile
import argparse
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.unified_hwpx_builder import UnifiedHwpxBuilder, HP_NS, HH_NS

# 새로 넣을 예시행. 선행 공백 수는 빌더의 parse_data 가 쓰는 값과 맞춘다.
SAMPLE_TEXT = {
    "level0": "□ ",
    "level1": "  ㅇ ",
    "level2": "   - ",
    "level3": "     * ",
}
LEVEL_ORDER = ("level0", "level1", "level2", "level3")
LEVEL_NAMES = {"level0": "대제목(□)", "level1": "중항목(ㅇ)",
               "level2": "소항목(-)", "level3": "세부항목(*)"}

# 세부항목(*)은 본문보다 한 단계 작게 쓴다. 여러 양식이 모두
# 대제목~소항목 15pt, 세부항목 13pt 로 되어 있어 그 관례를 따른다.
# 단위는 HWPUNIT(1pt = 100). None 이면 본문과 같은 크기를 쓴다.
LEVEL_HEIGHT = {"level3": 1300}

# 양식이 말해 주지 않을 때 쓰는 기본 들여쓰기 칸수(빌더와 같은 값).
DEFAULT_LEADING = {"level0": 0, "level1": 1, "level2": 3, "level3": 5}


def read_parts(path):
    with zipfile.ZipFile(path, "r") as zf:
        return [(i.filename, i.compress_type, zf.read(i.filename)) for i in zf.infolist()]


def write_parts(path, parts):
    """mimetype 을 첫 항목·무압축으로 유지해야 아래한글이 파일을 연다."""
    parts = sorted(parts, key=lambda p: 0 if p[0] == "mimetype" else 1)
    with zipfile.ZipFile(path, "w") as zf:
        for name, ctype, data in parts:
            ct = zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED
            zf.writestr(name, data, compress_type=ct)


def body_section_name(names):
    secs = sorted(n for n in names if n.startswith("Contents/section"))
    return "Contents/section1.xml" if len(secs) >= 3 else "Contents/section0.xml"


def next_para_pr_id(hdr_root):
    ids = [int(pp.attrib["id"]) for pp in hdr_root.findall(".//{%s}paraPr" % HH_NS)
           if pp.attrib.get("id", "").isdigit()]
    return max(ids) + 1 if ids else 0


def clone_para_pr(hdr_root, base_id, new_id):
    """문단서식 하나를 복제해 새 번호로 등록한다."""
    props = hdr_root.find(".//{%s}paraProperties" % HH_NS)
    base = None
    for pp in hdr_root.findall(".//{%s}paraPr" % HH_NS):
        if pp.attrib.get("id") == str(base_id):
            base = pp
            break
    if base is None or props is None:
        raise ValueError("복제할 문단서식(paraPr %s)을 찾을 수 없습니다" % base_id)
    new = copy.deepcopy(base)
    new.set("id", str(new_id))
    props.append(new)
    props.set("itemCnt", str(len(props.findall("{%s}paraPr" % HH_NS))))
    return new


def ensure_char_pr(hdr_root, base_id, height):
    """주어진 크기의 글자서식을 확보한다.

    기준 서식과 크기만 다른 서식이 이미 있으면 그것을 쓰고, 없을 때만 새로
    만든다. 실행할 때마다 서식이 늘어나지 않게 하기 위해서다.
    """
    props = hdr_root.find(".//{%s}charProperties" % HH_NS)
    base = None
    for cp in hdr_root.findall(".//{%s}charPr" % HH_NS):
        if cp.attrib.get("id") == str(base_id):
            base = cp
            break
    if base is None or props is None:
        return str(base_id), None
    if base.attrib.get("height") == str(height):
        return str(base_id), None

    # 크기만 바꾼 사본을 만들어 두고, 같은 모양이 이미 있는지 비교한다.
    wanted = copy.deepcopy(base)
    wanted.set("height", str(height))

    def shape(el):
        e = copy.deepcopy(el)
        e.attrib.pop("id", None)
        return ET.tostring(e, encoding="unicode")

    target = shape(wanted)
    for cp in props.findall("{%s}charPr" % HH_NS):
        if shape(cp) == target:
            return cp.attrib.get("id"), None

    ids = [int(cp.attrib["id"]) for cp in props.findall("{%s}charPr" % HH_NS)
           if cp.attrib.get("id", "").isdigit()]
    new_id = max(ids) + 1 if ids else 0
    wanted.set("id", str(new_id))
    props.append(wanted)
    props.set("itemCnt", str(len(props.findall("{%s}charPr" % HH_NS))))
    return str(new_id), new_id


def make_paragraph(para_pr_id, char_pr_id, text):
    p = ET.Element("{%s}p" % HP_NS)
    p.set("id", "0")
    p.set("paraPrIDRef", str(para_pr_id))
    p.set("styleIDRef", "0")
    p.set("pageBreak", "0")
    p.set("columnBreak", "0")
    p.set("merged", "0")
    run = ET.SubElement(p, "{%s}run" % HP_NS)
    run.set("charPrIDRef", str(char_pr_id))
    ET.SubElement(run, "{%s}t" % HP_NS).text = text
    return p


HC_NS = "http://www.hancom.co.kr/hwpml/2011/core"
HANGUL_BULLETS = ("□", "■", "▪", "◼", "ㅇ", "o", "O", "○", "◯", "●")


def set_level_margin(hdr_root, para_id, char_id, leading, bullet):
    """복제한 문단서식에 그 레벨의 여백을 실제로 써 넣는다.

    복제만 하고 값을 그대로 두면 원본과 **완전히 같은 서식**이 된다. 그러면
    아래한글이 다음 저장 때 두 서식을 하나로 합쳐 버리고, 애써 만든 전용
    서식이 사라진다(단일형 양식 B에서 실제로 소항목 서식이 대제목
    서식으로 병합되어 검증이 깨졌다). 값을 달리 해 두면 합쳐지지 않는다.
    """
    heights = {cp.attrib.get("id"): int(cp.attrib.get("height", "1500"))
               for cp in hdr_root.findall("{%s}charPr" % HH_NS)
               if cp.attrib.get("height", "").isdigit()}
    if not heights:
        heights = {cp.attrib.get("id"): int(cp.attrib.get("height", "1500"))
                   for cp in hdr_root.findall(".//{%s}charPr" % HH_NS)
                   if cp.attrib.get("height", "").isdigit()}
    em = heights.get(str(char_id), 1500)
    f = UnifiedHwpxBuilder.SPACING_FACTOR
    glyph = em if bullet in HANGUL_BULLETS else em / 2.0
    left = round(leading * (em / 2.0) * f)
    total = round((leading * (em / 2.0) + glyph + em / 2.0) * f)
    intent = -(total - left)

    for pp in hdr_root.findall(".//{%s}paraPr" % HH_NS):
        if pp.attrib.get("id") != str(para_id):
            continue
        for case in pp.findall(".//{%s}case" % HP_NS):
            for m in case.findall("{%s}margin" % HH_NS):
                for el in m.findall("{%s}left" % HC_NS):
                    el.set("value", str(left))
                for el in m.findall("{%s}intent" % HC_NS):
                    el.set("value", str(intent))
        return left, intent
    return None


def is_sample_row(text, lvl):
    """이 문단이 해당 레벨의 예시행인가 — 검출기와 같은 기준으로 본다."""
    s = text.strip()
    if not s or (len(s) > 1 and s[1] not in " \t"):
        return False
    return UnifiedHwpxBuilder._LEVEL_SYMBOLS.get(s[0]) == lvl


def set_leading(body_root, lvl, spaces):
    """해당 레벨 예시행들의 선행 공백 수를 지정한 값으로 맞춘다.

    빌더는 예시행의 선행 공백 개수로 그 레벨의 들여쓰기를 정한다. 따라서
    칸 위치를 바꾸는 일은 곧 이 공백 수를 바꾸는 일이다.
    """
    changed = 0
    for p in body_root.findall(".//{%s}p" % HP_NS):
        texts = p.findall(".//{%s}t" % HP_NS)
        if not texts:
            continue
        full = "".join(t.text or "" for t in texts)
        if not is_sample_row(full, lvl):
            continue
        first = texts[0]
        cur = first.text or ""
        stripped = cur.lstrip(" ")
        if not stripped:            # 첫 조각이 공백뿐이면 손대지 않는다
            continue
        want = " " * spaces + stripped
        if want != cur:
            first.text = want
            changed += 1
    return changed


def parse_indent(spec):
    """'0,1,3,5' 또는 'level1=1' 형태를 레벨별 칸수로 바꾼다."""
    out = {}
    parts = [s.strip() for s in spec.split(",") if s.strip()]
    if all("=" not in s for s in parts):
        if len(parts) != 4:
            raise ValueError("칸수는 4개(대제목,중항목,소항목,세부항목)를 쉼표로 주십시오: 0,1,3,5")
        for lvl, v in zip(LEVEL_ORDER, parts):
            out[lvl] = int(v)
        return out
    for s in parts:
        k, v = s.split("=", 1)
        k = k.strip()
        if k not in LEVEL_ORDER:
            raise ValueError("레벨 이름이 잘못되었습니다: %s (level0~level3)" % k)
        out[k] = int(v.strip())
    return out


def fix(path, out_path=None, dry_run=False, indent=None):
    out_path = out_path or path
    parts = read_parts(path)
    by_name = {n: d for n, _, d in parts}
    body_name = body_section_name(by_name)

    for ns, uri in (("hp", HP_NS), ("hh", HH_NS),
                    ("hs", "http://www.hancom.co.kr/hwpml/2011/section"),
                    ("hc", "http://www.hancom.co.kr/hwpml/2011/core")):
        ET.register_namespace(ns, uri)

    hdr_root = ET.fromstring(by_name["Contents/header.xml"])
    body_root = ET.fromstring(by_name[body_name])

    detected = UnifiedHwpxBuilder._detect_style_profile(body_root)
    if "level0" not in detected:
        print("[!] 대제목(□) 예시행이 없어 기준 서식을 잡을 수 없습니다.")
        print("    양식 본문에 '□ ' 로 시작하는 줄을 하나 넣은 뒤 다시 실행하십시오.")
        return False

    print("[*] 현재 검출: " + ", ".join(
        "%s=paraPr%s/charPr%s" % (l, detected[l]["paraPr"], detected[l]["charPr"])
        for l in LEVEL_ORDER if l in detected))

    base_para = detected["level0"]["paraPr"]
    base_char = detected["level0"]["charPr"]
    next_id = next_para_pr_id(hdr_root)
    changes = []

    # ── 1. 문단서식을 독점하지 못하는 레벨을 떼어 낸다 ──────────────────────
    # 문서 기본 서식(0)이나 다른 레벨과 같은 서식을 쓰면, 빌더가 여백을 써 넣을 때
    # 제목이나 다른 레벨까지 함께 밀린다.
    used = [detected[l]["paraPr"] for l in LEVEL_ORDER if l in detected]
    for lvl in LEVEL_ORDER:
        if lvl not in detected:
            continue
        pid = detected[lvl]["paraPr"]
        shared = used.count(pid) > 1
        is_default = pid == "0"
        if not (shared or is_default):
            continue

        clone_para_pr(hdr_root, base_para, next_id)
        reason = "문서 기본 서식" if is_default else "다른 레벨과 공유"
        # 이 레벨의 예시행들을 새 서식으로 옮긴다.
        moved = 0
        for p in body_root.findall(".//{%s}p" % HP_NS):
            if p.attrib.get("paraPrIDRef") != pid:
                continue
            txt = "".join(t.text or "" for t in p.findall(".//{%s}t" % HP_NS)).strip()
            if txt and UnifiedHwpxBuilder._LEVEL_SYMBOLS.get(txt[0]) == lvl \
                    and (len(txt) == 1 or txt[1] in " \t"):
                p.set("paraPrIDRef", str(next_id))
                moved += 1
        changes.append("%s: 전용 문단서식 paraPr%d 신설 (%s, 예시행 %d줄 이동)"
                       % (LEVEL_NAMES[lvl], next_id, reason, moved))
        lead = (indent or {}).get(lvl, DEFAULT_LEADING[lvl])
        set_level_margin(hdr_root, next_id, detected[lvl]["charPr"], lead,
                         SAMPLE_TEXT[lvl].strip()[0])
        detected[lvl]["paraPr"] = str(next_id)
        used = [detected[l]["paraPr"] for l in LEVEL_ORDER if l in detected]
        next_id += 1

    # ── 2. 빠진 레벨의 예시행을 새로 넣는다 ────────────────────────────────
    missing = [l for l in LEVEL_ORDER if l not in detected]
    if missing:
        # 넣을 자리: 가장 깊은 기존 예시행 바로 뒤.
        parent, anchor_idx = None, None
        deepest = [l for l in LEVEL_ORDER if l in detected][-1]
        for par in body_root.iter():
            kids = list(par)
            for i, ch in enumerate(kids):
                if ch.tag != "{%s}p" % HP_NS:
                    continue
                txt = "".join(t.text or "" for t in ch.findall(".//{%s}t" % HP_NS)).strip()
                if txt and UnifiedHwpxBuilder._LEVEL_SYMBOLS.get(txt[0]) == deepest \
                        and (len(txt) == 1 or txt[1] in " \t"):
                    parent, anchor_idx = par, i
            if parent is not None:
                break
        if parent is None:
            print("[!] 예시행을 넣을 자리를 찾지 못했습니다.")
            return False

        char_for_new = detected.get("level1", {}).get("charPr", base_char)
        for offset, lvl in enumerate(missing):
            clone_para_pr(hdr_root, base_para, next_id)

            # 레벨마다 정해진 글자 크기가 있으면 그 크기의 글자서식을 쓴다.
            char_id, created = char_for_new, None
            note = ""
            if LEVEL_HEIGHT.get(lvl):
                char_id, created = ensure_char_pr(hdr_root, char_for_new, LEVEL_HEIGHT[lvl])
                note = " · %gpt %s" % (
                    LEVEL_HEIGHT[lvl] / 100.0,
                    "charPr%s 신설" % char_id if created is not None
                    else "기존 charPr%s 사용" % char_id)

            parent.insert(anchor_idx + 1 + offset,
                          make_paragraph(next_id, char_id, SAMPLE_TEXT[lvl]))
            lead = (indent or {}).get(lvl, DEFAULT_LEADING[lvl])
            set_level_margin(hdr_root, next_id, char_id, lead, SAMPLE_TEXT[lvl].strip()[0])
            changes.append("%s: 예시행 추가 + 전용 문단서식 paraPr%d 신설%s"
                           % (LEVEL_NAMES[lvl], next_id, note))
            next_id += 1

    # ── 3. 들여쓰기 칸수를 지정받았으면 예시행의 선행 공백을 맞춘다 ──────────
    # 양식이 스스로 모순된 값을 지시할 때(예: ㅇ 전각과 - 반각의 선행 공백이
    # 한 칸 차이라 첫 글자가 같은 열로 가는 경우) 사람이 정한 값을 넣는 통로다.
    if indent:
        for lvl in LEVEL_ORDER:
            if lvl not in indent:
                continue
            n = set_leading(body_root, lvl, indent[lvl])
            if n:
                changes.append("%s: 선행 공백 %d칸으로 조정 (예시행 %d줄)"
                               % (LEVEL_NAMES[lvl], indent[lvl], n))

    if not changes:
        print("[=] 고칠 것이 없습니다. 4단계 모두 전용 서식을 쓰고 있습니다.")
        return True

    for c in changes:
        print("    - " + c)

    if dry_run:
        print("[=] --dry-run 이므로 저장하지 않았습니다.")
        return True

    # 원본은 한 번만 백업한다. 두 번 실행해도 첫 원본이 덮이지 않도록.
    if out_path == path:
        backup = path + ".orig"
        if not os.path.exists(backup):
            shutil.copy2(path, backup)
            print("[*] 원본 백업: %s" % os.path.relpath(backup, os.getcwd()))

    by_name["Contents/header.xml"] = ET.tostring(hdr_root, encoding="UTF-8", xml_declaration=True)
    by_name[body_name] = ET.tostring(body_root, encoding="UTF-8", xml_declaration=True)
    write_parts(out_path, [(n, c, by_name[n]) for n, c, _ in parts])
    print("[+] 저장: %s" % os.path.relpath(out_path, os.getcwd()))

    # 고친 결과를 바로 다시 읽어 확인한다.
    with zipfile.ZipFile(out_path) as zf:
        again = UnifiedHwpxBuilder._detect_style_profile(
            ET.fromstring(zf.read(body_section_name(zf.namelist()))))
    print("[*] 재검출: %d/4 — " % len(again) + ", ".join(
        "%s=paraPr%s" % (l, again[l]["paraPr"]) for l in LEVEL_ORDER if l in again))
    return len(again) == 4


def main():
    ap = argparse.ArgumentParser(description="양식의 빠진 계층 예시행 채우기")
    ap.add_argument("path", help="고칠 양식 (.hwpx)")
    ap.add_argument("--out", default=None, help="따로 저장할 경로 (없으면 원본을 고침)")
    ap.add_argument("--dry-run", action="store_true", help="무엇이 바뀌는지만 보기")
    ap.add_argument("--indent", default=None,
                    help="들여쓰기 칸수를 지정 (예: 0,1,3,5 또는 level1=1)")
    args = ap.parse_args()

    if not os.path.exists(args.path):
        print("[!] 파일이 없습니다: %s" % args.path)
        return 1
    try:
        indent = parse_indent(args.indent) if args.indent else None
    except ValueError as e:
        print("[!] %s" % e)
        return 1
    return 0 if fix(args.path, args.out, args.dry_run, indent) else 1


if __name__ == "__main__":
    sys.exit(main())
