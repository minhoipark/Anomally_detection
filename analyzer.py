import pandas as pd
import json
import re
import os
from datetime import datetime
import nltk
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer, CountVectorizer
from sklearn.decomposition import LatentDirichletAllocation
import logging
from openai import OpenAI

# --- 1. 초기 설정 및 로깅 ---
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# --- 2. 라이브러리 가용성 확인 (Lazy Import) ---
# KeyBERT와 BERTopic은 실제 사용 시점에 로드하여 앱 시작 시간 단축
KEYBERT_AVAILABLE = True
BERTOPIC_AVAILABLE = True

def _get_keybert():
    """KeyBERT 인스턴스를 lazy import로 반환"""
    try:
        from keybert import KeyBERT
        logger.info("✅ KeyBERT 라이브러리를 로드했습니다.")
        return KeyBERT()
    except ImportError:
        logger.warning("⚠️ KeyBERT 라이브러리를 찾을 수 없습니다. (설치: pip install keybert)")
        return None

def _get_bertopic(**kwargs):
    """BERTopic 인스턴스를 lazy import로 반환"""
    try:
        from bertopic import BERTopic
        logger.info("✅ BERTopic 라이브러리를 로드했습니다.")
        return BERTopic(**kwargs)
    except ImportError:
        logger.warning("⚠️ BERTopic 라이브러리를 찾을 수 없습니다. (설치: pip install bertopic)")
        return None

# --- 3. 불용어 목록 정의 (Jupyter Notebook 기반) ---
try:
    from nltk.corpus import stopwords
    nltk_stopwords = set(stopwords.words('english'))
except LookupError:
    logger.info("NLTK 불용어를 다운로드합니다...")
    nltk.download('stopwords', quiet=True)
    from nltk.corpus import stopwords
    nltk_stopwords = set(stopwords.words('english'))

# [수정] Jupyter Notebook의 불용어 목록을 그대로 사용
custom_stop_words = set(ENGLISH_STOP_WORDS) | nltk_stopwords | {
    'study', 'research', 'analysis', 'result', 'results', 'method', 'methods',
    'data', 'conclusion', 'background', 'objective', 'purpose', 'aim', 'aims',
    'introduction', 'discussion', 'paper', 'article', 'journal', 'publication',
    'abstract', 'title', 'author', 'authors', 'university', 'department',
    'doi', 'pubmed', 'pmid', 'isbn', 'issn', 'vol', 'volume', 'issue',
    'pp', 'pages', 'page', 'fig', 'figure', 'table', 'et', 'al', 'etc',
    'ie', 'eg', 'vs', 'via', 'also', 'however', 'therefore', 'thus',
    'furthermore', 'moreover', 'additionally', 'respectively', 'particularly',
    'especially', 'specifically', 'generally', 'overall', 'total', 'number',
    'level', 'levels', 'time', 'year', 'years', 'month', 'months', 'day', 'days',
    'case', 'cases', 'report', 'reports', 'left', 'right', 'high', 'low',
    'large', 'small', 'new', 'old', 'good', 'bad', 'long', 'short',
    'first', 'second', 'third', 'last', 'next', 'previous', 'single', 'multiple',
    'significant', 'important', 'major', 'minor', 'common', 'rare',
    'different', 'similar', 'same', 'other', 'various', 'several',
    'potential', 'possible', 'likely', 'unlikely', 'present', 'absent',
    'use', 'used', 'using', 'show', 'showed', 'shown', 'find', 'found',
    'indicate', 'suggest', 'demonstrated', 'observed', 'reported',
    'patient', 'patients', 'treatment', 'treatments', 'disease', 'diseases',
    'diagnosis', 'diagnostic', 'clinical', 'medical', 'health', 'care',
    'therapy', 'therapeutic', 'intervention', 'procedure', 'procedures',
    'hospital', 'clinic', 'doctor', 'physician', 'nurse', 'staff',
    'condition', 'conditions', 'symptom', 'symptoms', 'sign', 'signs',
    'test', 'tests', 'testing', 'examination', 'exam', 'screening',
    'surgery', 'surgical', 'operation', 'drug', 'drugs', 'medication',
    'medicine', 'dose', 'dosage', 'administration', 'prescription',
    'admission', 'discharge', 'follow', 'followup',
    'outcome', 'outcomes', 'prognosis', 'recovery', 'improvement',
    'complication', 'complications', 'adverse', 'side', 'effect', 'effects',
    'risk', 'risks', 'factor', 'factors', 'associated', 'related',
    'group', 'groups', 'control', 'controls', 'baseline', 'normal',
    'abnormal', 'positive', 'negative', 'value', 'values', 'mean',
    'age', 'aged', 'male', 'female', 'men', 'women', 'adult', 'adults',
    'child', 'children', 'pediatric', 'elderly', 'old', 'young',
    'pubmed', 'medrxiv', 'bmj', 'nejm', 'who', 'jmcr', 'cdc', 'ecdc', 'virologyblog', 'idsa',
    'https', 'http', 'www', 'com', 'org', 'doi', 'scholar', 'google', 'search', 'preprint',
    'published', 'license', 'copyright', 'holder', 'reports', 'note', 'review', 'reviews',
    'institute', 'dr', 'drph', 'md', 'phd', 'email', 'tel', 'mmwr', 'supplemental',
    'revealed', 'performed', 'presented', 'presentation', 'september', 'version',
    'peer', 'certified', 'posted', 'funder', 'perpetuity', 'granted', 'display',
    'available', 'literature', 'management', 'mg', 'non', 'based', 'type', 'including', 'read',
    'world', 'view', 'cm'
}
custom_stop_words_list = list(custom_stop_words)


# --- 4. 데이터 로드 및 전처리 함수 ---
def load_and_prepare_data(filepath, title_weight=3, abstract_weight=2, full_text_weight=1):
    """단일 JSON 파일을 로드하고 전처리합니다."""
    try:
        df = pd.read_json(filepath)
        logger.info(f"'{filepath}'에서 {len(df)}개 문서를 성공적으로 불러왔습니다.")
        for col in ['title', 'abstract', 'full_text']:
            if col not in df.columns: df[col] = ''
            df[col] = df[col].fillna('')

        df['weighted_text'] = (df['title'] + ' ') * title_weight + \
                              (df['abstract'] + ' ') * abstract_weight + \
                              (df['full_text'] + ' ') * full_text_weight

        def preprocess_text(text):
            text = text.lower()
            text = re.sub(r'[^a-zA-Z\s]', ' ', text)
            text = re.sub(r'\s+', ' ', text).strip()
            return text

        df['text_cleaned'] = df['weighted_text'].apply(preprocess_text)
        return df
    except Exception as e:
        logger.error(f"데이터 로딩 중 오류 발생: {e}")
        return None

# --- 5. 분석 방법별 함수 ---

def analyze_tfidf(df, top_n=50):
    """TF-IDF 키워드 분석 (Notebook 로직)"""
    logger.info("TF-IDF 분석을 시작합니다...")
    try:
        vectorizer = TfidfVectorizer(
            stop_words=custom_stop_words_list,
            max_df=0.85,
            min_df=2
        )
        tfidf_matrix = vectorizer.fit_transform(df['text_cleaned'])
        sum_tfidf = tfidf_matrix.sum(axis=0)
        words = vectorizer.get_feature_names_out()

        top_keywords = sorted(zip(words, sum_tfidf.tolist()[0]), key=lambda x: x[1], reverse=True)

        return [{'keyword': kw, 'score': float(score)} for kw, score in top_keywords[:top_n]]
    except Exception as e:
        logger.error(f"TF-IDF 분석 실패: {e}")
        return []

def analyze_keybert(df, top_n=100, batch_size=1000):
    """KeyBERT 키워드 분석 (배치 임베딩으로 전체 데이터 고속 분석)"""
    if not KEYBERT_AVAILABLE:
        return []
    logger.info(f"KeyBERT 분석을 시작합니다... (전체 {len(df)}개 문서를 {batch_size}개씩 배치 임베딩)")
    try:
        from sentence_transformers import SentenceTransformer
        
        kw_model = _get_keybert()
        if kw_model is None:
            logger.error("KeyBERT 로드 실패")
            return []
        sentence_model = SentenceTransformer('all-MiniLM-L6-v2')
        keyword_scores = {}
        
        # 배치로 나눠서 처리 (진짜 배치 임베딩)
        total_batches = (len(df) + batch_size - 1) // batch_size
        for i in range(0, len(df), batch_size):
            batch_num = i // batch_size + 1
            batch_df = df.iloc[i:i+batch_size]
            
            # 짧은 문서 필터링
            valid_docs = []
            valid_indices = []
            for idx, row in batch_df.iterrows():
                doc_text = row['text_cleaned']
                if len(doc_text.strip()) >= 50:
                    valid_docs.append(doc_text)
                    valid_indices.append(idx)
            
            if not valid_docs:
                continue
                
            logger.info(f"KeyBERT 배치 {batch_num}/{total_batches} 처리 중... ({len(valid_docs)}개 유효 문서)")
            
            try:
                # 진짜 배치 임베딩: 전체 문서를 한번에 임베딩
                logger.info(f"  → 배치 임베딩 시작 ({len(valid_docs)}개 문서)")
                doc_embeddings = sentence_model.encode(valid_docs, show_progress_bar=False)
                logger.info(f"  → 배치 임베딩 완료, 키워드 추출 시작")
                
                # 각 문서별로 키워드 추출 (임베딩은 재사용)
                for idx, doc in enumerate(valid_docs):
                    keywords = kw_model.extract_keywords(
                        doc,
                        keyphrase_ngram_range=(1, 2),
                        stop_words=custom_stop_words_list,
                        top_n=20,
                        doc_embeddings=doc_embeddings[idx:idx+1]  # 해당 문서의 임베딩만 전달
                    )
                    
                    for kw, score in keywords:
                        if kw in keyword_scores:
                            keyword_scores[kw] += score
                        else:
                            keyword_scores[kw] = score
                
                logger.info(f"  → 배치 {batch_num} 키워드 추출 완료")
                            
            except Exception as e:
                logger.warning(f"배치 {batch_num} 키워드 추출 실패: {e}")
                continue
        
        # 점수 기준으로 정렬하여 상위 top_n 반환
        sorted_keywords = sorted(keyword_scores.items(), key=lambda x: x[1], reverse=True)[:top_n]
        logger.info(f"KeyBERT 분석 완료: 총 {len(keyword_scores)}개 키워드 중 상위 {len(sorted_keywords)}개 반환")
        return [{'keyword': kw, 'score': float(score)} for kw, score in sorted_keywords]
    except Exception as e:
        logger.error(f"KeyBERT 분석 실패: {e}")
        return []

def analyze_lda(df, n_topics=10, n_words=10):
    """LDA 토픽 모델링 (Notebook 로직)"""
    logger.info("LDA 토픽 모델링을 시작합니다...")
    try:
        vectorizer = CountVectorizer(
            max_features=1000,
            min_df=5,
            max_df=0.85,
            stop_words=custom_stop_words_list,
            ngram_range=(1, 2)
        )
        count_matrix = vectorizer.fit_transform(df['text_cleaned'])
        feature_names = vectorizer.get_feature_names_out()

        lda_model = LatentDirichletAllocation(
            n_components=n_topics,
            random_state=42,
            max_iter=10,
            learning_method='online',
            learning_offset=50.
        )
        lda_model.fit(count_matrix)

        topics = []
        for topic_idx, topic_weights in enumerate(lda_model.components_):
            top_words_idx = topic_weights.argsort()[:-n_words-1:-1]
            top_words = [feature_names[i] for i in top_words_idx]
            topics.append({'topic_id': topic_idx + 1, 'keywords': top_words})
        return topics
    except Exception as e:
        logger.error(f"LDA 분석 실패: {e}")
        return []

def analyze_bertopic(df, min_topic_size=None):
    """BERTopic 토픽 모델링 (전체 데이터 분석)"""
    if not BERTOPIC_AVAILABLE:
        return []
    logger.info(f"BERTopic 분석을 시작합니다... (전체 {len(df)}개 문서 분석)")
    try:
        if min_topic_size is None:
            min_topic_size = max(5, len(df) // 100)

        vectorizer_model = CountVectorizer(stop_words=custom_stop_words_list, min_df=2)
        topic_model = _get_bertopic(
            language="english",
            min_topic_size=min_topic_size,
            vectorizer_model=vectorizer_model,
        )
        if topic_model is None:
            logger.error("BERTopic 로드 실패")
            return []

        # 전체 데이터로 토픽 모델링
        logger.info(f"BERTopic fit_transform 실행 중... (min_topic_size={min_topic_size})")
        topics, _ = topic_model.fit_transform(list(df['text_cleaned']))

        bertopic_results = []
        for topic_id in sorted(list(set(topics))):
            if topic_id == -1: continue # Outlier는 제외
            keywords = topic_model.get_topic(topic_id)
            if keywords:
                bertopic_results.append({
                    'topic_id': topic_id + 1,
                    'keywords': [kw for kw, score in keywords]
                })
        logger.info(f"BERTopic 분석 완료: {len(bertopic_results)}개 토픽 발견")
        return bertopic_results
    except Exception as e:
        logger.error(f"BERTopic 분석 실패: {e}")
        return []


# --- 6. LLM 기반 해석 함수 (Jupyter Notebook 프롬프트 사용) ---

def generate_llm_analysis(analysis_name, analysis_data, client):
    """각 분석 결과에 대해 Notebook의 프롬프트를 사용하여 LLM 해석을 생성합니다."""
    if not analysis_data:
        return f"{analysis_name} 분석 결과가 없어 LLM 해석을 건너뜁니다."

    logger.info(f"'{analysis_name}' 결과에 대한 LLM 해석을 생성합니다...")

    prompt = ""
    if analysis_name == "TF-IDF":
        keyword_summary = "\n".join([f"{res['keyword']}: {res['score']:.4f}" for res in analysis_data])
        prompt = f"""다음은 의학 연구 문헌들을 TF-IDF로 분석해 얻은 상위 키워드와 점수입니다.
이 키워드들이 어떤 주제를 시사하는지, 핵심 트렌드는 무엇인지 한국어로 설명해 주세요.
가능하다면 연구 주제, 임상적 의미, 향후 활용 가능성 등을 요약해 주세요.

키워드와 점수:
{keyword_summary}"""

    elif analysis_name == "KeyBERT":
        keyword_summary = "\n".join([f"{res['keyword']}: 총점 {res['score']:.3f}" for res in analysis_data])
        prompt = f"""다음은 KeyBERT로 추출한 상위 키워드입니다. 각 키워드의 총 스코어를 참고해
연구 주제, 임상적 시사점, 기술 트렌드, 향후 과제를 한국어로 분석해 주세요.

키워드 요약:
{keyword_summary}"""

    elif analysis_name == "LDA":
        topic_summary_text = "\n".join([f"Topic {res['topic_id']}: 주요단어={', '.join(res['keywords'])}" for res in analysis_data])
        prompt = f"""아래는 LDA 토픽 모델링 결과 요약입니다.
각 토픽의 주요 단어를 참고하여 모든 토픽을 빠짐없이 한국어로 해석해 주세요.
결과는 Markdown 표 형식으로 작성하고, 열은 '토픽', '토픽 의미 요약', '주요 키워드(영문/국문)' 순으로 해주세요.

LDA 토픽 요약:
{topic_summary_text}"""

    elif analysis_name == "BERTopic":
        topic_summary_text = "\n".join([f"Topic {res['topic_id']}: 주요단어={', '.join(res['keywords'])}" for res in analysis_data])
        prompt = f"""아래는 BERTopic 토픽 모델링 결과 요약입니다.
각 토픽의 주요 단어를 참고하여 모든 토픽을 빠짐없이 한국어로 해석해 주세요.
결과는 Markdown 표 형식으로 작성하고, 열은 '토픽', '토픽 의미 요약', '주요 키워드(영문/국문)' 순으로 해주세요.

BERTopic 토픽 요약:
{topic_summary_text}"""

    else:
        return "알 수 없는 분석 방법입니다."

    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": "당신은 의학·바이오 분야 데이터를 분석해 한국어로 통찰을 제공하는 전문 분석가입니다."},
                {"role": "user", "content": prompt}
            ],
            max_tokens=1500,
            temperature=0.2
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f"{analysis_name} LLM 분석 실패: {e}")
        return f"LLM 분석 중 오류 발생: {e}"

# --- 7. 메인 실행 함수 ---
def run_complete_analysis(filepath, output_dir='analysis_results', openai_api_key=None, methods=None):
    """전체 분석 파이프라인을 실행하고 결과를 JSON으로 저장합니다."""

    # OpenAI 클라이언트 초기화 (선택사항)
    client = None
    if openai_api_key:
        try:
            # API 키 형식 검증
            if not openai_api_key.startswith('sk-'):
                logger.warning(f"⚠️ OpenAI API 키 형식이 올바르지 않습니다 (sk-로 시작해야 함). LLM 해석 없이 계속합니다.")
                client = None
            else:
                client = OpenAI(api_key=openai_api_key)
                logger.info("✅ OpenAI API 키가 설정되었습니다. LLM 해석이 포함됩니다.")
        except Exception as e:
            import traceback
            error_detail = traceback.format_exc()
            logger.error(f"⚠️ OpenAI 클라이언트 초기화 실패:\n{error_detail}")
            logger.warning(f"LLM 해석 없이 계속합니다.")
            client = None
    else:
        logger.info("ℹ️ OpenAI API 키가 없습니다. LLM 해석 없이 분석을 진행합니다.")

    os.makedirs(output_dir, exist_ok=True)

    # filepath가 리스트인 경우 처리 (여러 파일)
    if isinstance(filepath, list):
        if len(filepath) == 0:
            return {'error': '분석할 파일이 없습니다.'}
        elif len(filepath) == 1:
            filepath = filepath[0]
            df = load_and_prepare_data(filepath)
        else:
            # 여러 파일을 병합
            all_data = []
            for fp in filepath:
                try:
                    temp_df = pd.read_json(fp)
                    all_data.append(temp_df)
                except Exception as e:
                    logger.warning(f"파일 로드 실패 ({fp}): {e}")
            
            if not all_data:
                return {'error': '데이터를 로드할 수 없습니다.'}
            
            # 병합 후 전처리 적용
            df = pd.concat(all_data, ignore_index=True)
            
            # 필수 컬럼 확인 및 추가
            for col in ['title', 'abstract', 'full_text']:
                if col not in df.columns:
                    df[col] = ''
                df[col] = df[col].fillna('')
            
            # weighted_text 생성
            df['weighted_text'] = (df['title'] + ' ') * 3 + \
                                  (df['abstract'] + ' ') * 2 + \
                                  (df['full_text'] + ' ') * 1
            
            # text_cleaned 생성
            def preprocess_text(text):
                text = text.lower()
                text = re.sub(r'[^a-zA-Z\s]', ' ', text)
                text = re.sub(r'\s+', ' ', text).strip()
                return text
            
            df['text_cleaned'] = df['weighted_text'].apply(preprocess_text)
    else:
        df = load_and_prepare_data(filepath)
    
    if df is None:
        return {'error': '데이터를 로드할 수 없습니다.'}

    all_results = {
        'metadata': {
            'source_file': filepath,
            'total_documents': len(df),
            'analysis_timestamp': datetime.now().isoformat()
        },
        'analysis_results': {}
    }

    # 각 분석 실행 및 LLM 해석
    analyses_to_run = {
        "tfidf": ("TF-IDF", analyze_tfidf),
        "keybert": ("KeyBERT", analyze_keybert),
        "lda": ("LDA", analyze_lda),
        "bertopic": ("BERTopic", analyze_bertopic),
    }

    # methods 파라미터가 있으면 선택된 메서드만 실행
    if methods:
        # 소문자 메서드 이름을 소문자 키로 매핑
        methods_lower = [m.lower() for m in methods]
        analyses_to_run = {k: v for k, v in analyses_to_run.items() if k in methods_lower}

    for method_key, (display_name, func) in analyses_to_run.items():
        logger.info(f"🔬 {display_name} 분석 시작...")
        result_data = func(df)
        
        # LLM 해석 (OpenAI 클라이언트가 있을 때만)
        if client:
            llm_interpretation = generate_llm_analysis(display_name, result_data, client)
        else:
            llm_interpretation = "OpenAI API 키가 설정되지 않아 LLM 해석을 생략했습니다."
        
        all_results['analysis_results'][method_key] = {
            'method_name': display_name,
            'raw_results': result_data,
            'llm_interpretation': llm_interpretation
        }
        logger.info(f"✅ {display_name} 분석 완료")

    # 최종 결과 저장
    output_filename = os.path.join(output_dir, f"comprehensive_analysis_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json")
    with open(output_filename, 'w', encoding='utf-8') as f:
        json.dump(all_results, f, ensure_ascii=False, indent=4)

    logger.info(f"🎉 모든 분석 완료! 최종 결과가 '{output_filename}'에 저장되었습니다.")
    
    # 결과 데이터와 파일명 반환
    all_results['_filename'] = os.path.basename(output_filename)
    return all_results


# --- 8. 스크립트 실행 ---
if __name__ == '__main__':
    # 🚨 사용 전 설정 🚨
    # 1. OpenAI API 키를 환경 변수 'OPENAI_API_KEY'에 설정하거나 아래 변수에 직접 할당하세요.
    API_KEY = os.getenv("OPENAI_API_KEY", "YOUR_API_KEY_HERE")

    # 2. 분석할 JSON 파일 경로를 지정하세요.
    FILE_PATH = '/data1/vivamine/AI_anomaly/merged_data analysis.json'

    # 3. 결과가 저장될 디렉토리 이름을 지정하세요.
    OUTPUT_DIR = f"analysis_results_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

    if API_KEY == "YOUR_API_KEY_HERE":
        print("🚨 경고: OpenAI API 키를 설정해야 LLM 분석이 가능합니다.")
    else:
        run_complete_analysis(
            filepath=FILE_PATH,
            output_dir=OUTPUT_DIR,
            openai_api_key=API_KEY
        )