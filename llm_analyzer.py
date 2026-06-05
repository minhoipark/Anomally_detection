import os
import json
import time
import re
import pathlib
import requests
import numpy as np
import pandas as pd
from collections import Counter
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from tqdm import tqdm
from datetime import datetime, timedelta
from dateutil import parser as date_parser
import tiktoken

API_BASE = "https://api.openai.com/v1"
EMBED_MODEL = "text-embedding-3-small"
CHAT_MODEL = "gpt-4o-mini"
COMPLETION_WINDOW = "24h"

MIN_DOCS_FOR_CLUSTERING = 5
CLUSTER_K_RANGE = (2, 8)
MAX_CLUSTERS_PER_SOURCE = 8
MAX_WORDS_PER_CHUNK = 2000
MAX_TOKENS_PER_SUMMARY = 800

TOK_PER_WORD = 1.33
TARGET_TPM = 60000
TARGET_BATCH_TOKENS = 400000
BATCH_TOKEN_OVERHEAD = 250

# OpenAI Embeddings API 제한 (안전 마진 포함)
OPENAI_EMBEDDINGS_MAX_TOKENS = 8191  # 실제 제한
SAFE_TOKENS_PER_TEXT = 7000  # 안전 마진 15%

SOURCE_COL = "source"
CONTENT_COL = "content"


class LLMAnalyzer:
    # [수정] 출처별 가중치와 새로운 프롬프트를 클래스 상수로 정의
    SOURCE_WEIGHTS = {
        'WHO': 2.0,
        'CDC': 2.0,
        'ECDC': 2.0,  # 국제기구/공식기관
        'NEJM': 1.8,
        'BMJ': 1.8,  # 최상위 저널
        'PUBMED': 1.3,  # 일반 학술자료 (기준)
        'JMCR': 1.3,
        'IDSA': 1.0,
        'VIROLOGY': 1.0,
        'MEDRXIV': 0.8,  # Preprint (신뢰도 낮음)
    }
    DEFAULT_WEIGHT = 1.0

    # 최신성 가중치 (일 단위 기준)
    RECENCY_WEIGHTS = [
        (60, 1.5),  # 2개월 이내: 1.5배
        (180, 1.3),  # 6개월 이내: 1.3배
        (365, 1.1),  # 1년 이내: 1.1배
        (730, 1.0),  # 2년 이내: 1.0배 (기준)
        (float('inf'), 0.7)  # 그 이상: 0.7배
    ]

    PROMPT_CLUSTER_SUMMARY_V2 = """당신은 저명한 의료 정보 분석가이며, 특히 공중 보건 위기 신호를 조기에 포착하는 임무를 맡고 있습니다.

**중요: 이 텍스트는 '{source_name}' 출처에 대한 하나의 연속된 분석 보고서의 일부입니다.**
- 여러 청크로 나뉘어 있지만, 모두 합쳐서 **하나의 통합된 {source_name} 분석 보고서**가 됩니다.
- 따라서 "신뢰도 분석", "최신성 강조", "핵심 요약" 등의 **반복되는 헤더나 구조를 절대 사용하지 마세요.**
- 대신 주어진 문서들의 **핵심 내용과 발견 사항만 자연스럽게 나열**하세요.

**작성 지침:**
1. **헤더 없이 바로 내용 시작**: "## 핵심 요약", "### 위험 신호" 같은 구조적 헤더를 사용하지 마세요.
2. **문서별 핵심 발견 나열** (6-10개):
   - 각 문서의 중요한 발견, 이상 신호, 예상 밖의 결과를 구체적으로 기술하세요.
   - **반드시 근거를 명시**하세요. 형식: "근거: [문서 제목 또는 핵심 내용]"
   - 특히 **소수의 데이터에서 발견된 새로운 패턴이나 이상 신호**도 반드시 포함하세요.

3. **공중 보건 위험 신호 식별**:
   - 즉시 주목해야 할 잠재적 위험 2-3개를 발견 내용에 자연스럽게 포함하세요.
   - 각 위험마다 근거 문서를 명시하세요.

4. **소수 데이터의 이상 현상 강조**:
   - 문서 수가 적더라도 중요한 이상 신호나 새로운 패턴이 발견되면 반드시 언급하세요.
   - 예: "2건의 사례만 보고되었으나, 기존에 알려지지 않은 [X]와 [Y]의 연관성 발견. 근거: [...]"

**예시 형식:**
```
• COVID-19 백신 mRNA-1273이 5개월 이상 93.2%의 효능을 유지하며 장기 보호 효과를 입증했습니다. 근거: "mRNA-1273 Phase III trial data"

• 간경변 환자에서 순환 미세 RNA를 활용한 세균 감염 조기 진단 가능성이 확인되었으며, AUC 0.825의 높은 정확도를 보였습니다. 근거: "Circulating miRs profiling in cirrhosis patients"

• **주목할 위험 신호**: 변종 바이러스가 기존 백신에 대한 면역 회피 능력을 개발하고 있어 새로운 백신 재설계가 시급합니다. 근거: "SARS-CoV-2 variant immune escape analysis"

• **소수 사례의 중요 발견**: 비타민 C 결핍증(Scurvy)이 3건 보고되었으며, 이는 현대 사회에서도 여전히 발생 가능함을 시사합니다. 위험군 선별 검사 필요. 근거: "Scurvy detection over three decades"
```

**중요: 반드시 한국어로 작성하고, 헤더/구조 없이 bullet point로 핵심 발견만 나열하세요.**
"""

    PROMPT_SOURCE_FINAL_SUMMARY = """당신은 의료 데이터 분석 전문가입니다. 아래는 '{source_name}' 출처에서 수집된 여러 문서 분석 결과입니다.

**이 분석 결과들을 하나의 깔끔한 통합 보고서로 요약하세요.**

**작성 지침:**
1. **중복 제거**: 여러 청크에서 반복되는 내용은 하나로 통합하세요.
2. **핵심만 선별**: 가장 중요한 발견 10-15개만 선별하세요.
3. **소수 데이터 이상 신호 보존**: 문서 수가 적더라도 중요한 이상 신호는 반드시 포함하세요.
4. **근거 명시**: 각 발견마다 근거 문서를 유지하세요.
5. **공중 보건 위험 신호 우선**: 즉각적인 대응이 필요한 위험 신호를 우선적으로 포함하세요.

**출력 형식:**
- 헤더 없이 bullet point만 사용
- 각 항목은 구체적이고 실행 가능한 인사이트여야 함
- 형식: "• [핵심 발견]. 근거: [문서 정보]"

**예시:**
```
• COVID-19 백신 mRNA-1273이 5개월 이상 93.2%의 효능을 유지하며 장기 보호 효과 입증. 근거: "mRNA-1273 Phase III trial data"

• **주목할 위험 신호**: 변종 바이러스의 면역 회피 능력 증가로 백신 재설계 시급. 근거: "SARS-CoV-2 variant immune escape analysis"

• **소수 사례 중요 발견**: 비타민 C 결핍증 3건 보고, 현대에도 여전히 발생 가능. 위험군 선별 검사 필요. 근거: "Scurvy detection over three decades"
```

**중요: 반드시 한국어로 작성하고, 읽기 쉽고 간결하게 핵심만 전달하세요.**
"""

    PROMPT_GLOBAL_SUMMARY = """당신은 수석 분석가입니다. 여러 출처에서 요약된 아래 보고서 부분들을 종합하여 최종 인사이트 보고서를 작성하세요.

**최종 보고서 작성 지침:**
1.  **전체 문서에서 두드러지는 이상사항 (Anomaly Spotlight):**
    - 전체 데이터를 종합했을 때 가장 시급하거나 영향력이 클 것으로 보이는 **이상 신호 5개**를 선정하세요.
    - 각 이상사항마다 핵심 이유와 잠재적 영향을 한 줄로 설명하세요.
    - 가능한 경우 어느 출처에서 발견되었는지 명시하세요.
    - 형식: • [이상 신호 내용] (근거: [출처명])
    - **주의: 실제로 분석된 출처에 대해서만 요약하세요. 존재하지 않는 출처는 절대 포함하지 마세요.**

2.  **소스별 핵심 주제 요약:**
    - **주의: 실제로 분석된 출처에 대해서만 요약하세요. 존재하지 않는 출처는 절대 포함하지 마세요.**
    - 각 출처에서 발견된 가장 중요한 주제나 트렌드를 간결하게 요약하세요.
    - 출처마다 1-2개 핵심 발견만 추출하여 bullet 포인트로 정리하세요.
    - 형식: • **[출처명]**: [핵심 발견 내용]

3.  **출처 계층별 교차 분석:**
    - **주의: 실제로 분석된 출처에 대해서만 분석하세요.**
    - 공식/국제기구 출처가 있다면: 이들 기관에서 공통적으로 나타난 주요 동향이나 경고
    - 일반 학술 자료 출처가 있다면: 공식 기관의 발표와 학술 연구 사이의 일치점과 차이점
    - Preprint 출처가 있다면: 아직 동료 심사를 거치지 않았지만 주목할 만한 초기 신호나 가설

4.  **전략적 제언 (Open Questions & Risks):**
    - 분석 결과를 바탕으로 우리가 아직 답을 모르는 핵심 질문이나 잠재적 리스크 5가지를 제시하세요.
    - 각 항목은 실행 가능한 수준으로 구체적이어야 합니다.

**중요: 반드시 한국어로 작성해야 합니다. 명확하고 간결하게 작성하되, 데이터 기반 인사이트에 집중하세요.**
"""

    def __init__(self, api_key=None):
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        # API 키는 선택적 (사용자가 UI에서 입력할 수 있음)
        # 실제 API 호출 시에만 체크
        if self.api_key:
            self.headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json"
            }
        else:
            self.headers = None
        # tiktoken 인코더 초기화 (정확한 토큰 계산용)
        try:
            self.tokenizer = tiktoken.encoding_for_model("gpt-3.5-turbo")
        except:
            self.tokenizer = tiktoken.get_encoding("cl100k_base")

    def count_tokens(self, text):
        """정확한 토큰 수 계산"""
        if not text:
            return 0
        try:
            return len(self.tokenizer.encode(str(text)))
        except:
            # fallback to estimation
            return int(len(str(text).split()) * TOK_PER_WORD)

    def truncate_text(self, text, max_tokens=SAFE_TOKENS_PER_TEXT):
        """텍스트를 지정된 토큰 수로 정확하게 자르기"""
        if not text:
            return ""

        text = str(text)
        tokens = self.count_tokens(text)

        if tokens <= max_tokens:
            return text

        # 이진 탐색으로 효율적으로 자르기
        try:
            encoded = self.tokenizer.encode(text)
            truncated = encoded[:max_tokens]
            return self.tokenizer.decode(truncated)
        except:
            # fallback: 단어 기반 자르기
            words = text.split()
            max_words = int(max_tokens / TOK_PER_WORD)
            return ' '.join(words[:max_words])

    def _throttle_by_tpm(self, text_batch, target_tpm=TARGET_TPM):
        est_tokens = int(
            sum(len(t.split()) for t in text_batch) * TOK_PER_WORD)
        sleep_s = est_tokens / max(1, target_tpm) * 60.0
        if sleep_s > 0:
            time.sleep(sleep_s)

    def get_embeddings(self,
                       texts,
                       model=EMBED_MODEL,
                       batch_size=64,
                       max_retries=6):
        url = f"{API_BASE}/embeddings"
        vecs = []

        # 빈 텍스트 필터링
        texts = [str(t).strip() for t in texts if t and str(t).strip()]
        if not texts:
            raise ValueError("분석할 텍스트가 없습니다. 데이터를 확인해주세요.")

        # 1단계: 모든 텍스트를 안전한 크기로 자르기 (정확한 토큰 계산 사용)
        print(f"📏 텍스트 길이 검사 및 자동 조정 중...")
        truncated_texts = []
        truncated_count = 0
        total_tokens_before = 0
        total_tokens_after = 0

        for text in texts:
            original_tokens = self.count_tokens(text)
            total_tokens_before += original_tokens

            # 안전한 크기로 자르기
            truncated = self.truncate_text(text,
                                           max_tokens=SAFE_TOKENS_PER_TEXT)
            truncated_texts.append(truncated)

            after_tokens = self.count_tokens(truncated)
            total_tokens_after += after_tokens

            if original_tokens > SAFE_TOKENS_PER_TEXT:
                truncated_count += 1

        if truncated_count > 0:
            print(
                f"✂️  {truncated_count}개 텍스트 자동 조정 ({total_tokens_before:,} → {total_tokens_after:,} 토큰)"
            )

        # 2단계: 토큰 기반 동적 배치 생성
        MAX_TOKENS_PER_BATCH = 250000  # 배치 전체 제한
        batches = []
        current_batch = []
        current_tokens = 0

        for text in truncated_texts:
            text_tokens = self.count_tokens(text)

            # 현재 배치에 추가하면 제한 초과하는 경우
            if current_batch and current_tokens + text_tokens > MAX_TOKENS_PER_BATCH:
                batches.append(current_batch)
                current_batch = [text]
                current_tokens = text_tokens
            else:
                current_batch.append(text)
                current_tokens += text_tokens

        # 마지막 배치 추가
        if current_batch:
            batches.append(current_batch)

        print(f"📊 총 {len(texts)}개 텍스트를 {len(batches)}개 배치로 분할")

        # 각 배치 처리
        for batch_idx, batch in enumerate(
                tqdm(batches, desc="Generating embeddings"), 1):
            self._throttle_by_tpm(batch)
            for attempt in range(max_retries):
                r = None
                try:
                    payload = {"model": model, "input": batch}
                    r = requests.post(url,
                                      headers=self.headers,
                                      json=payload,
                                      timeout=120)
                    if r.status_code == 429:
                        retry_after = r.headers.get("Retry-After")
                        wait = float(retry_after) if retry_after else min(
                            60, 2**attempt)
                        time.sleep(wait)
                        continue
                    r.raise_for_status()
                    data = r.json()["data"]
                    vecs.extend([d["embedding"] for d in data])
                    break
                except requests.HTTPError as e:
                    error_detail = ""
                    try:
                        error_detail = r.json() if r and hasattr(
                            r, 'json') else str(e)
                    except:
                        error_detail = str(e)

                    status = r.status_code if r else None
                    if status and 500 <= status < 600 and attempt < max_retries - 1:
                        time.sleep(min(60, 2**attempt))
                        continue

                    # 400 에러 상세 출력
                    if status == 400:
                        batch_tokens = int(
                            sum(len(t.split()) for t in batch) * TOK_PER_WORD)
                        print(f"❌ 400 Bad Request 에러 발생:")
                        print(f"   배치 번호: {batch_idx}/{len(batches)}")
                        print(f"   배치 크기: {len(batch)}개 텍스트")
                        print(f"   예상 토큰: {batch_tokens:,}")
                        print(f"   에러 상세: {error_detail}")
                    raise
            time.sleep(0.1)

        return np.array(vecs, dtype=np.float32)

    def best_kmeans(self, X, k_range=(2, 8), max_k=8):
        n = len(X)
        if n < MIN_DOCS_FOR_CLUSTERING:
            return 1, None
        ks = [
            k for k in range(k_range[0],
                             min(k_range[1], max_k) + 1) if k < n
        ]
        best, best_score = None, -1
        for k in ks:
            km = KMeans(n_clusters=k, n_init='auto', random_state=42).fit(X)
            labels = km.labels_
            try:
                score = silhouette_score(X, labels)
            except Exception:
                score = -1
            if score > best_score:
                best, best_score = k, score
        return (1, None) if best is None else (best, best_score)

    def chunk_texts(self, texts, max_words=MAX_WORDS_PER_CHUNK):
        chunks, cur, n = [], [], 0
        for t in texts:
            w = len(t.split())
            if n + w > max_words and cur:
                chunks.append("\n\n---\n\n".join(cur))
                cur, n = [], 0
            cur.append(t)
            n += w
        if cur:
            chunks.append("\n\n---\n\n".join(cur))
        return chunks

    def create_batch_requests(self, df, output_dir):
        # API 키 확인
        if not self.api_key or not self.headers:
            raise ValueError("OpenAI API 키가 필요합니다. UI에서 API 키를 입력하거나 환경 변수를 설정해주세요.")
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        requests_path = os.path.join(output_dir,
                                     f"batch_requests_{timestamp}.jsonl")
        pathlib.Path(requests_path).parent.mkdir(parents=True, exist_ok=True)
        cluster_meta = []
        n_lines = 0

        # 날짜 컬럼 확인 및 디버깅
        print(f"\n📅 데이터 컬럼 확인: {list(df.columns)}")
        if 'publication_date' in df.columns:
            valid_dates = df['publication_date'].dropna()
            print(
                f"✅ publication_date 컬럼 발견! 총 {len(valid_dates)}/{len(df)}개 문서에 날짜 정보 있음"
            )
            if len(valid_dates) > 0:
                sample_dates = valid_dates.head(5).tolist()
                print(f"   예시 날짜: {sample_dates}")
        else:
            print(f"⚠️  publication_date 컬럼 없음. 최신성 분석이 불가능합니다.")

        with open(requests_path, "w", encoding="utf-8") as f:
            for src, sub in tqdm(df.groupby(SOURCE_COL),
                                 desc="Per-source clustering"):
                texts = sub[CONTENT_COL].tolist()
                pub_dates = sub.get('publication_date',
                                    pd.Series([None] * len(sub))).tolist()

                if not texts:
                    continue

                X = self.get_embeddings(texts,
                                        model=EMBED_MODEL,
                                        batch_size=64)
                k, score = self.best_kmeans(X,
                                            k_range=CLUSTER_K_RANGE,
                                            max_k=MAX_CLUSTERS_PER_SOURCE)

                if k == 1:
                    labels = np.zeros(len(texts), dtype=int)
                else:
                    km = KMeans(n_clusters=k, n_init='auto',
                                random_state=42).fit(X)
                    labels = km.labels_

                sizes = Counter(labels)  # type: ignore
                for c, sz in sizes.items():
                    cluster_meta.append({
                        "source":
                        str(src),
                        "cluster":
                        int(c),
                        "size":
                        int(sz),
                        "silhouette": (None if score is None else float(score))
                    })

                max_label = int(np.max(labels))  # type: ignore
                for c in range(max_label + 1):
                    # 클러스터별 텍스트와 날짜 추출
                    cluster_data = [
                        (t, d) for t, d, lab in zip(texts, pub_dates, labels)
                        if lab == c
                    ]  # type: ignore
                    cluster_texts = [t for t, d in cluster_data]
                    cluster_dates = [d for t, d in cluster_data]

                    chunks = self.chunk_texts(cluster_texts,
                                              MAX_WORDS_PER_CHUNK)

                    # 날짜 범위 계산 (클러스터 전체)
                    valid_dates = [d for d in cluster_dates if d]
                    date_info = ""
                    if valid_dates:
                        try:
                            parsed_dates = [
                                date_parser.parse(str(d)) for d in valid_dates
                            ]
                            min_date = min(parsed_dates).strftime("%Y-%m-%d")
                            max_date = max(parsed_dates).strftime("%Y-%m-%d")

                            if min_date == max_date:
                                date_info = f"\n📅 발행일: {max_date}"
                            else:
                                date_info = f"\n📅 발행일 범위: {min_date} ~ {max_date}"

                            # 디버깅: 날짜 정보가 프롬프트에 포함되는지 확인
                            print(
                                f"   [{src}] Cluster {c}: {len(valid_dates)}개 문서, 날짜 범위: {min_date} ~ {max_date}"
                            )
                        except Exception as e:
                            print(f"   ⚠️  날짜 파싱 에러: {e}")
                            pass
                    else:
                        print(
                            f"   ⚠️  [{src}] Cluster {c}: 날짜 정보 없음 ({len(cluster_dates)}개 문서)"
                        )

                    for i, ch in enumerate(chunks, start=1):
                        custom_id = f"src_{re.sub(r'[^a-zA-Z0-9]+', '-', str(src)).lower()}__cluster_{c:02d}__chunk_{i:05d}"

                        # 출처 가중치만 적용 (간단하게)
                        source_name = str(src)
                        source_weight = self.SOURCE_WEIGHTS.get(
                            str(src).upper(), self.DEFAULT_WEIGHT)
                        source_type = "국제기구/공식 기관" if source_weight >= 1.5 else "일반 학술 자료"

                        user_content = self.PROMPT_CLUSTER_SUMMARY_V2.format(
                            source_type=source_type,
                            source_name=source_name,
                            cluster_id=c) + date_info + f"\n\n---\n{ch}"

                        body = {
                            "model":
                            CHAT_MODEL,
                            "temperature":
                            0.2,
                            "max_tokens":
                            MAX_TOKENS_PER_SUMMARY,
                            "messages": [{
                                "role":
                                "system",
                                "content":
                                f"당신은 의료 데이터에서 위험 신호를 분석하는 전문 분석가입니다. 발행일이 최근일수록(가장 최근 날짜에 가까울수록) 더 중요하고 신뢰할 수 있는 정보입니다. 최신 정보에 더 집중하여 분석하세요."
                            }, {
                                "role": "user",
                                "content": user_content
                            }]
                        }
                        req = {
                            "custom_id": custom_id,
                            "method": "POST",
                            "url": "/v1/chat/completions",
                            "body": body
                        }
                        f.write(json.dumps(req, ensure_ascii=False) + "\n")
                        n_lines += 1

        cluster_info = pd.DataFrame(cluster_meta).sort_values(
            ["source", "cluster"])
        cluster_info_path = os.path.join(output_dir,
                                         f"cluster_info_{timestamp}.csv")
        cluster_info.to_csv(cluster_info_path, index=False)

        return {
            "requests_file": requests_path,
            "cluster_info_file": cluster_info_path,
            "cluster_info": cluster_info.to_dict('records'),
            "n_requests": n_lines
        }

    def create_global_summary(
            self,
            compact_blocks,
            max_input_tokens=100000,
            max_output_tokens=1200):  # [수정] max_output_tokens 증가
        # ... (내부 로직은 이전과 유사하게 텍스트를 청크로 나누는 부분) ...
        chunks = []
        current = []
        current_tokens = 0

        for block in compact_blocks:
            # 토큰 추정 로직은 단순화를 위해 단어 수 기반으로 유지
            tokens = len(block.split()) * TOK_PER_WORD
            if current and current_tokens + tokens > max_input_tokens:
                chunks.append(current)
                current, current_tokens = [], 0
            current.append(block)
            current_tokens += tokens
        if current:
            chunks.append(current)

        part_summaries = []
        for i, group in enumerate(chunks, 1):
            synth_input = "\n\n".join(group)

            # [수정] 부분 요약 프롬프트도 종합 프롬프트의 축소판으로 개선
            prompt = self.PROMPT_GLOBAL_SUMMARY  # 부분 요약에도 종합 프롬프트 사용

            payload = {
                "model":
                CHAT_MODEL,
                "messages": [{
                    "role":
                    "system",
                    "content":
                    "당신은 의료 문헌 분석 수석 분석가입니다. 반드시 한국어로 응답하세요."
                }, {
                    "role":
                    "user",
                    "content":
                    f"다음은 분석의 일부입니다. 이 내용만을 바탕으로 아래 지침에 따라 중간 요약을 작성하세요.\n\n{prompt}\n\n---\n{synth_input}"
                }],
                "temperature":
                0.2,
                "max_tokens":
                max_output_tokens
            }

            r = requests.post(f"{API_BASE}/chat/completions",
                              headers=self.headers,
                              json=payload,
                              timeout=180)
            r.raise_for_status()
            content = r.json()["choices"][0]["message"]["content"]
            part_summaries.append(content)
            time.sleep(0.3)

        # 모든 부분 요약을 합쳐 최종 요약 생성
        final_input = "\n\n---\n\n".join(part_summaries)

        final_payload = {
            "model":
            "gpt-4-turbo",  # [수정] 최종 종합은 더 큰 모델 사용
            "messages": [{
                "role":
                "system",
                "content":
                "당신은 여러 분석 보고서를 종합하여 최종 통찰을 도출하는 수석 분석가입니다."
            }, {
                "role":
                "user",
                "content":
                f"다음은 여러 부분으로 나뉜 분석 요약입니다. 이를 모두 종합하여 최종 보고서를 작성하세요.\n\n{self.PROMPT_GLOBAL_SUMMARY}\n\n---\n{final_input}"
            }],
            "temperature":
            0.2,
            "max_tokens":
            2000
        }

        r_final = requests.post(f"{API_BASE}/chat/completions",
                                headers=self.headers,
                                json=final_payload,
                                timeout=300)
        r_final.raise_for_status()

        final_summary = r_final.json()["choices"][0]["message"]["content"]

        # 프론트엔드를 위해 배열 형식으로 반환 (part 정보 포함)
        if len(part_summaries) > 1:
            # 여러 파트로 나뉜 경우: 각 파트를 반환
            return [{
                "part": i + 1,
                "summary": summary
            } for i, summary in enumerate(part_summaries)]
        else:
            # 단일 요약: 최종 요약만 반환
            return [{"part": 1, "summary": final_summary}]

    def estimate_request_tokens(self, req_obj):
        """배치 요청 객체의 토큰 수 추정"""
        body = req_obj.get("body", {})
        messages = body.get("messages", [])
        words = sum(
            len((m.get("content", "") or "").split()) for m in messages)
        input_tokens = int(words * TOK_PER_WORD) + BATCH_TOKEN_OVERHEAD
        output_tokens = int(body.get("max_tokens", MAX_TOKENS_PER_SUMMARY))
        return input_tokens + output_tokens

    def split_jsonl_by_tokens(self,
                              src_path,
                              out_dir,
                              target_tokens=TARGET_BATCH_TOKENS):
        """JSONL 파일을 토큰 제한에 맞게 분할"""
        parts = []
        buffer = []
        running_tokens = 0
        part_idx = 1

        base_name = os.path.basename(src_path).replace('.jsonl', '')

        with open(src_path, "r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                obj = json.loads(line)
                tokens = self.estimate_request_tokens(obj)

                if running_tokens + tokens > target_tokens and buffer:
                    part_path = os.path.join(
                        out_dir, f"{base_name}_part_{part_idx:03d}.jsonl")
                    with open(part_path, "w", encoding="utf-8") as w:
                        for x in buffer:
                            w.write(json.dumps(x, ensure_ascii=False) + "\n")
                    parts.append(part_path)
                    buffer = []
                    running_tokens = 0
                    part_idx += 1

                buffer.append(obj)
                running_tokens += tokens

        if buffer:
            part_path = os.path.join(out_dir,
                                     f"{base_name}_part_{part_idx:03d}.jsonl")
            with open(part_path, "w", encoding="utf-8") as w:
                for x in buffer:
                    w.write(json.dumps(x, ensure_ascii=False) + "\n")
            parts.append(part_path)

        return parts

    def upload_and_create_batch(self, requests_file):
        """배치 파일 업로드 및 배치 작업 생성"""
        with open(requests_file, "rb") as f:
            files = {
                "file":
                (os.path.basename(requests_file), f, "application/jsonl"),
                "purpose": (None, "batch")
            }
            r = requests.post(
                f"{API_BASE}/files",
                headers={"Authorization": f"Bearer {self.api_key}"},
                files=files,
                timeout=60)
            r.raise_for_status()
            input_file_id = r.json()["id"]

        payload = {
            "input_file_id": input_file_id,
            "endpoint": "/v1/chat/completions",
            "completion_window": COMPLETION_WINDOW,
            "metadata": {
                "job": "cluster summaries"
            }
        }
        r2 = requests.post(f"{API_BASE}/batches",
                           headers=self.headers,
                           json=payload,
                           timeout=60)
        r2.raise_for_status()
        batch = r2.json()

        return {
            "batch_id": batch["id"],
            "input_file_id": input_file_id,
            "status": batch["status"],
            "created_at": batch.get("created_at"),
            "expires_at": batch.get("expires_at")
        }

    def check_batch_status(self, batch_id):
        """배치 작업 상태 확인"""
        r = requests.get(f"{API_BASE}/batches/{batch_id}",
                         headers=self.headers,
                         timeout=30)
        r.raise_for_status()
        batch = r.json()

        return {
            "batch_id": batch["id"],
            "status": batch["status"],
            "request_counts": batch.get("request_counts", {}),
            "output_file_id": batch.get("output_file_id"),
            "error_file_id": batch.get("error_file_id"),
            "completed_at": batch.get("completed_at"),
            "failed_at": batch.get("failed_at")
        }

    def download_batch_results(self, output_file_id, output_path):
        """배치 결과 다운로드"""
        r = requests.get(f"{API_BASE}/files/{output_file_id}/content",
                         headers=self.headers,
                         timeout=120)
        r.raise_for_status()

        with open(output_path, "wb") as f:
            f.write(r.content)

        results = []
        with open(output_path, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    results.append(json.loads(line))

        return results

    def parse_batch_results(self, results):
        """배치 결과를 파싱하여 출처/클러스터별로 정리"""
        # 출처 이름 정규화 매핑
        SOURCE_NAME_MAP = {
            'nejm': 'NEJM',
            'who': 'WHO',
            'medrxiv': 'medRxiv',
            'ecdc': 'ECDC',
            'cdc': 'CDC',
            'pubmed': 'PubMed',
            'bmj': 'BMJ',
            'jmc': 'JMCR',
            'idsa': 'IDSA',
            'virology': 'Virology Blog'
        }

        summaries = []

        for result in results:
            custom_id = result.get("custom_id", "")
            match = re.match(r"src_(.+?)__cluster_(\d+)__chunk_(\d+)",
                             custom_id)
            if not match:
                continue

            source_raw = match.group(1).replace("-", "_").lower()
            # 매핑 테이블에서 찾거나, 없으면 Title Case로 변환
            source = SOURCE_NAME_MAP.get(
                source_raw,
                match.group(1).replace("-", " ").title())
            cluster = int(match.group(2))
            chunk = int(match.group(3))

            response = result.get("response", {})
            body = response.get("body", {})
            choices = body.get("choices", [])

            if choices:
                content = choices[0].get("message", {}).get("content", "")
                summaries.append({
                    "source": source,
                    "cluster": cluster,
                    "chunk": chunk,
                    "summary": content
                })

        return summaries

    def aggregate_source_summaries(self,
                                   summaries,
                                   max_sections_per_source=3,
                                   max_words_per_section=200):
        """출처별로 요약을 집계 - 클러스터 구분 없이 출처별로 통합"""
        from collections import defaultdict

        # 출처별로 직접 그룹핑 (클러스터 구분 없이)
        per_source_raw = defaultdict(list)

        for item in summaries:
            source = item["source"]
            per_source_raw[source].append(item["summary"])

        # 출처별로 모든 청크를 하나로 통합
        per_source = {}
        for source, all_chunks in per_source_raw.items():
            # 모든 청크(클러스터+청크 구분 없이)를 통합
            all_contents = []
            for text in all_chunks:
                # 반복 제목 제거
                cleaned = re.sub(
                    r'^#{1,3}\s*(공중\s*보건\s*위기\s*신호\s*분석\s*보고서|의료\s*데이터\s*분석\s*보고서|보고서)[:\s]*.*?\n',
                    '',
                    text,
                    flags=re.MULTILINE)
                
                # 반복되는 섹션 헤더 패턴 제거
                cleaned = re.sub(
                    r'^#{1,3}\s*\d+\.\s*[^:\n]*[:：]\s*\n',
                    '',
                    cleaned,
                    flags=re.MULTILINE)
                
                # "(a)", "(b)" 같은 서브 헤더도 간소화
                cleaned = re.sub(
                    r'^\*\*\([a-z]\)\s*[^:：]*[:：]\*\*\s*',
                    '• ',
                    cleaned,
                    flags=re.MULTILINE)
                
                cleaned = cleaned.strip()
                if cleaned:
                    all_contents.append(cleaned)
            
            # 출처별로 모든 청크를 하나로 합침 후 LLM으로 재요약
            if all_contents:
                unified_text = "\n\n".join(all_contents)
                
                # LLM으로 재요약하여 깔끔한 통합 보고서 생성
                print(f"   🔄 [{source}] 청크 {len(all_contents)}개를 통합 보고서로 재요약 중...")
                final_summary = self._summarize_source_final(source, unified_text)
                per_source[source] = final_summary

        # compact_blocks는 종합 분석용 (기존 로직 유지)
        compact_blocks = []
        for source, unified_text in per_source.items():
            # 너무 긴 경우 단어 수 제한
            clipped = self._clip_words(
                unified_text, max_sections_per_source * max_words_per_section)
            block = f"### SOURCE={source}\n{clipped}"
            compact_blocks.append(block)

        return {
            "per_source": dict(per_source),
            "compact_blocks": compact_blocks
        }

    def _clip_words(self, text, n):
        """텍스트를 단어 수로 제한"""
        words = text.split()
        return " ".join(words[:n])
    
    def _summarize_source_final(self, source_name, all_chunks_text):
        """소스별 청크 결과를 하나의 깔끔한 통합 보고서로 재요약"""
        import time
        
        prompt = self.PROMPT_SOURCE_FINAL_SUMMARY.format(source_name=source_name)
        
        # 토큰 수 확인 (너무 길면 자르기)
        max_input_tokens = 100000  # GPT-4 turbo 입력 제한
        tokens = self.count_tokens(all_chunks_text)
        
        if tokens > max_input_tokens:
            print(f"      ⚠️  [{source_name}] 입력 토큰 {tokens}개 초과, {max_input_tokens}개로 제한")
            # 단어 기준으로 대략 제한
            words = all_chunks_text.split()
            max_words = int(max_input_tokens / 1.3)  # 토큰/단어 비율 고려
            all_chunks_text = " ".join(words[:max_words])
        
        payload = {
            "model": CHAT_MODEL,
            "messages": [
                {
                    "role": "system",
                    "content": "당신은 의료 문헌 분석 전문가입니다. 반드시 한국어로 응답하세요."
                },
                {
                    "role": "user",
                    "content": f"{prompt}\n\n---\n\n{all_chunks_text}"
                }
            ],
            "temperature": 0.2,
            "max_tokens": 2000  # 최종 요약은 2000 토큰 이내
        }
        
        try:
            r = requests.post(f"{API_BASE}/chat/completions",
                              headers=self.headers,
                              json=payload,
                              timeout=180)
            r.raise_for_status()
            content = r.json()["choices"][0]["message"]["content"]
            print(f"      ✅ [{source_name}] 통합 보고서 생성 완료 ({len(content)} chars)")
            time.sleep(0.5)  # API rate limit 방지
            return content
        except Exception as e:
            print(f"      ❌ [{source_name}] LLM 재요약 실패: {e}")
            # 실패 시 원본 텍스트 반환 (fallback)
            return all_chunks_text
