from flask import Flask, request, jsonify, send_from_directory, render_template, make_response
from flask_cors import CORS
from datetime import datetime
import json
import os
import threading
from pathlib import Path
import time
import logging
import fcntl
import analyzer
import llm_analyzer
import github_reporter
import surveillance_service

app = Flask(__name__, static_folder='static', template_folder='templates')
CORS(app, resources={r"/api/*": {"origins": "*"}}, supports_credentials=False)

# 로깅 설정
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# 캐시 버스팅을 위한 버전 (서버 시작 시간 기반)
CACHE_VERSION = str(int(time.time()))

DATA_DIR = Path('data')
DATA_DIR.mkdir(exist_ok=True)

ANALYSIS_DIR = Path('analysis_results')
ANALYSIS_DIR.mkdir(exist_ok=True)

LLM_ANALYSIS_DIR = Path('llm_analysis_results')
LLM_ANALYSIS_DIR.mkdir(exist_ok=True)

# 상태 파일 저장 디렉토리 (멀티워커 환경에서 상태 공유)
STATUS_DIR = Path('status')
STATUS_DIR.mkdir(exist_ok=True)

ANALYSIS_STATUS_FILE = STATUS_DIR / 'analysis_status.json'
LLM_STATUS_FILE = STATUS_DIR / 'llm_status.json'
COLLECTION_STATUS_FILE = STATUS_DIR / 'collection_status.json'

# 기본 상태 템플릿 (파일이 없을 때 사용)
DEFAULT_ANALYSIS_STATUS = {
    'running': False,
    'progress': 0,
    'message': '',
    'result_file': None
}

DEFAULT_LLM_STATUS = {
    'running': False,
    'progress': 0,
    'message': '',
    'batch_id': None,
    'batch_status': None,
    'result_file': None
}

DEFAULT_COLLECTION_STATUS = {
    'running': False,
    'progress': 0,
    'current_source': '',
    'message': '',
    'results': [],
    'start_time': None,
    'end_time': None,
    'session_id': None
}

# 파일 기반 상태 관리 함수들
def save_analysis_status(status):
    """Analysis 상태를 파일에 저장 (멀티워커 환경에서 공유)"""
    try:
        # 임시 파일에 쓰고 atomic rename으로 안전하게 저장
        import tempfile
        temp_fd, temp_path = tempfile.mkstemp(dir=STATUS_DIR, suffix='.tmp')
        try:
            with os.fdopen(temp_fd, 'w') as f:
                json.dump(status, f, ensure_ascii=False, indent=2)
            # Atomic rename (다른 워커가 truncated 파일을 읽지 않도록)
            os.replace(temp_path, ANALYSIS_STATUS_FILE)
        except:
            # 실패 시 임시 파일 삭제
            if os.path.exists(temp_path):
                os.unlink(temp_path)
            raise
        return True
    except Exception as e:
        logger.error(f"상태 저장 실패: {e}", exc_info=True)
        return False

def load_analysis_status():
    """Analysis 상태를 파일에서 로드 (멀티워커 환경에서 공유)"""
    try:
        if not ANALYSIS_STATUS_FILE.exists():
            return DEFAULT_ANALYSIS_STATUS.copy()
        with open(ANALYSIS_STATUS_FILE, 'r') as f:
            # 파일 락 (동시 읽기 허용)
            fcntl.flock(f.fileno(), fcntl.LOCK_SH)
            status = json.load(f)
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            return status
    except Exception as e:
        logger.error(f"상태 로드 실패: {e}")
        return DEFAULT_ANALYSIS_STATUS.copy()

def save_llm_status(status):
    """LLM Analysis 상태를 파일에 저장 (멀티워커 환경에서 공유)"""
    try:
        # 임시 파일에 쓰고 atomic rename으로 안전하게 저장
        import tempfile
        temp_fd, temp_path = tempfile.mkstemp(dir=STATUS_DIR, suffix='.tmp')
        try:
            with os.fdopen(temp_fd, 'w') as f:
                json.dump(status, f, ensure_ascii=False, indent=2)
            # Atomic rename (다른 워커가 truncated 파일을 읽지 않도록)
            os.replace(temp_path, LLM_STATUS_FILE)
        except:
            # 실패 시 임시 파일 삭제
            if os.path.exists(temp_path):
                os.unlink(temp_path)
            raise
        return True
    except Exception as e:
        logger.error(f"LLM 상태 저장 실패: {e}", exc_info=True)
        return False

def load_llm_status():
    """LLM Analysis 상태를 파일에서 로드 (멀티워커 환경에서 공유)"""
    try:
        if not LLM_STATUS_FILE.exists():
            return DEFAULT_LLM_STATUS.copy()
        with open(LLM_STATUS_FILE, 'r') as f:
            # 파일 락 (동시 읽기 허용)
            fcntl.flock(f.fileno(), fcntl.LOCK_SH)
            status = json.load(f)
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            return status
    except Exception as e:
        logger.error(f"LLM 상태 로드 실패: {e}")
        return DEFAULT_LLM_STATUS.copy()

def reset_collection_status(new_status):
    """Collection 상태를 완전히 초기화 (새 수집 시작 시 사용, 락 보장)"""
    import tempfile
    lock_file = STATUS_DIR / 'collection_status.lock'
    
    try:
        with open(lock_file, 'w') as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                # 기본값과 병합하여 모든 필드 보장
                full_status = DEFAULT_COLLECTION_STATUS.copy()
                full_status.update(new_status)
                
                temp_fd, temp_path = tempfile.mkstemp(dir=STATUS_DIR, suffix='.tmp')
                try:
                    with os.fdopen(temp_fd, 'w') as f:
                        json.dump(full_status, f, ensure_ascii=False, indent=2)
                    os.replace(temp_path, COLLECTION_STATUS_FILE)
                except:
                    if os.path.exists(temp_path):
                        os.unlink(temp_path)
                    raise
                return True
            finally:
                fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
    except Exception as e:
        logger.error(f"Collection 상태 초기화 실패: {e}", exc_info=True)
        return False

def load_collection_status():
    """Collection 상태를 파일에서 로드 (멀티워커 환경에서 공유, 락 보장)"""
    lock_file = STATUS_DIR / 'collection_status.lock'
    
    try:
        # 락 파일을 통해 공유 읽기 락 획득
        with open(lock_file, 'a+') as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_SH)
            try:
                if not COLLECTION_STATUS_FILE.exists():
                    return DEFAULT_COLLECTION_STATUS.copy()
                with open(COLLECTION_STATUS_FILE, 'r') as f:
                    status = json.load(f)
                    # 기본값과 병합하여 누락된 필드 보완
                    result = DEFAULT_COLLECTION_STATUS.copy()
                    result.update(status)
                    return result
            finally:
                fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
    except Exception as e:
        logger.error(f"Collection 상태 로드 실패: {e}")
        return DEFAULT_COLLECTION_STATUS.copy()

def update_collection_status(updates):
    """Collection 상태를 안전하게 업데이트 (read-modify-write with lock)"""
    import tempfile
    lock_file = STATUS_DIR / 'collection_status.lock'
    
    try:
        with open(lock_file, 'w') as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                # 현재 상태 로드 (실패 시 쓰기 중단)
                current = DEFAULT_COLLECTION_STATUS.copy()
                if COLLECTION_STATUS_FILE.exists():
                    try:
                        with open(COLLECTION_STATUS_FILE, 'r') as f:
                            saved = json.load(f)
                            current.update(saved)
                    except Exception as e:
                        logger.error(f"Collection 상태 읽기 실패, 쓰기 중단: {e}")
                        return None  # 읽기 실패 시 기존 파일 보존
                
                # 업데이트 적용
                current.update(updates)
                
                # 안전하게 저장
                temp_fd, temp_path = tempfile.mkstemp(dir=STATUS_DIR, suffix='.tmp')
                try:
                    with os.fdopen(temp_fd, 'w') as f:
                        json.dump(current, f, ensure_ascii=False, indent=2)
                    os.replace(temp_path, COLLECTION_STATUS_FILE)
                except:
                    if os.path.exists(temp_path):
                        os.unlink(temp_path)
                    raise
                
                return current
            finally:
                fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
    except Exception as e:
        logger.error(f"Collection 상태 업데이트 실패: {e}", exc_info=True)
        return None

def add_collection_result(result_item):
    """Collection 결과에 항목을 안전하게 추가 (lock 보장)"""
    import tempfile
    lock_file = STATUS_DIR / 'collection_status.lock'
    
    try:
        with open(lock_file, 'w') as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                current = DEFAULT_COLLECTION_STATUS.copy()
                if COLLECTION_STATUS_FILE.exists():
                    try:
                        with open(COLLECTION_STATUS_FILE, 'r') as f:
                            saved = json.load(f)
                            current.update(saved)
                    except Exception as e:
                        logger.error(f"Collection 상태 읽기 실패, 쓰기 중단: {e}")
                        return False  # 읽기 실패 시 기존 파일 보존
                
                # results 배열에 새 항목 추가
                if 'results' not in current or not isinstance(current['results'], list):
                    current['results'] = []
                current['results'].append(result_item)
                
                # 안전하게 저장
                temp_fd, temp_path = tempfile.mkstemp(dir=STATUS_DIR, suffix='.tmp')
                try:
                    with os.fdopen(temp_fd, 'w') as f:
                        json.dump(current, f, ensure_ascii=False, indent=2)
                    os.replace(temp_path, COLLECTION_STATUS_FILE)
                except:
                    if os.path.exists(temp_path):
                        os.unlink(temp_path)
                    raise
                
                return True
            finally:
                fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
    except Exception as e:
        logger.error(f"Collection 결과 추가 실패: {e}", exc_info=True)
        return False

# 전역 변수는 더이상 사용하지 않음 (하위 호환성 유지를 위해 남겨둠)
analysis_status = DEFAULT_ANALYSIS_STATUS.copy()
llm_analysis_status = DEFAULT_LLM_STATUS.copy()

@app.route('/')
def index():
    rendered = render_template('index.html', cache_version=CACHE_VERSION)
    response = make_response(rendered)
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    return response

@app.route('/api/sources', methods=['GET'])
def get_sources():
    """사용 가능한 데이터 소스 목록 반환"""
    sources = [
        {'code': 'who', 'name': 'WHO', 'description': 'World Health Organization'},
        {'code': 'ecdc', 'name': 'ECDC', 'description': 'European CDC'},
        {'code': 'nejm', 'name': 'The New England Journal of Medicine (NEJM)', 'description': 'Medical Journal'},
        {'code': 'pubmed', 'name': 'PubMed', 'description': 'Medical Literature Database'},
        {'code': 'bmj', 'name': 'BMJ Case Report', 'description': 'British Medical Journal'},
        {'code': 'cdc', 'name': 'CDC', 'description': 'Centers for Disease Control'},
        {'code': 'medrxiv', 'name': 'medRxiv', 'description': 'Medical Preprints'},
        {'code': 'jmc', 'name': 'Journal of Medical Case Reports (JMCR)', 'description': 'Case Reports'},
        {'code': 'idsa', 'name': 'IDSA', 'description': 'Infectious Diseases Society'},
        {'code': 'virology', 'name': 'Virology Blog', 'description': 'Vincent Racaniello Virology Blog'},
    ]
    return jsonify(sources)

@app.route('/api/collect', methods=['POST'])
def start_collection():
    """데이터 수집 시작"""
    current_status = load_collection_status()
    
    if current_status['running']:
        return jsonify({'error': '이미 수집이 진행 중입니다'}), 400
    
    data = request.json
    sources = data.get('sources', [])
    start_date = data.get('start_date')
    end_date = data.get('end_date')
    keywords = data.get('keywords', '')
    
    if not sources or not start_date or not end_date:
        return jsonify({'error': '필수 입력값이 누락되었습니다'}), 400
    
    # 세션 ID 생성 (타임스탬프 기반)
    session_id = datetime.now().strftime('%Y%m%d_%H%M%S')
    session_dir = DATA_DIR / 'collections' / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    
    # 세션 메타데이터 저장
    metadata = {
        'session_id': session_id,
        'collected_at': datetime.now().isoformat(),
        'date_range': {
            'from': start_date,
            'to': end_date
        },
        'keywords': keywords,
        'sources': sources,
        'total_documents': 0,
        'description': f'{", ".join(sources)} 데이터 수집 ({start_date} ~ {end_date})'
    }
    
    with open(session_dir / 'info.json', 'w', encoding='utf-8') as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)
    
    new_status = {
        'running': True,
        'progress': 0,
        'current_source': '',
        'message': '수집 준비 중...',
        'results': [],
        'start_time': datetime.now().isoformat(),
        'end_time': None,
        'session_id': session_id
    }
    reset_collection_status(new_status)
    
    thread = threading.Thread(
        target=run_collection,
        args=(sources, start_date, end_date, keywords, session_id)
    )
    thread.daemon = True
    thread.start()
    
    return jsonify({'message': '데이터 수집이 시작되었습니다', 'status': new_status})

def merge_session_data(session_id):
    """세션 내 데이터 병합 (중복 제거)"""
    try:
        session_dir = DATA_DIR / 'collections' / session_id
        merged_file = session_dir / 'merged.json'
        
        all_articles = []
        seen_keys = set()
        
        # 세션 폴더 내 모든 JSON 파일 찾기
        json_files = list(session_dir.glob('**/*.json'))
        json_files = [f for f in json_files if f.name != 'info.json' and f.name != 'merged.json']
        
        for file_path in json_files:
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    
                # 소스명 추출 (세션 폴더 기준)
                relative_parts = file_path.relative_to(session_dir).parts
                source_name = relative_parts[0] if len(relative_parts) > 0 else 'UNKNOWN'
                
                # 리스트로 변환
                if isinstance(data, dict):
                    data = [data]
                elif not isinstance(data, list):
                    continue
                
                # 소스 정보 추가 + 중복 제거
                for article in data:
                    if isinstance(article, dict):
                        # 중복 체크 (title + date 기준)
                        title = article.get('title', article.get('Title', ''))
                        date = article.get('published_date', article.get('Published', article.get('date', '')))
                        unique_key = f"{source_name}:{title}:{date}"
                        
                        if unique_key not in seen_keys:
                            article['source'] = source_name
                            all_articles.append(article)
                            seen_keys.add(unique_key)
            
            except Exception as e:
                logger.error(f"병합 중 오류 ({file_path}): {e}", exc_info=True)
                continue
        
        # 병합 결과 저장
        with open(merged_file, 'w', encoding='utf-8') as f:
            json.dump(all_articles, f, ensure_ascii=False, indent=2)
        
        logger.info(f"세션 {session_id} 병합 완료: {len(all_articles)}개 문서 (중복 제거 완료)")
        return len(all_articles)
    
    except Exception as e:
        logger.error(f"세션 병합 실패 ({session_id}): {e}", exc_info=True)
        return 0

def run_collection(sources, start_date, end_date, keywords, session_id):
    """실제 데이터 수집 실행"""
    session_dir = DATA_DIR / 'collections' / session_id
    total_sources = len(sources)
    total_documents = 0
    
    for idx, source in enumerate(sources):
        try:
            # 진행 상태 업데이트 (트랜잭션으로 안전하게)
            update_collection_status({
                'current_source': source,
                'progress': int((idx / total_sources) * 100),
                'message': f'{source} 데이터 수집 중...'
            })
            
            result = collect_from_source(source, start_date, end_date, keywords, session_dir)
            
            total_documents += result.get('count', 0)
            
            # 결과 추가 (트랜잭션으로 안전하게)
            add_collection_result({
                'source': source,
                'status': 'success',
                'count': result.get('count', 0),
                'file': result.get('file', '')
            })
            
        except Exception as e:
            logger.error(f"수집 오류 ({source}): {e}", exc_info=True)
            add_collection_result({
                'source': source,
                'status': 'error',
                'error': str(e)
            })
    
    # 메타데이터 업데이트 (총 문서 수)
    info_file = session_dir / 'info.json'
    if info_file.exists():
        with open(info_file, 'r', encoding='utf-8') as f:
            metadata = json.load(f)
        metadata['total_documents'] = total_documents
        with open(info_file, 'w', encoding='utf-8') as f:
            json.dump(metadata, f, ensure_ascii=False, indent=2)
    
    # 완료 상태 저장 (트랜잭션으로 안전하게)
    update_collection_status({
        'running': False,
        'progress': 100,
        'message': '수집 완료',
        'end_time': datetime.now().isoformat()
    })

def collect_from_source(source, start_date, end_date, keywords, session_dir):
    """개별 소스에서 데이터 수집 (세션 폴더에 저장)"""
    from datetime import datetime as dt
    
    # 소스별 하위 폴더 생성
    source_dir = session_dir / source.upper()
    source_dir.mkdir(exist_ok=True)
    
    if source == 'who':
        from collectors.who_collector import collect_who_news
        df = collect_who_news(start_date, end_date, output_dir=str(source_dir))
        count = len(df) if not df.empty else 0
        
        # 통합 JSON 파일 찾기 (filtered 디렉토리에 생성됨)
        filtered_dirs = list(source_dir.glob('filtered_*'))
        if filtered_dirs:
            latest_dir = max(filtered_dirs, key=lambda p: p.stat().st_mtime)
            json_file = latest_dir / f"period_{start_date}_to_{end_date}.json"
            if json_file.exists():
                # 상대 경로 반환
                rel_path = json_file.relative_to(source_dir)
                return {'count': count, 'file': f'{source.upper()}/{rel_path}'}
        
        return {'count': count, 'file': f'{source.upper()}/who_news_{start_date}_to_{end_date}_full.xlsx'}
    
    elif source == 'cdc':
        from collectors.cdc_collector import EnhancedMMWRDataCollector
        collector = EnhancedMMWRDataCollector(start_date, end_date, output_dir=str(source_dir))
        result = collector.collect_reports()
        count = result if isinstance(result, int) else 0
        return {'count': count, 'file': f'{source.upper()}/mmwr_reports_{start_date}_to_{end_date}.json'}
    
    elif source == 'ecdc':
        from collectors.ecdc_collector import EnhancedECDCScraper
        start_dt = dt.strptime(start_date, '%Y-%m-%d')
        end_dt = dt.strptime(end_date, '%Y-%m-%d')
        collector = EnhancedECDCScraper(start_dt, end_dt, output_dir=str(source_dir))
        result = collector.run()
        count = len(result) if result else 0
        
        # JSON 파일 찾기 (save_results에서 생성됨)
        period = f"{start_date.replace('-', '')}_{end_date.replace('-', '')}"
        json_files = list(source_dir.glob(f'ecdc_enhanced_{period}_*.json'))
        if json_files:
            latest_json = max(json_files, key=lambda p: p.stat().st_mtime)
            return {'count': count, 'file': f'{source.upper()}/{latest_json.name}'}
        
        return {'count': count, 'file': f'{source.upper()}/ecdc_enhanced_{start_date}_{end_date}.json'}
    
    elif source == 'nejm':
        from collectors.nejm_collector import NEJMCompleteCollector
        collector = NEJMCompleteCollector(output_directory=str(source_dir))
        collector.start_date = dt.strptime(start_date, '%Y-%m-%d')
        collector.end_date = dt.strptime(end_date, '%Y-%m-%d')
        result = collector.collect_all_data()
        count = len(result) if result else 0
        base_filename = f"nejm_{start_date.replace('-', '')}_{end_date.replace('-', '')}"
        if result:
            collector.save_results(base_filename=base_filename)
            file_path = source_dir / f"{base_filename}.json"
            if file_path.exists():
                return {'count': count, 'file': f'{source.upper()}/{base_filename}.json'}
        return {'count': count, 'file': f'{source.upper()}/nejm_complete.json'}
    
    elif source == 'pubmed':
        from collectors.pubmed_collector import PubMedCaseReportCollector
        import shutil
        collector = PubMedCaseReportCollector(
            start_date.replace('-', '/'),
            end_date.replace('-', '/'),
            output_dir=str(source_dir)
        )
        collector.run()
        count = len(collector.papers) if hasattr(collector, 'papers') else 0
        
        # metadata 디렉토리의 통합 JSON을 루트로 복사
        metadata_dir = source_dir / 'metadata'
        if metadata_dir.exists():
            # case_reports JSON 파일 찾기
            json_files = list(metadata_dir.glob('pubmed_case_reports_*.json'))
            if json_files:
                # 가장 최근 파일 사용
                latest_json = max(json_files, key=lambda p: p.stat().st_mtime)
                # 루트에 복사 (간단한 이름으로)
                unified_filename = f"pubmed_case_reports_{start_date}_to_{end_date}.json"
                unified_path = source_dir / unified_filename
                shutil.copy2(latest_json, unified_path)
                return {'count': count, 'file': f'{source.upper()}/{unified_filename}'}
        
        return {'count': count, 'file': f'{source.upper()}/pubmed_{start_date}_to_{end_date}.json'}
    
    elif source == 'bmj':
        from collectors.bmj_collector import CompleteBMJCollector
        collector = CompleteBMJCollector(download_dir=str(source_dir))
        result = collector.collect_complete_dataset(start_date, end_date)
        count = len(result) if result else 0
        
        # 통합 JSON 파일 생성
        json_filename = f"bmj_collection_{start_date}_to_{end_date}.json"
        json_path = collector.save_to_json(json_filename)
        
        if json_path:
            return {'count': count, 'file': f'{source.upper()}/reports/{json_filename}'}
        return {'count': count, 'file': f'{source.upper()}/bmj_complete_collection.csv'}
    
    elif source == 'medrxiv':
        from collectors.medrxiv_collector import MedRxivCollector
        collector = MedRxivCollector(start_date, end_date, output_dir=str(source_dir))
        result = collector.collect_fulltext_data(start_date, end_date)
        count = len(result) if result else 0
        return {'count': count, 'file': f'{source.upper()}/medrxiv_data_{start_date}_to_{end_date}_final.json'}
    
    elif source == 'jmc':
        from collectors.jmc_collector import JMCRFullTextCollector
        collector = JMCRFullTextCollector(download_dir=str(source_dir))
        result = collector.collect_fulltext_data(start_date, end_date)
        count = len(result) if result else 0
        
        # 통합 JSON 파일 생성
        json_filename = f"jmcr_collection_{start_date}_to_{end_date}.json"
        json_path = collector.save_to_json(json_filename)
        
        if json_path:
            return {'count': count, 'file': f'{source.upper()}/{json_filename}'}
        return {'count': count, 'file': f'{source.upper()}/jmcr_fulltext_collection.csv'}
    
    elif source == 'idsa':
        from collectors.idsa_collector import UniversalIDSABlogCrawler
        crawler = UniversalIDSABlogCrawler()
        result = crawler.crawl_by_date_range(start_date, end_date, output_dir=str(source_dir))
        count = len(result) if result else 0
        
        # JSON 파일 찾기 (crawl_by_date_range에서 생성됨)
        json_files = list(source_dir.glob(f'idsa_blog_posts_{start_date}_to_{end_date}_*.json'))
        if json_files:
            latest_json = max(json_files, key=lambda p: p.stat().st_mtime)
            return {'count': count, 'file': f'{source.upper()}/{latest_json.name}'}
        
        return {'count': count, 'file': f'{source.upper()}/idsa_blog_posts_{start_date}_to_{end_date}.json'}
    
    elif source == 'virology':
        from collectors.virology_collector import main as virology_main
        start_dt = dt.strptime(start_date, '%Y-%m-%d')
        end_dt = dt.strptime(end_date, '%Y-%m-%d')
        categories = ['main', 'gertrud_rey', 'virology_posts', 'david_tuller']
        all_posts, category_results = virology_main(
            start_date=start_dt,
            end_date=end_dt,
            output_dir=str(source_dir),
            categories=categories,
            collection_method='rss',
            verbose=False
        )
        count = len(all_posts) if all_posts else 0
        
        # JSON 파일 찾기 (virology_main에서 생성됨)
        json_files = list(source_dir.glob(f'virology_posts_{start_date}_to_{end_date}_*.json'))
        if json_files:
            latest_json = max(json_files, key=lambda p: p.stat().st_mtime)
            return {'count': count, 'file': f'{source.upper()}/{latest_json.name}'}
        
        return {'count': count, 'file': f'{source.upper()}/virology_posts_{start_date}_to_{end_date}.json'}
    
    return {'count': 0, 'file': ''}

@app.route('/api/status', methods=['GET'])
def get_status():
    """현재 수집 상태 반환"""
    return jsonify(load_collection_status())

@app.route('/api/results', methods=['GET'])
def get_results():
    """수집 결과 목록 반환 (재귀적 스캔)"""
    results = []
    
    def scan_directory(directory, parent_path=''):
        """재귀적으로 디렉토리를 스캔하여 데이터 파일 찾기"""
        for item in directory.iterdir():
            if item.is_file() and item.suffix in ['.json', '.csv', '.xlsx']:
                relative_path = str(item.relative_to(DATA_DIR))
                source_name = relative_path.split('/')[0] if '/' in relative_path else relative_path
                
                results.append({
                    'source': source_name,
                    'file': item.name,
                    'path': relative_path,
                    'size': item.stat().st_size,
                    'created': datetime.fromtimestamp(item.stat().st_mtime).isoformat()
                })
            elif item.is_dir():
                scan_directory(item, str(item.relative_to(DATA_DIR)))
    
    if DATA_DIR.exists():
        scan_directory(DATA_DIR)
    
    return jsonify(sorted(results, key=lambda x: x['created'], reverse=True))

@app.route('/api/collections', methods=['GET'])
def get_collections():
    """수집 회차 목록 반환"""
    collections = []
    collections_dir = DATA_DIR / 'collections'
    
    if collections_dir.exists():
        for session_dir in sorted(collections_dir.iterdir(), reverse=True):
            if session_dir.is_dir():
                info_file = session_dir / 'info.json'
                merged_file = session_dir / 'merged.json'
                
                if info_file.exists():
                    with open(info_file, 'r', encoding='utf-8') as f:
                        metadata = json.load(f)
                    
                    # 병합 세션인지 확인
                    is_merged = session_dir.name.startswith('merged_')
                    
                    # 출처 정보 가져오기
                    sources = metadata.get('sources', [])
                    
                    # 병합 세션인데 sources가 비어있으면 처음 몇 개 문서에서 추출
                    if is_merged and not sources and merged_file.exists():
                        try:
                            with open(merged_file, 'r', encoding='utf-8') as f:
                                # 파일 시작 부분만 읽기 (최대 1MB)
                                content = f.read(1024 * 1024)
                                
                                # 간단한 정규표현식으로 source 추출
                                import re
                                source_matches = re.findall(r'"source"\s*:\s*"([^"]+)"', content)
                                if source_matches:
                                    sources = sorted(list(set(source_matches)))
                        except:
                            pass
                    
                    collections.append({
                        'session_id': metadata.get('session_id', session_dir.name),
                        'date': metadata.get('collected_at'),
                        'sources': sources,
                        'keywords': metadata.get('keywords', ''),
                        'date_range': metadata.get('date_range', {}),
                        'total_docs': metadata.get('total_documents', 0),
                        'has_merged': merged_file.exists(),
                        'description': metadata.get('description', ''),
                        'is_merged': is_merged  # 병합 세션 여부 추가
                    })
    
    return jsonify(collections)

@app.route('/api/llm-sessions', methods=['GET'])
def get_llm_sessions():
    """LLM 분석용 세션 목록 (병합 데이터 포함)"""
    sessions = []
    collections_dir = DATA_DIR / 'collections'
    
    if collections_dir.exists():
        for session_dir in sorted(collections_dir.iterdir(), reverse=True):
            if session_dir.is_dir():
                info_file = session_dir / 'info.json'
                
                if info_file.exists():
                    with open(info_file, 'r', encoding='utf-8') as f:
                        metadata = json.load(f)
                    
                    sessions.append({
                        'session': session_dir.name,
                        'sources': metadata.get('sources', []),
                        'collected_at': metadata.get('collected_at'),
                        'total_docs': metadata.get('total_documents', 0)
                    })
    
    return jsonify(sessions)

@app.route('/api/collection/<session_id>/files', methods=['GET'])
def get_collection_files(session_id):
    """세션별 파일 목록 반환 (병합 세션은 병합 파일만, 일반 세션은 출처별 파일)"""
    collections_dir = DATA_DIR / 'collections'
    session_path = collections_dir / session_id
    
    if not session_path.exists():
        return jsonify({'error': '세션을 찾을 수 없습니다'}), 404
    
    # 병합 세션인 경우
    if session_id.startswith('merged_'):
        merged_file = session_path / 'merged.json'
        if merged_file.exists():
            try:
                with open(merged_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                
                return jsonify({
                    'is_merged': True,
                    'merged_file': {
                        'path': f'collections/{session_id}/merged.json',
                        'size': merged_file.stat().st_size,
                        'doc_count': len(data) if isinstance(data, list) else 0
                    }
                })
            except Exception as e:
                return jsonify({'error': f'병합 파일 읽기 실패: {str(e)}'}), 500
        else:
            return jsonify({'error': '병합 파일이 없습니다'}), 404
    
    # 일반 세션인 경우 - 출처별 파일 목록
    sources_with_files = []
    info_file = session_path / 'info.json'
    
    if info_file.exists():
        with open(info_file, 'r', encoding='utf-8') as f:
            metadata = json.load(f)
        sources = metadata.get('sources', [])
    else:
        sources = []
    
    for source_name in sources:
        source_dir = DATA_DIR / source_name
        if not source_dir.exists():
            continue
        
        files = []
        for file_path in source_dir.rglob('*.json'):
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                doc_count = len(data) if isinstance(data, list) else 0
                
                files.append({
                    'name': file_path.name,
                    'path': str(file_path.relative_to(DATA_DIR)),
                    'size': file_path.stat().st_size,
                    'doc_count': doc_count
                })
            except Exception as e:
                logger.error(f"파일 읽기 실패 ({file_path}): {e}", exc_info=True)
                continue
        
        if files:
            sources_with_files.append({
                'source': source_name,
                'files': files
            })
    
    return jsonify({
        'is_merged': False,
        'sources_with_files': sources_with_files
    })

@app.route('/api/analysis-files', methods=['GET'])
def get_analysis_files():
    """분석용 파일 목록 반환 (세션별 병합 파일 + 소스별 분포)"""
    results = []
    collections_dir = DATA_DIR / 'collections'
    
    if collections_dir.exists():
        for session_dir in sorted(collections_dir.iterdir(), reverse=True):
            if session_dir.is_dir():
                merged_file = session_dir / 'merged.json'
                info_file = session_dir / 'info.json'
                
                if merged_file.exists() and info_file.exists():
                    with open(info_file, 'r', encoding='utf-8') as f:
                        metadata = json.load(f)
                    
                    # 병합 파일에서 소스별 분포 계산
                    source_distribution = {}
                    try:
                        with open(merged_file, 'r', encoding='utf-8') as f:
                            merged_data = json.load(f)
                            for article in merged_data:
                                if isinstance(article, dict):
                                    source = article.get('source', 'UNKNOWN')
                                    source_distribution[source] = source_distribution.get(source, 0) + 1
                    except Exception as e:
                        logger.error(f"소스 분포 계산 오류 ({session_dir.name}): {e}", exc_info=True)
                    
                    results.append({
                        'session_id': session_dir.name,
                        'source': 'MERGED',
                        'file': f"{session_dir.name} - {', '.join(metadata.get('sources', []))}",
                        'path': f'collections/{session_dir.name}/merged.json',
                        'size': merged_file.stat().st_size,
                        'created': metadata.get('collected_at'),
                        'total_docs': metadata.get('total_documents', 0),
                        'keywords': metadata.get('keywords', ''),
                        'date_range': metadata.get('date_range', {}),
                        'source_distribution': source_distribution  # 소스별 분포 추가
                    })
    
    return jsonify(results)

@app.route('/api/session-files/<session_id>', methods=['GET'])
def get_session_files(session_id):
    """특정 세션 내 출처별 파일 목록 반환 (통합 파일만)"""
    session_dir = DATA_DIR / 'collections' / session_id
    
    if not session_dir.exists():
        return jsonify({'error': '세션을 찾을 수 없습니다'}), 404
    
    # 병합 세션인 경우 merged.json만 반환
    if session_id.startswith('merged_'):
        merged_file = session_dir / 'merged.json'
        if merged_file.exists():
            doc_count = 0
            try:
                with open(merged_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        doc_count = len(data)
            except:
                pass
            
            return jsonify([{
                'source': 'MERGED',
                'file': 'merged.json',
                'path': str(merged_file.relative_to(DATA_DIR)),
                'size': merged_file.stat().st_size,
                'doc_count': doc_count
            }])
        else:
            return jsonify([])
    
    source_files = []
    
    # 통합 파일 패턴 정의
    unified_patterns = {
        'WHO': ['filtered_*/period_*.json'],        # filtered 폴더 내 통합 파일
        'CDC': ['mmwr_reports_*.json'],
        'ECDC': ['ecdc_enhanced_*.json'],
        'NEJM': ['nejm_*.json'],
        'PUBMED': ['pubmed_case_reports_*.json'],  # 루트에 있는 통합 파일만
        'BMJ': ['reports/bmj_collection_*.json'],   # reports 폴더만
        'MEDRXIV': ['medrxiv_data_*_final.json'],
        'JMC': ['jmcr_collection_*.json'],          # 루트에 있는 통합 파일만
        'IDSA': ['idsa_blog_posts_*.json'],
        'VIROLOGY': ['virology_*.json']             # virology_로 시작하는 모든 JSON
    }
    
    # 각 소스별 통합 파일 찾기
    for source_folder in session_dir.iterdir():
        if source_folder.is_dir():
            source_name = source_folder.name.upper()
            
            if source_name in unified_patterns:
                for pattern in unified_patterns[source_name]:
                    files = []
                    
                    # 패턴에 맞는 파일 찾기
                    if '/' in pattern and '*' not in pattern.split('/')[0]:
                        # 고정 하위 폴더 패턴 (예: reports/bmj_*.json)
                        subfolder, file_pattern = pattern.split('/', 1)
                        search_dir = source_folder / subfolder
                        if search_dir.exists():
                            files = list(search_dir.glob(file_pattern))
                    elif pattern.startswith('filtered_*'):
                        # WHO 특수 케이스: filtered_* 폴더들 검색
                        filtered_dirs = list(source_folder.glob('filtered_*'))
                        for filtered_dir in filtered_dirs:
                            if filtered_dir.is_dir():
                                files.extend(list(filtered_dir.glob('period_*.json')))
                    else:
                        # 루트 패턴
                        files = list(source_folder.glob(pattern))
                    
                    for item in files:
                        # 파일 내용을 읽어서 문서 개수 확인
                        doc_count = 0
                        try:
                            with open(item, 'r', encoding='utf-8') as f:
                                data = json.load(f)
                                if isinstance(data, list):
                                    doc_count = len(data)
                                elif isinstance(data, dict) and 'articles' in data:
                                    doc_count = len(data['articles'])
                        except:
                            pass
                        
                        source_files.append({
                            'source': source_name,
                            'file': item.name,
                            'path': str(item.relative_to(DATA_DIR)),
                            'size': item.stat().st_size,
                            'doc_count': doc_count
                        })
    
    # 병합 파일 추가 (세션 루트에 있음)
    merged_file = session_dir / 'merged.json'
    if merged_file.exists():
        doc_count = 0
        try:
            with open(merged_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if isinstance(data, list):
                    doc_count = len(data)
        except:
            pass
        
        source_files.append({
            'source': 'MERGED',
            'file': 'merged.json',
            'path': str(merged_file.relative_to(DATA_DIR)),
            'size': merged_file.stat().st_size,
            'doc_count': doc_count
        })
    
    return jsonify(source_files)

@app.route('/api/download/<path:file_path>')
def download_file(file_path):
    """수집된 파일 다운로드 (전체 경로 지원, 경로 탐색 방지)"""
    full_path = (DATA_DIR / file_path).resolve()
    
    # 보안: DATA_DIR 외부 접근 차단
    if not str(full_path).startswith(str(DATA_DIR.resolve())):
        return jsonify({'error': '잘못된 파일 경로입니다'}), 403
    
    if full_path.exists() and full_path.is_file():
        return send_from_directory(full_path.parent, full_path.name, as_attachment=True)
    return jsonify({'error': '파일을 찾을 수 없습니다'}), 404

@app.route('/health')
def health():
    return jsonify({'status': 'healthy', 'timestamp': datetime.now().isoformat()})

# ==================== 고급 병합 헬퍼 함수들 ====================
def clean_html(raw_html):
    """문자열에서 HTML 태그를 제거하고 앞뒤 공백을 정리합니다."""
    import re
    if not isinstance(raw_html, str) or not raw_html:
        return ""
    clean_text = re.sub('<[^<]+?>', '', raw_html)
    return clean_text.strip()

def process_authors(author_data, source, full_text_content):
    """다양한 형태의 저자 데이터를 [저자명 리스트]와 [소속 리스트] 두 개로 분리하여 반환합니다."""
    import re
    author_names = []
    author_affiliations = []

    # 1. 먼저 author_data가 있으면 일반 처리 로직을 시도
    if author_data:
        if isinstance(author_data, list) and author_data:
            if all(isinstance(i, dict) for i in author_data):
                for author in author_data:
                    name = f"{author.get('first_name', '')} {author.get('last_name', '')}".strip() or author.get('name', 'N/A')
                    affs = author.get('affiliations', author.get('affiliation', author.get('institution')))
                    aff_str = '; '.join(map(str, affs)) if isinstance(affs, list) else str(affs or author.get('country', ''))
                    author_names.append(name)
                    author_affiliations.append(aff_str)
            else:  # 문자열 리스트인 경우
                author_names.extend(str(name) for name in author_data)
                author_affiliations.extend("" for _ in author_data)
        elif isinstance(author_data, str):  # 단일 문자열인 경우
            names = [name.strip() for name in author_data.replace(';', ',').split(',') if name.strip()]
            author_names.extend(names)
            author_affiliations.extend("" for _ in names)
        
        # author_data에서 저자 정보를 성공적으로 추출했다면 반환
        if author_names:
            return author_names, author_affiliations

    # 2. author_data가 없거나 추출에 실패한 경우, MEDRXIV, JMCR, JMC의 경우 full_text에서 직접 파싱 시도
    if source in ['MEDRXIV', 'JMCR', 'JMC']:
        # MEDRXIV의 "1. 저자명; 소속." 패턴
        if source == 'MEDRXIV':
            author_section_match = re.search(r'Authors?:\s*\n(.*?)(?:Corresponding author:|\n\s*\n)', full_text_content, re.DOTALL | re.IGNORECASE)
            if author_section_match:
                author_section = author_section_match.group(1)
                matches = re.findall(r'^\s*\d+\.\s*(.*?);(.*?)(?:Email:|$)', author_section, re.MULTILINE)
                if matches:
                    for match in matches:
                        name = re.sub(r',\s*(Ph\.D\.|MD|MSc)', '', match[0].strip()).strip()
                        affiliation = match[1].replace('\n', ' ').strip()
                        author_names.append(name)
                        author_affiliations.append(affiliation)
                    return author_names, author_affiliations

        # JMCR/JMC의 "Authors and Affiliations" 섹션 파싱
        if source in ['JMCR', 'JMC']:
            author_line_match = re.search(r'Show authors\n(.*?)\nJournal of Medical Case Reports', full_text_content, re.DOTALL)
            aff_section_match = re.search(r'Authors and Affiliations(.*?)(?:Contributions|Corresponding author)', full_text_content, re.DOTALL)
            
            if author_line_match and aff_section_match:
                author_line = author_line_match.group(1).replace('&', ',').replace('…', '').replace('\n', '')
                all_authors = [name.strip() for name in author_line.split(',') if name.strip()]
                
                aff_section = aff_section_match.group(1)
                aff_map = {}
                affiliations_text = re.findall(r'((?:Department|Division) of .*?)\n(.*?)(?=\n(?:Department|Division) of|\Z)', aff_section, re.DOTALL)
                for match in affiliations_text:
                    if len(match) >= 2:
                        aff, authors_str = match[0], match[1]
                        authors_in_aff = [name.strip() for name in authors_str.replace('&', ',').split(',') if name.strip()]
                        for author_name in authors_in_aff:
                            aff_map[author_name] = aff.replace('\n', ' ').strip()

                for author in all_authors:
                    author_names.append(author)
                    author_affiliations.append(aff_map.get(author, ""))
                return author_names, author_affiliations

    # 3. 모든 경우에 대한 fallback - 빈 리스트 반환
    return author_names, author_affiliations

def parse_article_advanced(article, source, uid):
    """개별 article을 고급 방식으로 파싱하여 표준화된 구조로 변환합니다."""
    import re
    
    # full_text 추출
    full_text = ''
    if source in ['JMCR', 'JMC'] and 'html_content' in article and isinstance(article.get('html_content'), dict):
        full_text = article['html_content'].get('full_text', '')
    elif source == 'CDC':
        full_text = article.get('content', '')
    else:
        full_text = article.get('full_text', article.get('content', ''))
    
    # 저자 및 소속 파싱
    author_names, author_affiliations = process_authors(
        article.get('authors', article.get('author')), 
        source, 
        full_text
    )

    # Abstract 및 full_text HTML 정리
    abstract = clean_html(article.get('abstract', article.get('summary', article.get('description', article.get('excerpt')))))
    full_text_cleaned = clean_html(full_text)
    
    # Keywords
    keywords = article.get('keywords', article.get('tags', article.get('mesh_terms', [])))
    
    # 날짜 추출 로직
    pub_date = article.get('published_date', article.get('publication_date', article.get('pub_date', article.get('published', article.get('date')))))
    
    # 구조화된 날짜 조합 (NEJM 등)
    if not pub_date and all(k in article for k in ['publication_year', 'publication_month', 'publication_day']):
        pub_date = f"{article['publication_year']}-{article['publication_month']}-{article['publication_day']}"
    
    # 텍스트 파싱 (JMCR, JMC 등)
    if not pub_date and source in ['JMCR', 'JMC']:
        match = re.search(r"Published:\s*(\d{1,2}\s+\w+\s+\d{4})", full_text, re.IGNORECASE)
        if match:
            pub_date = match.group(1)
    
    if not pub_date:
        pub_date = 'N/A'

    return {
        'id': uid,
        'title': article.get('title', 'N/A'),
        'authors': author_names,
        'affiliations': author_affiliations,
        'abstract': abstract,
        'full_text': full_text_cleaned,
        'keywords': keywords,
        'publication_date': pub_date,
        'source': source
    }

# ==================== 고급 병합 메인 함수 ====================
@app.route('/api/merge-selected', methods=['POST'])
def merge_selected_files():
    """선택한 파일들을 고급 방식으로 병합 (데이터 정제 및 표준화)"""
    try:
        data = request.json
        selected_files = data.get('files', [])
        
        if not selected_files:
            return jsonify({'error': '병합할 파일을 선택해주세요'}), 400
        
        # 병합 결과를 저장할 새 세션 생성
        session_id = f"merged_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        merge_dir = DATA_DIR / 'collections' / session_id
        merge_dir.mkdir(parents=True, exist_ok=True)
        
        all_articles = []
        seen_keys = set()
        file_details = []
        total_before_dedup = 0
        unique_id_counter = 1
        
        for file_info in selected_files:
            try:
                # 파일 정보 추출 (딕셔너리 또는 문자열)
                if isinstance(file_info, dict):
                    file_path = file_info.get('path')
                    file_source_from_frontend = file_info.get('source')
                else:
                    # 하위 호환성 (문자열로 전달되는 경우)
                    file_path = file_info
                    file_source_from_frontend = None
                
                full_path = (DATA_DIR / file_path).resolve()
                
                # 보안 체크
                if not str(full_path).startswith(str(DATA_DIR.resolve())):
                    continue
                
                if not full_path.exists():
                    continue
                
                with open(full_path, 'r', encoding='utf-8') as f:
                    raw_data = json.load(f)
                
                # 데이터 형식 정규화
                if isinstance(raw_data, dict):
                    articles = raw_data.get('articles', [raw_data])
                elif isinstance(raw_data, list):
                    articles = raw_data
                else:
                    continue
                
                # 파일별 통계
                file_count = len(articles)
                total_before_dedup += file_count
                
                # 하위 호환: 파일 경로에서 소스 추출 (프론트엔드에서 제공되지 않은 경우)
                fallback_source = 'UNKNOWN'
                if not file_source_from_frontend:
                    import re
                    path_parts = str(file_path).split('/')
                    for part in path_parts:
                        if part.upper() in ['WHO', 'CDC', 'ECDC', 'NEJM', 'PUBMED', 'BMJ', 'MEDRXIV', 'JMC', 'JMCR', 'IDSA', 'VIROLOGY']:
                            fallback_source = part.upper()
                            break
                        match = re.search(r'(who|cdc|ecdc|nejm|pubmed|bmj|medrxiv|jmc|jmcr|idsa|virology)', part, re.IGNORECASE)
                        if match:
                            fallback_source = match.group(1).upper()
                            break
                
                # 소스별 카운트
                source_counts = {}
                for article in articles:
                    if isinstance(article, dict):
                        # 우선순위: 프론트엔드 → article.source → 파일경로 추측
                        if file_source_from_frontend:
                            source = file_source_from_frontend
                        else:
                            source = article.get('source', fallback_source)
                        
                        # 고급 파싱으로 표준화된 구조로 변환
                        parsed_article = parse_article_advanced(article, source, unique_id_counter)
                        
                        source_counts[source] = source_counts.get(source, 0) + 1
                        
                        # 중복 체크 (source + title + date)
                        title = parsed_article.get('title', '')
                        date = parsed_article.get('publication_date', '')
                        unique_key = f"{source}:{title}:{date}"
                        
                        if unique_key not in seen_keys:
                            all_articles.append(parsed_article)
                            seen_keys.add(unique_key)
                            unique_id_counter += 1
                
                file_details.append({
                    'file': file_path,
                    'count': file_count,
                    'sources': source_counts
                })
            
            except Exception as e:
                logger.error(f"파일 병합 중 오류 ({file_info}): {e}", exc_info=True)
                import traceback
                traceback.print_exc()
                continue
        
        # 병합 파일 저장
        merged_file = merge_dir / 'merged.json'
        with open(merged_file, 'w', encoding='utf-8') as f:
            json.dump(all_articles, f, ensure_ascii=False, indent=2)
        
        # 모든 출처 수집
        all_sources = set()
        for detail in file_details:
            all_sources.update(detail['sources'].keys())
        
        # 메타데이터 저장
        metadata = {
            'session_id': session_id,
            'created_at': datetime.now().isoformat(),
            'type': 'manual_merge',
            'source_files': selected_files,
            'sources': sorted(list(all_sources)),  # 출처 정보 추가
            'total_documents': len(all_articles),
            'description': f'{len(selected_files)}개 파일 수동 병합'
        }
        
        with open(merge_dir / 'info.json', 'w', encoding='utf-8') as f:
            json.dump(metadata, f, ensure_ascii=False, indent=2)
        
        return jsonify({
            'status': 'success',
            'message': '선택한 파일 병합 완료',
            'merged_file': f'collections/{session_id}/merged.json',
            'session_id': session_id,
            'total_files': len(selected_files),
            'total_docs_before': total_before_dedup,
            'total_docs_after': len(all_articles),
            'duplicates_removed': total_before_dedup - len(all_articles),
            'files': file_details
        })
    
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/analyze', methods=['POST'])
def start_analysis():
    """데이터 분석 시작"""
    # 파일 기반 상태 조회 (멀티워커 환경)
    current_status = load_analysis_status()
    
    if current_status['running']:
        return jsonify({'error': '이미 분석이 진행 중입니다'}), 400
    
    data = request.json
    selected_files = data.get('files', [])
    openai_key = data.get('openai_key', None)
    methods = data.get('methods', None)
    
    if not selected_files:
        return jsonify({'error': '분석할 파일을 선택해주세요'}), 400
    
    if openai_key is None:
        openai_key = os.environ.get('OPENAI_API_KEY')
    
    # 새 분석 시작 시 완전히 초기화 (이전 결과 제거)
    new_status = {
        'running': True,
        'progress': 0,
        'message': '분석 준비 중...',
        'result_file': None,
        'start_time': datetime.now().isoformat(),
        'end_time': None
    }
    save_analysis_status(new_status)
    
    # 저장된 이전 상태 파일 삭제
    status_file = ANALYSIS_DIR / '_latest_status.json'
    if status_file.exists():
        status_file.unlink()
    
    thread = threading.Thread(
        target=run_analysis,
        args=(selected_files, openai_key, methods)
    )
    thread.daemon = True
    thread.start()
    
    return jsonify({'message': '분석이 시작되었습니다', 'status': new_status})

def run_analysis(selected_files, openai_key=None, methods=None):
    """실제 분석 실행"""
    try:
        # 파일 기반 상태 업데이트
        status = load_analysis_status()
        status['message'] = '데이터 파일 수집 중...'
        status['progress'] = 10
        save_analysis_status(status)
        
        file_paths = []
        for file_info in selected_files:
            path = file_info.get('path')
            if path:
                file_path = DATA_DIR / path
                if file_path.exists():
                    file_paths.append(str(file_path))
        
        if not file_paths:
            status = load_analysis_status()
            status['running'] = False
            status['message'] = '선택한 파일을 찾을 수 없습니다'
            save_analysis_status(status)
            return
        
        status = load_analysis_status()
        status['message'] = '데이터 분석 실행 중...'
        status['progress'] = 30
        save_analysis_status(status)
        
        results = analyzer.run_complete_analysis(
            file_paths,
            output_dir=str(ANALYSIS_DIR),
            openai_api_key=openai_key,
            methods=methods
        )
        
        if 'error' in results:
            status = load_analysis_status()
            status['running'] = False
            status['message'] = results['error']
            save_analysis_status(status)
            return
        
        # analyzer.py가 이미 파일을 저장했으므로 파일명만 가져옴
        result_filename = results.get('_filename', f'analysis_{datetime.now().strftime("%Y%m%d_%H%M%S")}.json')
        
        status = load_analysis_status()
        status['running'] = False
        status['progress'] = 100
        status['message'] = '분석 완료'
        status['result_file'] = result_filename
        status['end_time'] = datetime.now().isoformat()
        save_analysis_status(status)
        
        # 하위 호환성을 위해 _latest_status.json도 저장
        status_file = ANALYSIS_DIR / '_latest_status.json'
        with open(status_file, 'w', encoding='utf-8') as f:
            json.dump(status, f, ensure_ascii=False, indent=2)
        
    except Exception as e:
        logger.error(f"분석 실패: {e}", exc_info=True)
        status = load_analysis_status()
        status['running'] = False
        status['message'] = f'분석 실패: {str(e)}'
        save_analysis_status(status)
        
        # 하위 호환성을 위해 _latest_status.json도 저장
        status_file = ANALYSIS_DIR / '_latest_status.json'
        with open(status_file, 'w', encoding='utf-8') as f:
            json.dump(status, f, ensure_ascii=False, indent=2)

@app.route('/api/analysis-status', methods=['GET'])
def get_analysis_status():
    """현재 분석 상태 반환"""
    # 파일 기반 상태 조회 (멀티워커 환경)
    status = load_analysis_status()
    return jsonify(status)

@app.route('/api/analysis-results', methods=['GET'])
def get_analysis_results():
    """분석 결과 목록 반환"""
    results = []
    
    for file in ANALYSIS_DIR.iterdir():
        if file.suffix == '.json':
            results.append({
                'file': file.name,
                'size': file.stat().st_size,
                'created': datetime.fromtimestamp(file.stat().st_mtime).isoformat()
            })
    
    return jsonify(sorted(results, key=lambda x: x['created'], reverse=True))

@app.route('/api/analysis-results/<filename>')
def get_analysis_result(filename):
    """특정 분석 결과 조회"""
    file_path = ANALYSIS_DIR / filename
    if file_path.exists():
        with open(file_path, 'r', encoding='utf-8') as f:
            return jsonify(json.load(f))
    return jsonify({'error': '파일을 찾을 수 없습니다'}), 404

@app.route('/api/llm-analyze', methods=['POST'])
def start_llm_analysis():
    """LLM 심층 분석 시작"""
    # 파일 기반 상태 조회 (멀티워커 환경)
    current_status = load_llm_status()
    
    if current_status['running']:
        return jsonify({'error': '이미 LLM 분석이 진행 중입니다'}), 400
    
    data = request.json
    files = data.get('files', [])
    openai_key = data.get('openai_key')
    
    if not files:
        return jsonify({'error': '분석할 파일을 선택해주세요'}), 400
    
    if not openai_key:
        return jsonify({'error': 'OpenAI API 키가 필요합니다'}), 400
    
    new_status = {
        'running': True,
        'progress': 0,
        'message': 'LLM 분석 준비 중...',
        'batch_id': None,
        'batch_status': None,
        'result_file': None
    }
    save_llm_status(new_status)
    
    thread = threading.Thread(target=run_llm_analysis, args=(files, openai_key))
    thread.daemon = True
    thread.start()
    
    return jsonify({'message': 'LLM 분석이 시작되었습니다'})

def run_llm_analysis(files, openai_key):
    """LLM 분석 실행 (백그라운드)"""
    try:
        # 파일 기반 상태 업데이트
        status = load_llm_status()
        status['message'] = '데이터 로드 중...'
        status['progress'] = 10
        save_llm_status(status)
        
        import pandas as pd
        
        all_data = []
        for file_info in files:
            file_path = file_info.get('path')
            if not file_path:
                continue
            
            # 상대 경로를 전체 경로로 변환
            full_path = DATA_DIR / file_path
            if not full_path.exists():
                logger.warning(f"파일을 찾을 수 없습니다: {full_path}")
                continue
            
            with open(full_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if isinstance(data, list):
                    for item in data:
                        # content 필드 찾기: 여러 가능한 필드명 시도
                        content = (
                            item.get('content') or 
                            item.get('내용') or 
                            item.get('weighted_text') or 
                            item.get('text_cleaned') or 
                            item.get('full_text') or 
                            item.get('abstract') or 
                            ''
                        )
                        
                        # 빈 content는 제외
                        if content and content.strip():
                            all_data.append({
                                'source': item.get('source', item.get('출처', 'Unknown')),
                                'content': content,
                                'publication_date': item.get('publication_date', item.get('발행일', item.get('date', item.get('published_date', None))))
                            })
        
        if not all_data:
            status = load_llm_status()
            status['running'] = False
            status['message'] = '분석할 데이터가 없습니다'
            save_llm_status(status)
            return
        
        df = pd.DataFrame(all_data)
        
        status = load_llm_status()
        status['message'] = 'LLM 분석기 초기화 중...'
        status['progress'] = 20
        save_llm_status(status)
        
        llm_analyzer_instance = llm_analyzer.LLMAnalyzer(api_key=openai_key)
        
        status = load_llm_status()
        status['message'] = '클러스터링 및 배치 요청 생성 중...'
        status['progress'] = 30
        save_llm_status(status)
        
        batch_info = llm_analyzer_instance.create_batch_requests(df, str(LLM_ANALYSIS_DIR))
        
        status = load_llm_status()
        status['message'] = '토큰 제한 확인 및 파일 분할 중...'
        status['progress'] = 50
        save_llm_status(status)
        
        requests_file = batch_info['requests_file']
        
        parts_dir = LLM_ANALYSIS_DIR / "parts"
        parts_dir.mkdir(exist_ok=True)
        requests_files = llm_analyzer_instance.split_jsonl_by_tokens(requests_file, str(parts_dir), target_tokens=380000)
        
        status = load_llm_status()
        if len(requests_files) > 1:
            status['message'] = f'파일 분할 완료 ({len(requests_files)}개 파트)'
        else:
            status['message'] = '토큰 제한 내 (분할 불필요)'
        save_llm_status(status)
        
        status = load_llm_status()
        status['message'] = f'배치 작업 업로드 중 ({len(requests_files)}개 파트)...'
        status['progress'] = 60
        save_llm_status(status)
        
        batch_results = []
        for idx, req_file in enumerate(requests_files, 1):
            status = load_llm_status()
            status['message'] = f'배치 파트 {idx}/{len(requests_files)} 업로드 중...'
            save_llm_status(status)
            batch_result = llm_analyzer_instance.upload_and_create_batch(req_file)
            batch_results.append(batch_result)
        
        batch_ids = [br['batch_id'] for br in batch_results]
        main_batch_id = batch_ids[0] if batch_ids else None
        
        status = load_llm_status()
        status['batch_id'] = main_batch_id
        status['batch_ids'] = batch_ids
        status['batch_status'] = batch_results[0]['status'] if batch_results else 'failed'
        status['message'] = f'배치 작업 제출 완료 ({len(batch_results)}개 배치)'
        status['progress'] = 100
        status['running'] = False
        save_llm_status(status)
        
        result_data = {
            'batch_ids': batch_ids,
            'main_batch_id': main_batch_id,
            'status': batch_results[0]['status'] if batch_results else 'failed',
            'cluster_info': batch_info['cluster_info'],
            'n_requests': batch_info['n_requests'],
            'n_parts': len(requests_files),
            'created_at': datetime.now().isoformat()
        }
        
        result_filename = f'llm_analysis_{datetime.now().strftime("%Y%m%d_%H%M%S")}.json'
        result_path = LLM_ANALYSIS_DIR / result_filename
        
        with open(result_path, 'w', encoding='utf-8') as f:
            json.dump(result_data, f, ensure_ascii=False, indent=2)
        
        status = load_llm_status()
        status['result_file'] = result_filename
        save_llm_status(status)
        
    except Exception as e:
        import traceback
        error_detail = traceback.format_exc()
        logger.error(f"❌ LLM 분석 에러:\n{error_detail}")
        status = load_llm_status()
        status['running'] = False
        status['message'] = f'분석 실패: {str(e)}'
        status['error_detail'] = error_detail
        save_llm_status(status)

@app.route('/api/llm-analysis-status', methods=['GET'])
def get_llm_analysis_status():
    """LLM 분석 상태 반환"""
    # 파일 기반 상태 조회 (멀티워커 환경)
    status = load_llm_status()
    return jsonify(status)

@app.route('/api/llm-batch-status/<batch_id>', methods=['POST'])
def check_llm_batch_status(batch_id):
    """OpenAI 배치 작업 상태 확인"""
    data = request.json
    openai_key = data.get('openai_key')
    
    if not openai_key:
        return jsonify({'error': 'OpenAI API 키가 필요합니다'}), 400
    
    try:
        llm_analyzer_instance = llm_analyzer.LLMAnalyzer(api_key=openai_key)
        batch_status = llm_analyzer_instance.check_batch_status(batch_id)
        return jsonify(batch_status)
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/llm-download-results/<batch_id>', methods=['POST'])
def download_llm_results(batch_id):
    """배치 결과 다운로드 및 파싱 (단일 또는 다중 배치)"""
    data = request.json
    openai_key = data.get('openai_key')
    output_file_id = data.get('output_file_id')
    batch_ids = data.get('batch_ids', [batch_id])
    
    if not openai_key:
        return jsonify({'error': 'OpenAI API 키가 필요합니다'}), 400
    
    try:
        llm_analyzer_instance = llm_analyzer.LLMAnalyzer(api_key=openai_key)
        
        all_summaries = []
        
        logger.info(f"\n📥 결과 다운로드 요청: {len(batch_ids)}개 배치")
        
        for bid in batch_ids:
            status = llm_analyzer_instance.check_batch_status(bid)
            logger.info(f"   배치 {bid}: 상태={status['status']}, output_file_id={status.get('output_file_id')}")
            
            if status['status'] != 'completed' or not status.get('output_file_id'):
                logger.warning(f"   ⚠️  배치 {bid} 건너뜀 (미완료 또는 출력 파일 없음)")
                continue
            
            output_path = LLM_ANALYSIS_DIR / f'batch_output_{bid}.jsonl'
            results = llm_analyzer_instance.download_batch_results(status['output_file_id'], str(output_path))
            summaries = llm_analyzer_instance.parse_batch_results(results)
            logger.info(f"   ✅ 배치 {bid}: {len(summaries)}개 요약 추출")
            all_summaries.extend(summaries)
        
        logger.info(f"📊 총 {len(all_summaries)}개 요약 수집됨")
        
        if not all_summaries:
            logger.warning(f"❌ 완료된 배치 결과 없음")
            return jsonify({'error': '완료된 배치 결과가 없습니다. 배치 작업이 아직 완료되지 않았거나 처리 중입니다.'}), 400
        
        aggregated = llm_analyzer_instance.aggregate_source_summaries(all_summaries)
        
        global_summaries = []
        if aggregated['compact_blocks']:
            try:
                global_summaries = llm_analyzer_instance.create_global_summary(aggregated['compact_blocks'])
            except Exception as global_err:
                logger.error(f"전체 요약 생성 실패: {global_err}", exc_info=True)
        
        result_data = {
            'summaries': all_summaries,
            'per_source': aggregated['per_source'],
            'global_summaries': global_summaries,
            'n_batches': len(batch_ids)
        }
        
        result_filename = f'llm_results_{batch_id}.json'
        result_path = LLM_ANALYSIS_DIR / result_filename
        
        with open(result_path, 'w', encoding='utf-8') as f:
            json.dump(result_data, f, ensure_ascii=False, indent=2)
        
        return jsonify({
            'message': f'결과 다운로드 완료 ({len(batch_ids)}개 배치)',
            'result_file': result_filename,
            'summaries': all_summaries,
            'per_source': aggregated['per_source'],
            'global_summaries': global_summaries
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/llm-results', methods=['GET'])
def get_llm_results():
    """LLM 분석 결과 목록 반환"""
    results = []
    
    for file in LLM_ANALYSIS_DIR.iterdir():
        if file.suffix == '.json':
            results.append({
                'file': file.name,
                'size': file.stat().st_size,
                'created': datetime.fromtimestamp(file.stat().st_mtime).isoformat()
            })
    
    return jsonify(sorted(results, key=lambda x: x['created'], reverse=True))

@app.route('/api/llm-results/<filename>')
def get_llm_result(filename):
    """특정 LLM 분석 결과 조회"""
    file_path = LLM_ANALYSIS_DIR / filename
    if file_path.exists():
        with open(file_path, 'r', encoding='utf-8') as f:
            return jsonify(json.load(f))
    return jsonify({'error': '파일을 찾을 수 없습니다'}), 404

@app.route('/api/github-report/preview', methods=['GET'])
def preview_github_report():
    """최신 분석 결과를 GitHub Issue 본문 형태로 미리보기"""
    try:
        report = github_reporter.build_report(
            analysis_file=request.args.get('analysis_file'),
            llm_file=request.args.get('llm_file'),
            title=request.args.get('title')
        )
        return jsonify(report)
    except Exception as e:
        logger.error(f"GitHub 리포트 미리보기 실패: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500

@app.route('/api/github-report/save', methods=['POST'])
def save_github_report():
    """GitHub Issue로 붙여넣을 수 있는 Markdown 리포트를 저장"""
    try:
        data = request.get_json() or {}
        report = github_reporter.build_report(
            analysis_file=data.get('analysis_file'),
            llm_file=data.get('llm_file'),
            title=data.get('title')
        )
        output_path = github_reporter.save_report(report)
        return jsonify({
            **report,
            'output_file': output_path.name,
            'output_path': str(output_path)
        })
    except Exception as e:
        logger.error(f"GitHub 리포트 저장 실패: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500

@app.route('/api/surveillance/events', methods=['GET'])
def get_surveillance_events():
    """구조화된 사건 후보 목록 반환"""
    try:
        status = request.args.get('status')
        return jsonify(surveillance_service.list_events(status=status))
    except Exception as e:
        logger.error(f"사건 목록 조회 실패: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500

@app.route('/api/surveillance/events/analyze', methods=['POST'])
def analyze_surveillance_events():
    """최신 분석/LLM 결과에서 사건 후보와 경보를 생성"""
    try:
        data = request.get_json() or {}
        result = surveillance_service.analyze_latest_events(limit=int(data.get('limit', 12)))
        return jsonify(result)
    except Exception as e:
        logger.error(f"사건 후보 생성 실패: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500

@app.route('/api/surveillance/events/<event_id>/feedback', methods=['POST'])
def feedback_surveillance_event(event_id):
    """전문가 피드백을 사건 상태에 반영"""
    try:
        event = surveillance_service.add_feedback(event_id, request.get_json() or {})
        if not event:
            return jsonify({'error': '사건을 찾을 수 없습니다'}), 404
        return jsonify(event)
    except Exception as e:
        logger.error(f"사건 피드백 저장 실패: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500

@app.route('/api/surveillance/alerts', methods=['GET'])
def get_surveillance_alerts():
    """경보 기준을 만족하는 사건 목록 반환"""
    try:
        return jsonify(surveillance_service.list_alerts())
    except Exception as e:
        logger.error(f"경보 목록 조회 실패: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500

@app.route('/api/surveillance/reports/weekly', methods=['POST'])
def create_weekly_surveillance_report():
    """현재 사건/경보 상태 기반 주간 보고서 생성"""
    try:
        data = request.get_json() or {}
        report = surveillance_service.build_weekly_report(save=bool(data.get('save', True)))
        return jsonify(report)
    except Exception as e:
        logger.error(f"주간 감시 보고서 생성 실패: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
