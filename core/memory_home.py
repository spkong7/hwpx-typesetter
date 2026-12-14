#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""장기 기억이 어디 있는지 한 곳에서만 정한다.

기억 시스템(ChromaDB 벡터검색 + 지식그래프)은 2026-09-21 에 이 저장소 밖
저장소 **밖**으로 나갔다(환경변수 ``LTM_HOME``). 기억은 문서 양식과 달리 여러 프로젝트가
같은 것을 나눠 쓰는 물건이라, 문서를 만드는 이 저장소에 딸려 있을 까닭이
없었다.

자리를 찾는 차례는 이렇다.

1. 환경변수 ``LTM_HOME`` — 다른 자리에 두고 쓰는 사람을 위해. 기억터의
   뿌리(``...\RAG``)를 주든 기술 폴더(``...\.agents\skills\long-term-memory``)를
   주든 둘 다 받는다. 둘 중 무엇을 뜻했는지 사람이 헷갈릴 자리이기 때문이다.
2. 이 저장소의 형제 폴더 ``../RAG`` — 옮긴 뒤의 기본 자리.
3. 옛 자리 ``.agents/skills/long-term-memory`` — 아직 옮기지 않은 사본과
   남에게 넘긴 설치본이 여기에 있다.

드라이브 문자를 코드에 박지 않는 것은 설치본이 어디에 풀릴지 모르기
때문이다. 어디에도 없으면 **2번 자리를 그대로 돌려준다** — ``None`` 을 주면
부르는 쪽마다 ``os.path.exists(None)`` 로 터지고, 없다는 사실은 어차피
``os.path.exists`` 가 알려 준다. 기억이 없어도 문서는 만들어져야 한다.
"""

import os

# 기억터 안에서 기술 폴더까지의 상대 경로. 옮겨도 이 모양은 그대로 둔다 —
# 스크립트들이 제 위치(__file__) 기준으로 data/ 를 찾기 때문이다.
_REL = os.path.join(".agents", "skills", "long-term-memory")

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 옮긴 뒤의 기본 자리. 이 저장소의 형제로 둔다.
_DEFAULT = os.path.join(os.path.dirname(_BASE_DIR), "RAG", _REL)


def _looks_like_skill_dir(path):
    """기술 폴더인지 본다. scripts/memory_manager.py 가 있으면 맞다."""
    return os.path.exists(os.path.join(path, "scripts", "memory_manager.py"))


def _candidates():
    env = os.environ.get("LTM_HOME")
    if env:
        env = os.path.expanduser(env.strip().strip('"'))
        # 뿌리를 줬는지 기술 폴더를 줬는지 가려 준다.
        yield env if _looks_like_skill_dir(env) else os.path.join(env, _REL)
    yield _DEFAULT
    yield os.path.join(_BASE_DIR, _REL)


def skill_dir():
    """장기 기억 기술 폴더의 경로. 못 찾아도 기본 자리를 돌려준다."""
    for path in _candidates():
        if _looks_like_skill_dir(path):
            return path
    return _DEFAULT


def data_path(*parts):
    """기억 데이터 파일 경로 (예: ``data_path("token_stats.json")``)."""
    return os.path.join(skill_dir(), "data", *parts)


def script_path(name):
    """기억 스크립트 경로 (예: ``script_path("memory_manager.py")``)."""
    return os.path.join(skill_dir(), "scripts", name)
