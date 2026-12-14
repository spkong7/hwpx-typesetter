#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""설치용 꾸러미에 함께 넣는 것들.

받는 쪽이 압축을 풀자마자 확인할 수 있어야 한다. 그래서 **설치 안내**,
**예제 원고**, **설치 확인 스크립트**를 꾸러미 안에서 만들어 넣는다.
저장소에 파일로 두지 않는 이유는, 이것들이 꾸러미에서만 뜻이 있기 때문이다.
"""

SAMPLE_MANUSCRIPT = """제목 : 설치 확인용 문서
소속 : ○○기관

절 : 첫 번째 장

□ 이 문서가 보이면 설치가 끝난 것입니다
 ㅇ 원고의 글머리 기호만 맞추면 열은 양식이 정한 대로 맞춰집니다
   - 들여쓰기는 직접 넣지 않습니다
 * 자세한 사용법은 사용설명서.md 를 보십시오

표 : < 계층 기호 >
| 기호 | 단계 |
| □ | 대제목 |
| ㅇ | 중항목 |
| - | 소항목 |
| * | 세부항목 |
"""


INSTALL_NOTE = """# 설치와 첫 실행

## 1. 압축을 풉니다

아무 폴더에나 풀면 됩니다. 경로에 한글이 있어도 됩니다.

## 2. 문서를 만드는 데는 설치할 것이 없습니다

파이썬 3.9 이상만 있으면 됩니다. 표준 라이브러리만 씁니다.

```
python 설치확인.py
```

문서 하나를 만들어 보고 결과를 알려 줍니다. 만들어진 파일을 아래한글로 열어
보십시오. 열리면 준비가 끝난 것입니다.

직접 만들려면:

```
python -m core.unified_hwpx_builder -t templates/기본_보고서.hwpx -d 예제/원고_예시.txt -o 결과.hwpx
```

> 화면의 한글이 깨지면 `PYTHONIOENCODING=utf-8` 을 설정하십시오.
> 원고에 그림을 넣으려면 `pip install pillow` 가 필요합니다. 그림을 안 쓰면 없어도 됩니다.

## 3. 터미널이 불편하면 — 브라우저로

```
python 웹으로_만들기.py
```

브라우저가 열립니다. 양식과 원고를 고르고 단추를 누르면 문서가 나옵니다.
화면에서 원고를 고쳐서 바로 다시 만들 수도 있고, 조판 기록과 경고를 그 자리에서
읽을 수 있습니다.

이 화면도 **AI를 쓰지 않고 인터넷에도 연결하지 않습니다.** 내 컴퓨터(127.0.0.1)
에만 열리므로 같은 사무실의 다른 사람에게 보이지 않습니다. 끝낼 때는 터미널에서
Ctrl+C 를 누르십시오.

## 4. 만든 문서를 재서 확인하려면 (선택)

아래한글로 그려 보고 그 결과를 재는 도구입니다. 이것만 추가 설치가 필요하고,
**윈도우 + 아래한글**이 있는 컴퓨터에서만 됩니다.

```
pip install PyMuPDF pywin32

python dev_scripts/hwp_render.py 결과.hwpx --out 결과.pdf
python dev_scripts/measure_from_pdf.py 결과.pdf
```

짧은 마지막 줄, 빈 줄로 시작하는 쪽, 열에서 벗어난 줄 따위를 세어 줍니다.

## 6. 장기기억 (선택)

같은 실수를 두 번 하지 않기 위한 것입니다. 작업하며 알아낸 것을 저장해 두었다가,
다음에 비슷한 것을 물으면 파일을 뒤지기 전에 먼저 꺼내 봅니다.

**기억은 비어 있습니다.** 이 저장소의 기억은 담지 않았습니다 — 남의 개발 이력이
섞이면 도움이 되지 않습니다. 쓰기 시작하면 그때부터 여러분의 기억이 쌓입니다.

```
pip install chromadb networkx pyvis matplotlib tiktoken

python .agents/skills/long-term-memory/scripts/memory_manager.py save "알아낸 것"
python .agents/skills/long-term-memory/scripts/memory_manager.py search "찾을 말"
```

처음 저장할 때 `data/` 폴더가 저절로 생깁니다.

### claude.ai 에서 나눈 대화 끌어오기

기억이 비어 있다고 해서 맨바닥에서 시작할 필요는 없습니다. claude.ai 에서
이미 나눈 대화가 있으면 들여올 수 있습니다. Settings → Privacy → Export data
로 받은 파일을 넣으면 됩니다. 고를 것이 없어 계정 전체가 나오므로, 무엇이
왔는지 먼저 보고 필요한 것만 심으십시오.

```
python .agents/skills/long-term-memory/scripts/chat_memory.py 가져오기 "내보내기.zip" --목록
python .agents/skills/long-term-memory/scripts/chat_memory.py 가져오기 "내보내기.zip" --부터 2026-06-01
python .agents/skills/long-term-memory/scripts/chat_memory.py 찾기 "그때 뭐라고 했더라"
```

찾기는 **맞는 것이 없으면 아무것도 주지 않습니다.** 비슷해 보이는 것을 끌어다
주면 그것을 근거 삼아 없는 말이 지어지기 때문입니다. 답을 쓴 뒤에는 그 답이
근거 안에 있는지 기계로 확인할 수 있습니다:

```
python .agents/skills/long-term-memory/scripts/chat_memory.py 검증 --질문 "<물은 것>" --답변 "<쓴 답>"
```

근거에 없는 숫자·색·파일명과, 근거와 겹치지 않는 문장을 세워 줍니다.

기억이 몇 건 쌓이면 그림으로 볼 수 있습니다:

```
python .agents/skills/long-term-memory/scripts/visualize_graph.py
```

`.agents/skills/long-term-memory/data/knowledge_graph.html` 이 만들어집니다.
브라우저로 열면 기억끼리 어떻게 이어져 있는지, 얼마나 다시 쓰였는지 보입니다.
30초마다 저절로 갱신되므로 열어 둔 채로 작업해도 됩니다.

> 문서를 만드는 데는 이것이 필요 없습니다. 안 쓰면 설치하지 않아도 됩니다.
> 쓰는 규칙은 `AGENTS.md` 맨 앞에 있습니다.

## 7. 다음에 읽을 것

| 문서 | 내용 |
|---|---|
| `사용설명서.md` | 원고 문법과 사용법 전부 |
| `AGENTS.md` | 규칙과 그 이유 |
| `docs/` | 세부 절차 |

## 담긴 것

* `templates/` — 승인된 양식. 새 양식은 `core/template_registry.py` 의 절차를 거칩니다.
* `core/` — 문서를 만드는 모듈
* `dev_scripts/` — 재는 도구, 원고 되뽑기, 그림 손질
* `웹으로_만들기.py` — 브라우저로 쓰는 화면
* `예제/` — 원고 예시
* `.agents/skills/long-term-memory/scripts/` — 장기기억(선택). 기억은 비어 있습니다
"""


SMOKE_TEST = '''#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""설치가 제대로 됐는지 확인한다. 문서를 하나 만들어 보고 결과를 알려 준다.

    python 설치확인.py
"""

import os
import sys
import glob

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main():
    print("파이썬 %d.%d" % sys.version_info[:2])
    if sys.version_info < (3, 9):
        print("[!] 파이썬 3.9 이상이 필요합니다")
        return 1

    forms = sorted(glob.glob("templates/*.hwpx"))
    print("양식 %d개" % len(forms))
    if not forms:
        print("[!] templates/ 에 양식이 없습니다. 압축을 푼 폴더에서 실행하십시오")
        return 1
    # 확인용으로는 표지와 참고 쪽까지 갖춘 양식을 먼저 쓴다. 예시행이 모자란
    # 양식을 고르면 경고가 여럿 찍혀 처음 보는 사람이 실패로 오해한다.
    forms.sort(key=lambda f: (0 if "full" in os.path.basename(f) else 1, f))

    try:
        from core.unified_hwpx_builder import UnifiedHwpxBuilder
    except Exception as exc:
        print("[!] 모듈을 불러오지 못했습니다:", exc)
        return 1

    src = os.path.join("예제", "원고_예시.txt")
    if not os.path.exists(src):
        print("[!] 예제 원고가 없습니다:", src)
        return 1

    out = "설치확인_결과.hwpx"
    try:
        UnifiedHwpxBuilder(forms[0], data_path=src, output_path=out).build()
    except Exception as exc:
        print("[!] 문서를 만들지 못했습니다:", exc)
        return 1

    print("")
    print("설치 확인 끝 — %s (%d바이트)" % (out, os.path.getsize(out)))
    print("아래한글로 열어 보십시오. 열리면 준비가 끝난 것입니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''
