#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""HWPX를 아래한글로 열어 PDF로 뽑는다.

에이전트는 XML 값만 볼 수 있어서, 아래한글이 실제로 어떻게 그리는지는
사람이 화면을 봐 주어야만 알 수 있었다. 이 도구는 그 고리를 끊는다.
아래한글 자신에게 그리게 한 뒤 그 결과를 읽는다.

    python dev_scripts/hwp_render.py <문서.hwpx>
    python dev_scripts/hwp_render.py <문서.hwpx> --out 결과.pdf

처음 실행할 때 아래한글이 "외부 프로그램이 문서를 열려 합니다" 승인 창을
띄운다. 한 번 허용하면 그다음부터는 묻지 않는다.
"""

import os
import sys
import argparse

DEFAULT_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "output_docs", "_렌더")


def _hwp_pids():
    """지금 떠 있는 아래한글 프로세스 번호."""
    import subprocess
    r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Hwp.exe", "/FO", "CSV", "/NH"],
                       capture_output=True, text=True)
    pids = set()
    for line in r.stdout.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) > 1 and parts[1].isdigit():
            pids.add(int(parts[1]))
    return pids


def _kill(pids):
    import subprocess
    for pid in pids:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)


def to_pdf(src, out=None, visible=True, timeout_note=True):
    """HWPX를 PDF로 뽑는다.

    ★ 반드시 새 인스턴스를 띄운다(DispatchEx). Dispatch 는 이미 떠 있는
    아래한글에 붙는데, 앞선 변환이 남긴 인스턴스가 응답하지 않는 상태이면
    거기 붙어 그대로 멈춘다. 실제로 변환을 네 번 돌리자 멈춘 프로세스가
    네 개 쌓였다.

    ★ 창은 보이게 둔다. 숨기면 아래한글의 승인 창이 뜰 자리가 없어
    Open 이 영영 돌아오지 않는다.

    ★ 끝나면 이번에 생긴 프로세스를 반드시 정리한다. Quit 만으로는
    남는 경우가 있다.
    """
    import win32com.client as wc

    src = os.path.abspath(src)
    if not os.path.exists(src):
        raise IOError("파일이 없습니다: %s" % src)
    if out is None:
        os.makedirs(DEFAULT_DIR, exist_ok=True)
        out = os.path.join(DEFAULT_DIR,
                           os.path.splitext(os.path.basename(src))[0] + ".pdf")
    out = os.path.abspath(out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if os.path.exists(out):
        os.remove(out)

    before = _hwp_pids()
    hwp = None
    try:
        hwp = wc.DispatchEx("HWPFrame.HwpObject")
        try:
            hwp.RegisterModule("FilePathCheckDLL", "FilePathCheckerModule")
        except Exception:                    # noqa: BLE001
            if timeout_note:
                print("[*] 보안 모듈이 없어 아래한글이 승인 창을 띄울 수 있습니다.")
                print("    창이 뜨면 '허용'을 누르십시오. 한 번만 하면 됩니다.")
        if not visible:
            try:
                hwp.XHwpWindows.Item(0).Visible = False
            except Exception:                # noqa: BLE001
                pass

        ext = "HWPX" if src.lower().endswith(".hwpx") else "HWP"
        # Open 의 결과를 확인한다. 아래한글은 열지 못한 문서에 대해서도
        # SaveAs 를 받아 주고, 그러면 **빈 쪽 하나짜리 PDF** 가 나온다.
        # 그걸 그대로 재면 "문제 없음"으로 읽혀서, 깨진 문서를 멀쩡하다고
        # 보고하게 된다(실제로 그렇게 놓쳤다).
        if hwp.Open(src, ext, "forceopen:true") is False:
            raise RuntimeError("아래한글이 문서를 열지 못했습니다: %s" % src)
        # 아래한글 10.0.0.14515 부터 SaveAs 가 인자 셋을 받는다. 둘만 주면
        # "매개 변수의 개수가 잘못되었습니다"(-2147352562) 로 끝난다.
        # 판에 따라 둘만 받는 것도 있으므로 셋을 먼저 대 보고 물러선다.
        try:
            hwp.SaveAs(out, "PDF", "")
        except Exception:                    # noqa: BLE001
            hwp.SaveAs(out, "PDF")
    finally:
        try:
            if hwp is not None:
                hwp.Clear(1)
                hwp.Quit()
        except Exception:                    # noqa: BLE001
            pass
        del hwp
        import time
        time.sleep(1.0)
        _kill(_hwp_pids() - before)          # 이번에 생긴 것만 정리

    if not os.path.exists(out):
        raise RuntimeError("PDF가 만들어지지 않았습니다: %s" % out)

    # 글자가 한 자도 없는 PDF 는 렌더가 아니라 실패다. Open 이 조용히
    # 실패했을 때 나오는 모양이므로 여기서 걸러 낸다.
    try:
        import fitz
        with fitz.open(out) as doc:
            if not any(page.get_text().strip() for page in doc):
                raise RuntimeError(
                    "PDF에 글자가 하나도 없습니다(%d쪽). 아래한글이 문서를 제대로 "
                    "열지 못했을 수 있습니다: %s" % (len(doc), src))
    except ImportError:
        pass
    return out


def main():
    ap = argparse.ArgumentParser(description="HWPX를 PDF로 렌더링")
    ap.add_argument("src")
    ap.add_argument("--out", default=None)
    ap.add_argument("--visible", action="store_true", help="한글 창을 보이게")
    args = ap.parse_args()
    try:
        out = to_pdf(args.src, args.out, args.visible)
    except Exception as e:                   # noqa: BLE001
        print("[!] 실패:", type(e).__name__, e)
        return 1
    print("[+] PDF 생성: %s (%.0fKB)" % (out, os.path.getsize(out) / 1024))
    return 0


if __name__ == "__main__":
    sys.exit(main())
