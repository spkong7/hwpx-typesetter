#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
EasyPlanning AI Planner Module
비정형 원천 데이터(회의록, 뉴스, 보도자료, 메모 등)를 분석하여
표준 공공문서 기획서 구조(제목, □ 대제목, ㅇ 소항목)로 변환하는 AI 플래너
"""

import os
import sys
import json
import re
import urllib.request
import urllib.error


SYSTEM_PROMPT = """당신은 대한민국 공공기관 및 대기업의 최고 공공기획/문서 작성 전문가입니다.
사용자가 제공하는 비정형 원천 텍스트(뉴스, 회의록, 사업 계획 메모, 동향 자료 등)를 분석하여,
한컴오피스 공공문서 표준 서식 규격에 맞추어 완벽하게 구조화된 기획서(보고서)로 재구성하십시오.

[출력 형식 규칙 (엄격 준수)]:
1. 맨 첫 줄은 반드시 '제목 : [핵심을 담은 명확한 문서 제목]' 형태로 작성하십시오.
2. 대제목은 반드시 '□ [1. 대제목 명칭]' 형태로 작성하십시오. (예: □ 추진 배경, □ 주요 현황 및 문제점, □ 세부 추진 계획, □ 기대 효과 및 시사점)
3. 세부 항목은 반드시 'ㅇ [명확하고 간결한 개조식 문장]' 형태로 작성하십시오.
4. 문장은 공공문서 특유의 개조식 종결어미('~추진', '~도출 필요', '~구축', '~확보' 등)를 사용하십시오.
5. 마크다운 기호(#, **, *, 백틱 등)는 일체 사용하지 말고, 순수한 텍스트와 '□', 'ㅇ' 기호만 사용하십시오.

[출력 예시]:
제목 : 인공지능 기반 우주 항공 추진 계획(안)

□ 추진 배경
ㅇ 방대한 위성 관측 데이터의 실시간 분석 및 우주 환경 대응을 위한 특화 모델 필요
ㅇ 지상과의 통신 지연을 극복하기 위한 온보드 탑재형 실시간 AI 시스템 구축 시급

□ 주요 추진 계획
ㅇ 우주 항공 도메인 특화 데이터셋 학습 및 경량화 LLM 아키텍처 개발
ㅇ 산학연 협력을 통한 인공위성 탑재 실증 및 민간 기술 경쟁력 확보 정책 추진

□ 기대 효과 및 향후 계획
ㅇ 글로벌 선도 기업의 기술 독점에 선제적 대응 및 차세대 우주 먹거리 기반 마련
ㅇ 2026년 하반기 시범 서비스 런칭 및 단계별 실증 평가 수행"""


class AIPlanner:
    """LLM 연동 및 지능형 공공문서 구조화 엔진"""

    @classmethod
    def structure_text(cls, raw_text: str, doc_type: str = "추진계획안", api_key: str = None) -> str:
        """
        비정형 텍스트를 공공문서 규격 텍스트로 구조화
        """
        raw_text = raw_text.strip()
        if not raw_text:
            return ""

        # 1. API 키 확인 (환경변수 또는 인자)
        openai_key = api_key or os.environ.get("OPENAI_API_KEY")
        gemini_key = os.environ.get("GEMINI_API_KEY")

        # 2. OpenAI API 호출 시도 (키가 있는 경우)
        if openai_key:
            try:
                res = cls._call_openai(raw_text, doc_type, openai_key)
                if res:
                    return res
            except Exception as e:
                print(f"[Warn] OpenAI call failed: {e}")

        # 3. Gemini API 호출 시도 (키가 있는 경우)
        if gemini_key:
            try:
                res = cls._call_gemini(raw_text, doc_type, gemini_key)
                if res:
                    return res
            except Exception as e:
                print(f"[Warn] Gemini call failed: {e}")

        # 4. 로컬 Ollama 호출 시도 (http://localhost:11434)
        try:
            res = cls._call_ollama(raw_text, doc_type)
            if res:
                return res
        except Exception:
            pass

        # 5. 폴백 (지능형 규칙 기반 구조화 엔진)
        return cls._rule_based_structure(raw_text, doc_type)

    @classmethod
    def _call_openai(cls, raw_text: str, doc_type: str, api_key: str) -> str:
        url = "https://api.openai.com/v1/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}"
        }
        payload = {
            "model": "gpt-4o-mini",
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"문서 유형: {doc_type}\n\n[원천 데이터]:\n{raw_text}"}
            ],
            "temperature": 0.3
        }
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"].strip()

    @classmethod
    def _call_gemini(cls, raw_text: str, doc_type: str, api_key: str) -> str:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={api_key}"
        headers = {"Content-Type": "application/json"}
        prompt = f"{SYSTEM_PROMPT}\n\n문서 유형: {doc_type}\n\n[원천 데이터]:\n{raw_text}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.3}
        }
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data["candidates"][0]["content"]["parts"][0]["text"].strip()

    @classmethod
    def _call_ollama(cls, raw_text: str, doc_type: str) -> str:
        url = "http://localhost:11434/api/generate"
        headers = {"Content-Type": "application/json"}
        prompt = f"{SYSTEM_PROMPT}\n\n문서 유형: {doc_type}\n\n[원천 데이터]:\n{raw_text}"
        payload = {
            "model": "llama3",
            "prompt": prompt,
            "stream": False
        }
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("response", "").strip()

    @classmethod
    def _rule_based_structure(cls, raw_text: str, doc_type: str) -> str:
        """
        API 키가 없는 오프라인 환경에서도 비정형 텍스트를 지능형 분석하여
        표준 공공문서 서식으로 즉시 구조화하는 규칙 기반 엔진
        """
        lines = [l.strip() for l in raw_text.splitlines() if l.strip()]
        if not lines:
            return ""

        first_line = lines[0]
        title_candidate = re.sub(r'^(제목\s*:\s*|#\s*|\[.*?\]\s*)', '', first_line).strip()
        if not title_candidate or len(title_candidate) > 40:
            title = f"{doc_type}(안)"
        else:
            if "계획" not in title_candidate and "보고" not in title_candidate and "회의" not in title_candidate:
                title = f"{title_candidate} {doc_type}(안)"
            else:
                title = title_candidate

        sections = []
        current_sec = None

        # 문서 유형별 기본 섹션 프리셋
        if "회의" in doc_type:
            default_headers = ["회의 목적 및 개요", "주요 논의 내용", "향후 조치 사항"]
        elif "동향" in doc_type:
            default_headers = ["추진 배경 및 개요", "국내외 주요 동향", "시사점 및 대응 방향"]
        else:
            default_headers = ["추진 배경", "주요 현황 및 추진 방향", "기대 효과 및 향후 계획"]

        header_idx = 0
        current_sec = {"title": f"□ {default_headers[0]}", "bullets": []}
        sections.append(current_sec)

        for line in lines:
            # 제목 줄은 건너뜀
            if line == first_line and ("제목" in line or "#" in line):
                continue

            # 표 형태 또는 기호가 이미 있는 경우
            clean_item = re.sub(r'^(?:[□■◆◇▶▷ㅁㅂㅇ○●◎•·\-\*]|[0-9]+\.|\b[IVXLCDM]+\.|[가-힣]\.)\s*', '', line).strip()
            if not clean_item:
                continue

            # 문장이 긴 경우 2~3개씩 나누어 다음 섹션으로 자동 전환
            if len(current_sec["bullets"]) >= 3 and header_idx + 1 < len(default_headers):
                header_idx += 1
                current_sec = {"title": f"□ {default_headers[header_idx]}", "bullets": []}
                sections.append(current_sec)

            current_sec["bullets"].append(f"ㅇ {clean_item}")

        # 결과 조립
        result_lines = [f"제목 : {title}", ""]
        for sec in sections:
            result_lines.append(sec["title"])
            for b in sec["bullets"]:
                result_lines.append(b)
            result_lines.append("")

        return "\n".join(result_lines).strip()
