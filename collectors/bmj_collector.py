# ================================================================
# BMJ Case Reports 완전한 데이터 수집기 (모든 논문 수집)
# 2025년 최신 버전 - 복사해서 바로 실행 가능
# ================================================================

import os
import json
import csv
import requests
import pandas as pd
from datetime import datetime, timedelta
import time
import logging
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin, urlparse, parse_qs
import re
from bs4 import BeautifulSoup
from pathlib import Path
import urllib.request
from tqdm import tqdm
import sys
from dateutil.relativedelta import relativedelta

# 필요한 패키지 확인 및 설치 안내
def check_requirements():
    """필요한 패키지 확인"""
    required_packages = ['requests', 'pandas', 'beautifulsoup4', 'lxml', 'tqdm']
    missing_packages = []
    
    for package in required_packages:
        try:
            if package == 'beautifulsoup4':
                import bs4
            elif package == 'lxml':
                import lxml
            else:
                __import__(package)
        except ImportError:
            missing_packages.append(package)
    
    if missing_packages:
        print("❌ 누락된 패키지가 있습니다:")
        print(f"pip install {' '.join(missing_packages)}")
        print("설치 후 다시 실행하세요.")
        sys.exit(1)
    else:
        print("✅ 모든 필요한 패키지가 설치되어 있습니다.")

check_requirements()

class CompleteBMJCollector:
    """BMJ Case Reports 완전한 데이터 수집기 - 모든 논문 수집"""
    
    def __init__(self, logger=None, download_dir="bmj_complete_collection"):
        # 디렉토리 설정 먼저 (로깅보다 먼저)
        self.download_dir = Path(download_dir)
        self.download_dir.mkdir(exist_ok=True)
        
        # 로거 초기화 (download_dir 설정 후)
        self.logger = logger or self._setup_logging()
        
        # BMJ Case Reports 정보
        self.journal_issn = "1757-790X"
        self.journal_name = "BMJ Case Reports"
        self.base_url = "https://casereports.bmj.com"
        
        # CrossRef API 설정
        self.crossref_base_url = "https://api.crossref.org/works"
        self.headers = {
            'User-Agent': 'BMJ-Complete-Collector/2.0 (mailto:research@example.com)',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive',
        }
        
        # 나머지 디렉토리 설정
        (self.download_dir / "pdfs").mkdir(exist_ok=True)
        (self.download_dir / "html").mkdir(exist_ok=True)
        (self.download_dir / "fulltext").mkdir(exist_ok=True)
        (self.download_dir / "reports").mkdir(exist_ok=True)
        
        # 데이터 저장 변수
        self.collected_data = []
        self.download_stats = {
            'total_found': 0,
            'total_processed': 0,
            'pdf_success': 0,
            'html_success': 0,
            'fulltext_success': 0,
            'title_success': 0,
            'abstract_success': 0,
            'failed': 0,
            'skipped': 0
        }
        
        # HTTP 세션
        self.session = requests.Session()
        self.session.headers.update(self.headers)
        
        self.logger.info("BMJ Case Reports 완전 수집기 초기화 완료")
        self.logger.info(f"다운로드 디렉토리: {self.download_dir.absolute()}")
    
    def _setup_logging(self):
        """파일 로깅만 설정 (콘솔 출력은 main_data_collector.py에서 처리)"""
        # 기존 핸들러 제거
        for handler in logging.root.handlers[:]:
            logging.root.removeHandler(handler)
        
        # 로그 파일을 출력 디렉토리에 저장
        log_file = self.download_dir / "bmj_complete_collection.log"
        
        # 파일 핸들러만 설정
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s - %(levelname)s - %(message)s',
            handlers=[
                logging.FileHandler(log_file)
            ]
        )
        return logging.getLogger(__name__)
    
    def collect_all_crossref_metadata(self, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        """CrossRef API를 통해 모든 메타데이터 수집 (제한 없음)"""
        self.logger.info(f"CrossRef API 통해 모든 BMJ 메타데이터 수집: {start_date} ~ {end_date}")
        
        all_articles = []
        offset = 0
        rows = 100  # API 최대값
        
        with tqdm(desc="CrossRef 메타데이터 수집", unit="batch") as pbar:
            while True:
                try:
                    params = {
                        'filter': f'issn:{self.journal_issn},from-pub-date:{start_date},until-pub-date:{end_date}',
                        'select': 'DOI,title,author,published-print,published-online,container-title,volume,issue,page,URL,abstract,subject,type',
                        'sort': 'published',
                        'order': 'desc',
                        'offset': offset,
                        'rows': rows
                    }
                    
                    response = self.session.get(self.crossref_base_url, params=params, timeout=30)
                    response.raise_for_status()
                    data = response.json()
                    
                    if 'message' in data and 'items' in data['message']:
                        items = data['message']['items']
                        if not items:
                            break
                        
                        all_articles.extend(items)
                        pbar.set_postfix({
                            'batch': len(items),
                            'total': len(all_articles)
                        })
                        pbar.update(1)
                        
                        self.logger.info(f"CrossRef 배치 수집: {len(items)}개 (누적: {len(all_articles)}개)")
                        
                        if len(items) < rows:
                            break
                        
                        offset += rows
                        time.sleep(1)  # API 예의
                    else:
                        break
                        
                except Exception as e:
                    self.logger.error(f"CrossRef 메타데이터 수집 오류 (offset {offset}): {e}")
                    time.sleep(5)  # 오류 시 잠시 대기
                    break
        
        self.download_stats['total_found'] = len(all_articles)
        self.logger.info(f"CrossRef 메타데이터 수집 완료: 총 {len(all_articles)}개 발견")
        return all_articles
    
    def discover_web_articles(self, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        """웹사이트에서 직접 논문 URL 발견 (기간 기반)"""
        self.logger.info(f"BMJ 웹사이트에서 직접 논문 URL 발견 중... ({start_date} ~ {end_date})")
        discovered_articles = []

        # 날짜 범위의 연, 월 리스트 생성
        start_dt = datetime.strptime(start_date, "%Y-%m-%d")
        end_dt = datetime.strptime(end_date, "%Y-%m-%d")
        dt = start_dt
        year_months = []
        while dt <= end_dt:
            year_months.append((dt.year, dt.month))
            dt += relativedelta(months=1)

        # 볼륨/이슈 넘버링 규칙(예시: 2008년이 볼륨 1)
        for year, month in year_months:
            volume = year - 2007
            issue = month
            url = f"https://casereports.bmj.com/content/{volume}/{issue}"
            try:
                self.logger.info(f"페이지 탐색 중: {url}")
                response = self.session.get(url, timeout=30)
                response.raise_for_status()
                soup = BeautifulSoup(response.text, 'html.parser')
                selectors = [
                    'a[href*="/content/bmjcr-"]',
                    'a[href*="/content/"]',
                    '.toc-cit-title a',
                    '.highwire-cite-linked-title a',
                    'h4 a[href*="/content/"]'
                ]
                article_links = []
                for selector in selectors:
                    links = soup.select(selector)
                    for link in links:
                        href = link.get('href', '')
                        if '/content/' in href and 'bmjcr-' in href:
                            full_url = urljoin(self.base_url, href)
                            title = link.get_text().strip()
                            if full_url not in [a['url'] for a in article_links]:
                                article_links.append({
                                    'url': full_url,
                                    'title': title,
                                    'source_page': url
                                })
                discovered_articles.extend(article_links)
                self.logger.info(f"페이지에서 {len(article_links)}개 논문 발견")
                time.sleep(2)
            except Exception as e:
                self.logger.error(f"웹 탐색 오류 {url}: {e}")
                continue

        # 중복 제거
        unique_articles = []
        seen_urls = set()
        for article in discovered_articles:
            if article['url'] not in seen_urls:
                unique_articles.append(article)
                seen_urls.add(article['url'])

        self.logger.info(f"웹 탐색 완료: 총 {len(unique_articles)}개 고유 논문 발견")
        return unique_articles
    
    def merge_article_sources(self, crossref_articles: List[Dict], web_articles: List[Dict]) -> List[Dict[str, Any]]:
        """CrossRef와 웹 탐색 결과 병합"""
        self.logger.info("CrossRef와 웹 탐색 결과 병합 중...")
        
        merged_articles = []
        processed_dois = set()
        processed_urls = set()
        
        # CrossRef 데이터 처리
        for article in crossref_articles:
            processed_article = self.process_article_metadata(article)
            doi = processed_article.get('doi', '')
            
            if doi and doi not in processed_dois:
                urls = self.extract_article_urls(article)
                processed_article['urls'] = urls
                processed_article['source'] = 'crossref'
                
                merged_articles.append(processed_article)
                processed_dois.add(doi)
                
                # URL도 기록
                main_url = urls.get('main', '')
                if main_url:
                    processed_urls.add(main_url)
        
        # 웹 탐색 데이터 추가 (CrossRef에 없는 것만)
        for web_article in web_articles:
            url = web_article['url']
            if url not in processed_urls:
                # DOI 추출 시도
                doi_match = re.search(r'bmjcr-(\d{4}-\d+)', url)
                if doi_match:
                    doi = f"10.1136/bcr-{doi_match.group(1)}"
                else:
                    doi = f"web_{len(merged_articles)}"
                
                if doi not in processed_dois:
                    processed_article = {
                        'doi': doi,
                        'title': web_article['title'],
                        'url': url,
                        'source': 'web_discovery',
                        'urls': {'main': url},
                        'journal': self.journal_name,
                        'authors': '',
                        'published_date': '',
                        'abstract': '',
                        'collection_time': datetime.now().isoformat()
                    }
                    
                    merged_articles.append(processed_article)
                    processed_dois.add(doi)
                    processed_urls.add(url)
        
        self.logger.info(f"병합 완료: 총 {len(merged_articles)}개 논문")
        return merged_articles
    
    def safe_filename(self, identifier: str) -> str:
        """안전한 파일명 생성"""
        safe_name = re.sub(r'[<>:"/\\|?*]', '_', identifier)
        return safe_name.replace('/', '_')
    
    def extract_article_urls(self, article: Dict[str, Any]) -> Dict[str, str]:
        """논문 URL 정보 추출"""
        urls = {}
        doi = article.get('DOI', '')
        
        if doi:
            urls['main'] = f"{self.base_url}/content/{doi}"
            urls['pdf'] = f"{self.base_url}/content/{doi}.full.pdf"
            urls['alt_main'] = f"https://doi.org/{doi}"
            
            # BMJ 특화 URL 패턴
            if 'bcr-' in doi:
                bcr_part = doi.split('bcr-')[1]
                urls['bmj_main'] = f"{self.base_url}/content/bmjcr-{bcr_part}"
                urls['bmj_pdf'] = f"{self.base_url}/content/bmjcr-{bcr_part}.full.pdf"
        
        crossref_url = article.get('URL', '')
        if crossref_url:
            urls['crossref'] = crossref_url
        
        return urls
    
    def download_pdf(self, urls: Dict[str, str], identifier: str) -> Optional[str]:
        """PDF 파일 다운로드"""
        try:
            pdf_urls = []
            
            # 모든 가능한 PDF URL 수집
            for key in ['pdf', 'bmj_pdf']:
                if key in urls:
                    pdf_urls.append(urls[key])
            
            # 메인 URL에서 PDF 변형들 시도
            for key in ['main', 'bmj_main']:
                if key in urls:
                    base_url = urls[key]
                    pdf_urls.extend([
                        base_url + '.pdf',
                        base_url + '.full.pdf',
                        base_url + '/pdf'
                    ])
            
            filename = self.safe_filename(identifier) + '.pdf'
            filepath = self.download_dir / "pdfs" / filename
            
            if filepath.exists():
                return str(filepath)
            
            for pdf_url in pdf_urls:
                try:
                    response = self.session.get(pdf_url, timeout=60, stream=True)
                    response.raise_for_status()
                    
                    content_type = response.headers.get('content-type', '').lower()
                    if 'pdf' in content_type:
                        with open(filepath, 'wb') as f:
                            for chunk in response.iter_content(chunk_size=8192):
                                f.write(chunk)
                        
                        if filepath.stat().st_size > 1000:  # 1KB 이상
                            return str(filepath)
                    
                except requests.exceptions.RequestException:
                    continue
            
            return None
            
        except Exception as e:
            self.logger.warning(f"PDF 다운로드 실패 {identifier}: {e}")
            return None
    
    def download_html_content(self, urls: Dict[str, str], identifier: str) -> Optional[Dict[str, Any]]:
        """HTML 페이지에서 전문 내용 추출"""
        try:
            main_urls = []
            
            # URL 우선순위
            for key in ['bmj_main', 'main', 'url', 'crossref', 'alt_main']:
                if key in urls:
                    main_urls.append(urls[key])
            
            filename = self.safe_filename(identifier) + '.html'
            filepath = self.download_dir / "html" / filename
            
            for main_url in main_urls:
                try:
                    response = self.session.get(main_url, timeout=30)
                    response.raise_for_status()
                    
                    # HTML 파일 저장
                    with open(filepath, 'w', encoding='utf-8') as f:
                        f.write(response.text)
                    
                    # BeautifulSoup으로 파싱
                    soup = BeautifulSoup(response.text, 'html.parser')
                    content = self.extract_fulltext_from_html(soup, identifier)
                    
                    if content.get('full_text') or content.get('title'):
                        return content
                    
                except requests.exceptions.RequestException as e:
                    self.logger.debug(f"URL 시도 실패 {main_url}: {e}")
                    continue
            
            return None
            
        except Exception as e:
            self.logger.warning(f"HTML 다운로드 실패 {identifier}: {e}")
            return None
    
    def extract_fulltext_from_html(self, soup: BeautifulSoup, identifier: str) -> Dict[str, Any]:
        """HTML에서 구조화된 전문 내용 추출"""
        content = {
            'doi': identifier,
            'title': '',
            'abstract': '',
            'full_text': '',
            'background': '',
            'case_presentation': '',
            'outcome': '',
            'discussion': '',
            'learning_points': '',
            'references': [],
            'figures': [],
            'tables': [],
            'extraction_time': datetime.now().isoformat()
        }
        
        try:
            # 제목 추출 - 더 포괄적인 선택기
            title_selectors = [
                'h1.highwire-cite-title',
                'h1[data-testid="article-title"]',
                'h1.article-title',
                'h1.content-title',
                '.article-title-main',
                'h1',
                'title'
            ]
            
            for selector in title_selectors:
                title_elem = soup.select_one(selector)
                if title_elem and title_elem.get_text().strip():
                    title_text = title_elem.get_text().strip()
                    # 불필요한 텍스트 제거
                    if len(title_text) > 10 and 'BMJ Case Reports' not in title_text:
                        content['title'] = title_text
                        break
            
            # 초록 추출 - 향상된 선택기
            abstract_selectors = [
                'div.abstract div.paragraph',
                'div.abstract p',
                'section[data-testid="abstract"] p',
                'div.section.abstract p',
                'div#abstract p',
                '.abstract-content p',
                '[class*="abstract"] p'
            ]
            
            abstract_text = ""
            for selector in abstract_selectors:
                abstract_elems = soup.select(selector)
                if abstract_elems:
                    paragraphs = [elem.get_text().strip() for elem in abstract_elems]
                    abstract_text = '\n'.join([p for p in paragraphs if p and len(p) > 20])
                    if abstract_text:
                        break
            
            content['abstract'] = abstract_text
            
            # 전체 본문 추출 - 향상된 로직
            main_content_selectors = [
                'div.article-full-text',
                'div.highwire-markup',
                'div.content-block',
                'main article',
                'div.article-body',
                '.fulltext-view',
                '[class*="article-content"]'
            ]
            
            full_text_parts = []
            
            for selector in main_content_selectors:
                main_content = soup.select_one(selector)
                if main_content:
                    # 모든 문단 추출
                    paragraphs = main_content.find_all(['p', 'div'], recursive=True)
                    
                    for p in paragraphs:
                        text = p.get_text().strip()
                        # 의미있는 텍스트만 선택
                        if (text and 
                            len(text) > 30 and  # 충분히 긴 텍스트
                            not text.startswith('Figure') and
                            not text.startswith('Table') and
                            'doi:' not in text.lower() and
                            'copyright' not in text.lower()):
                            full_text_parts.append(text)
                    
                    if full_text_parts:
                        break
            
            content['full_text'] = '\n\n'.join(full_text_parts)
            
            # BMJ Case Reports 특화 섹션 추출
            sections = {
                'background': ['background', 'introduction', 'case history'],
                'case_presentation': ['case presentation', 'case report', 'case description', 'case summary'],
                'outcome': ['outcome and follow-up', 'outcome', 'follow-up', 'results'],
                'discussion': ['discussion', 'conclusions', 'analysis'],
                'learning_points': ['learning points', 'key learning points', 'take home messages']
            }
            
            # 섹션 헤더 기반 추출
            for section_key, keywords in sections.items():
                section_content = self.extract_section_by_keywords(soup, keywords)
                if section_content:
                    content[section_key] = section_content
            
            # 참고문헌 추출
            ref_selectors = [
                'ol.references li',
                'div.references ol li',
                'section.references li',
                'div#references li',
                '[class*="reference"] li'
            ]
            
            for selector in ref_selectors:
                refs = soup.select(selector)
                if refs:
                    content['references'] = [ref.get_text().strip() for ref in refs[:50] if ref.get_text().strip()]
                    break
            
            # 그림 정보 추출
            figures = soup.find_all(['figure', 'div'], class_=re.compile(r'fig|image'))
            for fig in figures[:10]:  # 최대 10개
                fig_info = {}
                
                caption_elem = fig.find(['figcaption', 'div'], class_=re.compile(r'caption|legend'))
                if caption_elem:
                    fig_info['caption'] = caption_elem.get_text().strip()
                
                img = fig.find('img')
                if img:
                    src = img.get('src', '')
                    if src.startswith('/'):
                        src = self.base_url + src
                    elif src.startswith('//'):
                        src = 'https:' + src
                    fig_info['src'] = src
                    fig_info['alt'] = img.get('alt', '')
                
                if fig_info:
                    content['figures'].append(fig_info)
            
            # 테이블 정보 추출
            tables = soup.find_all('table')
            for i, table in enumerate(tables[:5], 1):  # 최대 5개
                table_info = {
                    'id': f'table_{i}',
                    'caption': '',
                    'headers': [],
                    'row_count': 0
                }
                
                caption = table.find('caption')
                if caption:
                    table_info['caption'] = caption.get_text().strip()
                
                headers = table.find_all('th')
                if headers:
                    table_info['headers'] = [th.get_text().strip() for th in headers]
                
                rows = table.find_all('tr')
                table_info['row_count'] = len(rows)
                
                content['tables'].append(table_info)
            
        except Exception as e:
            self.logger.warning(f"전문 추출 중 오류 {identifier}: {e}")
        
        return content
    
    def extract_section_by_keywords(self, soup: BeautifulSoup, keywords: List[str]) -> str:
        """키워드 기반 섹션 추출"""
        try:
            # 모든 헤딩 요소 찾기
            headings = soup.find_all(['h1', 'h2', 'h3', 'h4', 'h5', 'h6'])
            
            for heading in headings:
                heading_text = heading.get_text().lower().strip()
                
                # 키워드 매칭
                for keyword in keywords:
                    if keyword in heading_text:
                        # 해당 섹션의 내용 추출
                        section_content = []
                        current = heading.find_next_sibling()
                        
                        while current:
                            if current.name in ['h1', 'h2', 'h3', 'h4', 'h5', 'h6']:
                                break  # 다음 섹션 시작
                            
                            if current.name == 'p':
                                text = current.get_text().strip()
                                if text and len(text) > 20:
                                    section_content.append(text)
                            
                            current = current.find_next_sibling()
                        
                        if section_content:
                            return '\n\n'.join(section_content)
            
            return ""
            
        except Exception:
            return ""
    
    def save_fulltext_content(self, content: Dict[str, Any]) -> Optional[str]:
        """전문 내용을 JSON 파일로 저장"""
        try:
            identifier = content.get('doi', 'unknown')
            filename = self.safe_filename(identifier) + '_fulltext.json'
            filepath = self.download_dir / "fulltext" / filename
            
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(content, f, ensure_ascii=False, indent=2)
            
            return str(filepath)
            
        except Exception as e:
            self.logger.error(f"전문 저장 실패: {e}")
            return None
    
    def process_article_metadata(self, article: Dict[str, Any]) -> Dict[str, Any]:
        """논문 메타데이터 처리"""
        processed = {
            'doi': article.get('DOI', ''),
            'title': '',
            'journal': '',
            'volume': article.get('volume', ''),
            'issue': article.get('issue', ''),
            'pages': article.get('page', ''),
            'url': article.get('URL', ''),
            'type': article.get('type', ''),
            'abstract': article.get('abstract', '')
        }
        
        # 제목 처리
        if 'title' in article and article['title']:
            if isinstance(article['title'], list):
                processed['title'] = article['title'][0] if article['title'] else ''
            else:
                processed['title'] = str(article['title'])
        
        # 저널명 처리
        if 'container-title' in article and article['container-title']:
            if isinstance(article['container-title'], list):
                processed['journal'] = article['container-title'][0] if article['container-title'] else ''
            else:
                processed['journal'] = str(article['container-title'])
        
        # 저자 정보 처리
        authors = []
        if 'author' in article and article['author']:
            for author in article['author'][:10]:  # 최대 10명
                given = author.get('given', '')
                family = author.get('family', '')
                if given and family:
                    authors.append(f"{given} {family}")
                elif family:
                    authors.append(family)
        processed['authors'] = '; '.join(authors)
        
        # 출판 날짜 처리
        published_date = ''
        for date_type in ['published-print', 'published-online']:
            if date_type in article:
                date_parts = article[date_type].get('date-parts', [[]])[0]
                if len(date_parts) >= 3:
                    try:
                        published_date = f"{date_parts[0]:04d}-{date_parts[1]:02d}-{date_parts[2]:02d}"
                    except (ValueError, TypeError):
                        published_date = f"{date_parts[0]}-{date_parts[1]}-{date_parts[2]}"
                    break
                elif len(date_parts) >= 2:
                    try:
                        published_date = f"{date_parts[0]:04d}-{date_parts[1]:02d}"
                    except (ValueError, TypeError):
                        published_date = f"{date_parts[0]}-{date_parts[1]}"
                    break
        
        processed['published_date'] = published_date
        processed['collection_time'] = datetime.now().isoformat()
        
        return processed
    
    def collect_complete_dataset(self, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        """완전한 데이터셋 수집 - 모든 논문"""
        self.logger.info("=" * 80)
        self.logger.info("BMJ Case Reports 완전한 데이터셋 수집 시작")
        self.logger.info(f"수집 기간: {start_date} ~ {end_date}")
        self.logger.info("=" * 80)
        
        # 1단계: CrossRef 메타데이터 수집
        self.logger.info("1단계: CrossRef API를 통한 메타데이터 수집")
        crossref_articles = self.collect_all_crossref_metadata(start_date, end_date)
        
        # 2단계: 웹 직접 탐색
        self.logger.info("2단계: BMJ 웹사이트 직접 탐색")
        web_articles = self.discover_web_articles(start_date, end_date)
        
        # 3단계: 결과 병합
        self.logger.info("3단계: 수집 결과 병합")
        all_articles = self.merge_article_sources(crossref_articles, web_articles)
        
        if not all_articles:
            self.logger.warning("수집된 논문이 없습니다.")
            return []
        
        self.download_stats['total_found'] = len(all_articles)
        self.logger.info(f"총 {len(all_articles)}개 논문 발견. 전문 수집 시작...")
        
        # 4단계: 각 논문의 전문 수집
        processed_articles = []
        
        with tqdm(total=len(all_articles), desc="전문 수집 진행률") as pbar:
            for i, article in enumerate(all_articles, 1):
                try:
                    identifier = article.get('doi', f'article_{i}')
                    
                    self.logger.info(f"처리 중 [{i}/{len(all_articles)}]: {identifier}")
                    
                    # 기본 정보 복사
                    processed = article.copy()
                    
                    # URL 정보 확인/생성
                    if 'urls' not in processed:
                        if 'url' in processed:
                            processed['urls'] = {'main': processed['url']}
                        else:
                            processed['urls'] = self.extract_article_urls(article)
                    
                    # PDF 다운로드 시도
                    pdf_path = self.download_pdf(processed['urls'], identifier)
                    if pdf_path:
                        processed['pdf_path'] = pdf_path
                        self.download_stats['pdf_success'] += 1
                    
                    # HTML 전문 추출
                    html_content = self.download_html_content(processed['urls'], identifier)
                    if html_content:
                        processed['html_content'] = html_content
                        self.download_stats['html_success'] += 1
                        
                        # 성공 통계 업데이트
                        if html_content.get('title'):
                            self.download_stats['title_success'] += 1
                        if html_content.get('abstract'):
                            self.download_stats['abstract_success'] += 1
                        if html_content.get('full_text'):
                            self.download_stats['fulltext_success'] += 1
                        
                        # 전문 파일 저장
                        fulltext_path = self.save_fulltext_content(html_content)
                        if fulltext_path:
                            processed['fulltext_path'] = fulltext_path
                    
                    processed_articles.append(processed)
                    self.download_stats['total_processed'] += 1
                    
                    # 진행률 업데이트
                    pbar.set_postfix({
                        'PDF': self.download_stats['pdf_success'],
                        'HTML': self.download_stats['html_success'],
                        'Full': self.download_stats['fulltext_success']
                    })
                    pbar.update(1)
                    
                    # API 예의
                    time.sleep(1)
                    
                except Exception as e:
                    self.logger.error(f"논문 처리 실패 [{i}]: {e}")
                    self.download_stats['failed'] += 1
                    pbar.update(1)
        
        self.collected_data = processed_articles
        self.log_final_stats()
        return processed_articles
    
    def log_final_stats(self):
        """최종 수집 통계 로깅"""
        stats = self.download_stats
        total = stats['total_found']
        
        self.logger.info("=" * 80)
        self.logger.info("BMJ Case Reports 최종 수집 통계")
        self.logger.info("=" * 80)
        self.logger.info(f"📊 총 발견된 논문: {total}개")
        self.logger.info(f"🔄 처리된 논문: {stats['total_processed']}/{total} ({stats['total_processed']/total*100 if total > 0 else 0:.1f}%)")
        self.logger.info(f"📕 PDF 다운로드: {stats['pdf_success']}/{total} ({stats['pdf_success']/total*100 if total > 0 else 0:.1f}%)")
        self.logger.info(f"🌐 HTML 추출: {stats['html_success']}/{total} ({stats['html_success']/total*100 if total > 0 else 0:.1f}%)")
        self.logger.info(f"📝 제목 추출: {stats['title_success']}/{total} ({stats['title_success']/total*100 if total > 0 else 0:.1f}%)")
        self.logger.info(f"📖 초록 추출: {stats['abstract_success']}/{total} ({stats['abstract_success']/total*100 if total > 0 else 0:.1f}%)")
        self.logger.info(f"📄 전문 추출: {stats['fulltext_success']}/{total} ({stats['fulltext_success']/total*100 if total > 0 else 0:.1f}%)")
        self.logger.info(f"❌ 실패: {stats['failed']}")
        self.logger.info("=" * 80)
    
    def save_to_csv(self, filename: str = None) -> str:
        """CSV 저장"""
        if not self.collected_data:
            return ""
        
        if filename is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"bmj_complete_collection_{timestamp}.csv"
        
        csv_data = []
        for article in self.collected_data:
            row = article.copy()
            
            # JSON 필드 처리
            if 'urls' in row:
                row['urls'] = json.dumps(row['urls'])
            
            if 'html_content' in row:
                content = row['html_content']
                row['extracted_title'] = content.get('title', '')
                row['extracted_abstract'] = content.get('abstract', '')
                row['background'] = content.get('background', '')
                row['case_presentation'] = content.get('case_presentation', '')
                row['outcome'] = content.get('outcome', '')
                row['discussion'] = content.get('discussion', '')
                row['learning_points'] = content.get('learning_points', '')
                row['full_text_length'] = len(content.get('full_text', ''))
                row['references_count'] = len(content.get('references', []))
                row['figures_count'] = len(content.get('figures', []))
                row['tables_count'] = len(content.get('tables', []))
                del row['html_content']
            
            csv_data.append(row)
        
        try:
            df = pd.DataFrame(csv_data)
            filepath = self.download_dir / "reports" / filename
            df.to_csv(filepath, index=False, encoding='utf-8-sig')
            self.logger.info(f"CSV 저장 완료: {filepath}")
            return str(filepath)
        except Exception as e:
            self.logger.error(f"CSV 저장 실패: {e}")
            return ""
    
    def save_to_json(self, filename: str = None) -> str:
        """JSON 저장"""
        if not self.collected_data:
            return ""
        
        if filename is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"bmj_complete_collection_{timestamp}.json"
        
        try:
            filepath = self.download_dir / "reports" / filename
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(self.collected_data, f, ensure_ascii=False, indent=2)
            self.logger.info(f"JSON 저장 완료: {filepath}")
            return str(filepath)
        except Exception as e:
            self.logger.error(f"JSON 저장 실패: {e}")
            return ""
    
    def generate_summary_report(self) -> str:
        """수집 요약 보고서 생성"""
        if not self.collected_data:
            return ""
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"bmj_collection_summary_{timestamp}.txt"
        filepath = self.download_dir / "reports" / filename
        
        try:
            with open(filepath, 'w', encoding='utf-8') as f:
                f.write("BMJ Case Reports 수집 요약 보고서\n")
                f.write("=" * 50 + "\n\n")
                
                # 기본 통계
                stats = self.download_stats
                f.write(f"수집 일시: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
                f.write(f"총 발견 논문: {stats['total_found']}개\n")
                f.write(f"처리 완료: {stats['total_processed']}개\n")
                f.write(f"전문 추출 성공: {stats['fulltext_success']}개\n\n")
                
                # 샘플 논문 정보
                f.write("샘플 논문 (처음 5개):\n")
                f.write("-" * 30 + "\n")
                
                for i, article in enumerate(self.collected_data[:5], 1):
                    f.write(f"{i}. DOI: {article.get('doi', 'N/A')}\n")
                    f.write(f"   제목: {article.get('title', 'N/A')[:100]}...\n")
                    f.write(f"   저자: {article.get('authors', 'N/A')[:50]}...\n")
                    
                    if 'html_content' in article:
                        content = article['html_content']
                        f.write(f"   전문 길이: {len(content.get('full_text', ''))} 글자\n")
                        f.write(f"   참고문헌: {len(content.get('references', []))}개\n")
                    
                    f.write("\n")
            
            self.logger.info(f"요약 보고서 저장: {filepath}")
            return str(filepath)
            
        except Exception as e:
            self.logger.error(f"요약 보고서 생성 실패: {e}")
            return ""

# ================================================================
# 메인 실행 부분
# ================================================================

def main(start_date=None, end_date=None, output_dir=None):
    print("\n🏥 BMJ Case Reports 완전한 데이터 수집 시작!")
    print("=" * 80)
    if start_date is None:
        start_date = "2023-09-01"
    if end_date is None:
        end_date = "2023-09-30"
    if output_dir is None:
        output_dir = "bmj_complete_2023_09"
    print(f"📅 수집 기간: {start_date} ~ {end_date}")
    print(f"📁 저장 디렉토리: {output_dir}")
    print("🏥 저널: BMJ Case Reports")
    print("🔍 수집 방식: CrossRef API + 웹 직접 탐색")
    print("📊 제한: 없음 (모든 가용 논문 수집)")
    print("=" * 80)
    try:
        collector = CompleteBMJCollector(download_dir=output_dir)
        print(f"[DEBUG] collector.download_dir: {collector.download_dir}")
        print(f"[DEBUG] reports dir exists: {(collector.download_dir / 'reports').exists()}")
        print("\n🚀 데이터 수집 시작...")
        articles = collector.collect_complete_dataset(start_date, end_date)
        if articles:
            print(f"\n🎉 BMJ Case Reports 수집 완료!")
            print(f"📊 총 수집된 논문: {len(articles)}개")
            print("\n💾 결과 파일 저장 중...")
            csv_file = collector.save_to_csv()
            json_file = collector.save_to_json()
            print(f"JSON 저장: {json_file}")
            summary_file = collector.generate_summary_report()
            print(f"\n📁 저장된 파일:")
            if csv_file:
                print(f"   📊 CSV 데이터: {csv_file}")
            if json_file:
                print(f"   📄 JSON 데이터: {json_file}")
            if summary_file:
                print(f"   📋 요약 보고서: {summary_file}")
            print(f"\n📂 추가 파일들:")
            print(f"   🌐 HTML 파일들: {output_dir}/html/")
            print(f"   📕 PDF 파일들: {output_dir}/pdfs/")
            print(f"   📄 전문 JSON들: {output_dir}/fulltext/")
            stats = collector.download_stats
            print(f"\n📈 최종 수집 통계:")
            print(f"   🔍 총 발견: {stats['total_found']}개")
            print(f"   ✅ 처리 완료: {stats['total_processed']}개")
            print(f"   📝 제목 추출: {stats['title_success']}개 ({stats['title_success']/stats['total_found']*100:.1f}%)")
            print(f"   📖 초록 추출: {stats['abstract_success']}개 ({stats['abstract_success']/stats['total_found']*100:.1f}%)")
            print(f"   📄 전문 추출: {stats['fulltext_success']}개 ({stats['fulltext_success']/stats['total_found']*100:.1f}%)")
            print(f"   🌐 HTML 추출: {stats['html_success']}개")
            print(f"   📕 PDF 다운로드: {stats['pdf_success']}개")
            print(f"   ❌ 실패: {stats['failed']}개")
            if stats['total_found'] > 0:
                success_rate = stats['fulltext_success'] / stats['total_found'] * 100
                print(f"\n🎯 전문 추출 성공률: {success_rate:.1f}%")
                if success_rate >= 80:
                    print("✅ 매우 성공적인 수집!")
                elif success_rate >= 60:
                    print("👍 양호한 수집 결과")
                else:
                    print("⚠️  일부 논문에서 전문 추출 어려움")
            print(f"\n🎊 성공! 모든 데이터가 '{output_dir}' 폴더에 저장되었습니다.")
            print("📋 상세 로그: bmj_complete_collection.log")
            return articles
        else:
            print("❌ 수집된 데이터가 없습니다.")
            print("   • 날짜 범위를 확인해주세요")
            print("   • 네트워크 연결을 확인해주세요")
            print("   • 로그 파일을 확인해주세요")
            return []
    except Exception as e:
        print(f"❌ 수집 중 오류 발생: {e}")
        print("📋 로그 파일에서 자세한 오류 정보를 확인하세요")
        import traceback
        traceback.print_exc()
        return []
    print("\n" + "=" * 80)
    print("🏁 BMJ Case Reports 완전한 데이터 수집 완료!")

# 스크립트 실행
if __name__ == "__main__":
    main()
