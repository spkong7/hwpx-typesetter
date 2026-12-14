# -*- coding: utf-8 -*-
"""시험이 쓸 양식을 **이름이 아니라 성질로** 고른다.

양식은 쓰는 사람이 등록하는 것이라 이름을 박아 둘 수 없다. 대신 "절마다
표제부를 다는 양식"처럼 그 시험이 필요로 하는 **성질**로 찾는다. 맞는
양식이 없으면 그 시험은 건너뛴다 — 양식이 없는 것은 결함이 아니다.
"""
import glob
import os
import re
import zipfile

TEMPLATES = "templates"


def _sections(path):
    with zipfile.ZipFile(path) as z:
        return [n for n in z.namelist()
                if re.match(r"Contents/section\d+\.xml$", n)]


def _has(path, needle):
    with zipfile.ZipFile(path) as z:
        return any(needle in z.read(n).decode("utf-8", "ignore")
                   for n in z.namelist() if n.endswith(".xml"))


def forms():
    return sorted(glob.glob(os.path.join(TEMPLATES, "*.hwpx")))


def cover_form():
    """표지 + 본문 + 참고1 로 짜인 양식. 절마다 표제부를 답니다.

    없으면 **없는 경로**를 돌려준다. 시험들이 ``os.path.exists`` 로 걸러
    건너뛰도록 짜여 있어, ``None`` 보다 이쪽이 안전하다.
    """
    for p in forms():
        if len(_sections(p)) >= 3 or "full" in os.path.basename(p).lower():
            return p
    return os.path.join(TEMPLATES, "_표지형_양식이_없음.hwpx")


def bullet_form():
    """글머리표를 양식이 자동으로 붙이는 양식(header.xml 의 <hh:bullet>)."""
    for p in forms():
        if _has(p, "<hh:bullet"):
            return p
    return os.path.join(TEMPLATES, "_글머리표_양식이_없음.hwpx")


def any_form():
    후보 = forms()
    return 후보[0] if 후보 else None
