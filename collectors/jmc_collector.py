# ================================================================
# Journal of Medical Case Reports (JMCR) 전문 데이터 수집기
# 완전 통합 버전 - 한 번에 실행 가능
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
from urllib.parse import urljoin, urlparse
import re
from bs4 import BeautifulSoup
from pathlib import Path
import urllib.request

# 필요한 패키지 확인 및 설치 안내
try:
    from tqdm import tqdm
    print("✅ 모든 필요한 패키지가 설치되어 있습니다.")
except ImportError:
    print("❌ 누락된 패키지가 있습니다.")
    print("다음 명령어로 설치하세요: pip install requests pandas beautifulsoup4 lxml tqdm")
    print("설치 후 다시 실행하세요.")
    exit(1)

class JMCRFullTextCollector:
    """Journal of Medical Case Reports (JMCR) 전문 데이터 수집기"""
    
    def __init__(self, logger=None, download_dir="jmcr_fulltext"):
        self.logger = logger or self._setup_logging()
        
        # Journal 정보
        self.journal_issn = "1752-1947"
        self.journal_name = "Journal of Medical Case Reports"
        self.base_url = "https://jmedicalcasereports.biomedcentral.com"
        
        # CrossRef API 설정
        self.crossref_base_url = "https://api.crossref.org/works"
        self.headers = {
            'User-Agent': 'JMCR-FullText-Collector/1.0 (mailto:research@example.com)',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive',
        }
        
        # 디렉토리 설정
        self.download_dir = Path(download_dir)
        self.download_dir.mkdir(exist_ok=True)
        (self.download_dir / "pdfs").mkdir(exist_ok=True)
        (self.download_dir / "html").mkdir(exist_ok=True)
        (self.download_dir / "fulltext").mkdir(exist_ok=True)
        
        # 데이터 저장 변수
        self.collected_data = []
        self.download_stats = {
            'total': 0, 'pdf_success': 0, 'html_success': 0, 
            'fulltext_success': 0, 'failed': 0
        }
        
        # HTTP 세션
        self.session = requests.Session()
        self.session.headers.update(self.headers)
        
        self.logger.info("JMCR Full-Text Collector 초기화 완료")
        self.logger.info(f"다운로드 디렉토리: {self.download_dir.absolute()}")
    
    def _setup_logging(self):
        """로깅 설정"""
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s - %(levelname)s - %(message)s',
            handlers=[
                logging.FileHandler('jmcr_fulltext_collection.log'),
                logging.StreamHandler()
            ]
        )
        return logging.getLogger(__name__)
    
    def collect_metadata(self, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        """CrossRef API를 통해 메타데이터 수집"""
        self.logger.info(f"메타데이터 수집 시작: {start_date} ~ {end_date}")
        
        all_articles = []
        offset = 0
        rows = 100
        
        while True:
            try:
                params = {
                    'filter': f'issn:{self.journal_issn},from-pub-date:{start_date},until-pub-date:{end_date}',
                    'select': 'DOI,title,author,published-print,published-online,container-title,volume,issue,page,URL,abstract,subject,type',
                    'sort': 'published', 'order': 'desc', 'offset': offset, 'rows': rows
                }
                
                response = self.session.get(self.crossref_base_url, params=params, timeout=30)
                response.raise_for_status()
                data = response.json()
                
                if 'message' in data and 'items' in data['message']:
                    items = data['message']['items']
                    if not items:
                        break
                    
                    all_articles.extend(items)
                    self.logger.info(f"메타데이터 수집: {len(items)}개 (누적: {len(all_articles)}개)")
                    
                    if len(items) < rows:
                        break
                    
                    offset += rows
                    time.sleep(1)
                else:
                    break
                    
            except Exception as e:
                self.logger.error(f"메타데이터 수집 오류: {e}")
                break
        
        self.logger.info(f"메타데이터 수집 완료: 총 {len(all_articles)}개")
        return all_articles
    
    def safe_filename(self, doi: str) -> str:
        """DOI에서 안전한 파일명 생성"""
        safe_name = re.sub(r'[<>:"/\\|?*]', '_', doi)
        return safe_name.replace('/', '_')
    
    def extract_article_urls(self, article: Dict[str, Any]) -> Dict[str, str]:
        """논문 URL 정보 추출"""
        urls = {}
        doi = article.get('DOI', '')
        if doi:
            urls['main'] = f"{self.base_url}/articles/{doi}"
            urls['pdf'] = f"{self.base_url}/articles/{doi}.pdf"
        
        crossref_url = article.get('URL', '')
        if crossref_url:
            urls['crossref'] = crossref_url
        
        return urls
    
    def download_pdf(self, urls: Dict[str, str], doi: str) -> Optional[str]:
        """PDF 파일 다운로드"""
        try:
            pdf_url = urls.get('pdf')
            if not pdf_url:
                return None
            
            filename = self.safe_filename(doi) + '.pdf'
            filepath = self.download_dir / "pdfs" / filename
            
            if filepath.exists():
                self.logger.info(f"PDF 이미 존재: {filename}")
                return str(filepath)
            
            response = self.session.get(pdf_url, timeout=60, stream=True)
            response.raise_for_status()
            
            content_type = response.headers.get('content-type', '').lower()
            if 'pdf' not in content_type:
                self.logger.warning(f"PDF가 아닌 콘텐츠: {content_type}")
                return None
            
            with open(filepath, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    f.write(chunk)
            
            self.logger.info(f"PDF 다운로드 완료: {filename}")
            return str(filepath)
            
        except Exception as e:
            self.logger.error(f"PDF 다운로드 실패 {doi}: {e}")
            return None
    
    def download_html_content(self, urls: Dict[str, str], doi: str) -> Optional[Dict[str, Any]]:
        """HTML 페이지에서 전문 내용 추출"""
        try:
            main_url = urls.get('main')
            if not main_url:
                return None
            
            filename = self.safe_filename(doi) + '.html'
            filepath = self.download_dir / "html" / filename
            
            response = self.session.get(main_url, timeout=30)
            response.raise_for_status()
            
            with open(filepath, 'w', encoding='utf-8') as f:
                f.write(response.text)
            
            soup = BeautifulSoup(response.text, 'html.parser')
            content = self.extract_fulltext_from_html(soup, doi)
            
            self.logger.info(f"HTML 다운로드 및 파싱 완료: {filename}")
            return content
            
        except Exception as e:
            self.logger.error(f"HTML 다운로드 실패 {doi}: {e}")
            return None
    
    def extract_fulltext_from_html(self, soup: BeautifulSoup, doi: str) -> Dict[str, Any]:
        """HTML에서 구조화된 전문 내용 추출"""
        content = {
            'doi': doi, 'title': '', 'abstract': '', 'full_text': '',
            'references': [], 'figures': [], 'extraction_time': datetime.now().isoformat()
        }
        
        try:
            # 제목 추출
            title_elem = soup.find('h1', class_='c-article-title') or soup.find('title')
            if title_elem:
                content['title'] = title_elem.get_text().strip()
            
            # 전체 본문 추출
            main_content = soup.find('div', class_='c-article-body') or soup.find('main')
            if main_content:
                paragraphs = main_content.find_all(['p', 'div'], recursive=True)
                full_text_parts = []
                
                for p in paragraphs:
                    text = p.get_text().strip()
                    if text and len(text) > 20:
                        full_text_parts.append(text + "\n")
                
                content['full_text'] = '\n'.join(full_text_parts)
            
            # 참고문헌 추출
            ref_section = soup.find('section', {'data-title': 'References'}) or soup.find('ol', class_='c-article-references')
            if ref_section:
                refs = ref_section.find_all('li')
                content['references'] = [ref.get_text().strip() for ref in refs if ref.get_text().strip()]
            
            # 그림 정보 추출
            figures = soup.find_all('figure')
            for fig in figures:
                fig_info = {}
                caption = fig.find('figcaption') or fig.find('p')
                if caption:
                    fig_info['caption'] = caption.get_text().strip()
                
                img = fig.find('img')
                if img:
                    fig_info['src'] = img.get('src', '')
                    fig_info['alt'] = img.get('alt', '')
                
                if fig_info:
                    content['figures'].append(fig_info)
            
        except Exception as e:
            self.logger.warning(f"전문 추출 중 오류 {doi}: {e}")
        
        return content
    
    def save_fulltext_content(self, content: Dict[str, Any]) -> Optional[str]:
        """전문 내용을 JSON 파일로 저장"""
        try:
            doi = content.get('doi', 'unknown')
            filename = self.safe_filename(doi) + '_fulltext.json'
            filepath = self.download_dir / "fulltext" / filename
            
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(content, f, ensure_ascii=False, indent=2)
            
            self.logger.info(f"전문 저장 완료: {filename}")
            return str(filepath)
            
        except Exception as e:
            self.logger.error(f"전문 저장 실패: {e}")
            return None
    
    def process_article_metadata(self, article: Dict[str, Any]) -> Dict[str, Any]:
        """논문 메타데이터 처리"""
        processed = {
            'doi': article.get('DOI', ''),
            'title': article.get('title', [''])[0] if article.get('title') else '',
            'journal': article.get('container-title', [''])[0] if article.get('container-title') else '',
            'volume': article.get('volume', ''), 'issue': article.get('issue', ''),
            'pages': article.get('page', ''), 'url': article.get('URL', ''),
            'type': article.get('type', ''), 'abstract': article.get('abstract', '')
        }
        
        # 저자 정보 처리
        authors = []
        if 'author' in article and article['author']:
            for author in article['author']:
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
                    published_date = f"{date_parts[0]:04d}-{date_parts[1]:02d}-{date_parts[2]:02d}"
                    break
                elif len(date_parts) >= 2:
                    published_date = f"{date_parts[0]:04d}-{date_parts[1]:02d}"
                    break
        
        processed['published_date'] = published_date
        processed['collection_time'] = datetime.now().isoformat()
        
        return processed
    
    def collect_fulltext_data(self, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        """메인 전문 수집 함수"""
        self.logger.info("=" * 60)
        self.logger.info("JMCR 전문(Full-text) 데이터 수집 시작")
        self.logger.info(f"수집 기간: {start_date} ~ {end_date}")
        self.logger.info("=" * 60)
        
        # 1단계: 메타데이터 수집
        articles = self.collect_metadata(start_date, end_date)
        if not articles:
            self.logger.warning("수집된 메타데이터가 없습니다.")
            return []
        
        self.download_stats['total'] = len(articles)
        
        # 2단계: 각 논문의 전문 수집
        self.logger.info(f"전문 수집 시작: {len(articles)}개 논문")
        processed_articles = []
        
        for i, article in enumerate(tqdm(articles, desc="전문 수집 진행률"), 1):
            try:
                processed = self.process_article_metadata(article)
                doi = processed.get('doi', '')
                
                if not doi:
                    self.logger.warning(f"DOI가 없는 논문 스킵: {i}")
                    continue
                
                self.logger.info(f"처리 중 [{i}/{len(articles)}]: {doi}")
                
                # URL 추출
                urls = self.extract_article_urls(article)
                processed['urls'] = urls
                
                # PDF 다운로드
                pdf_path = self.download_pdf(urls, doi)
                if pdf_path:
                    processed['pdf_path'] = pdf_path
                    self.download_stats['pdf_success'] += 1
                
                # HTML 전문 추출
                html_content = self.download_html_content(urls, doi)
                if html_content:
                    processed['html_content'] = html_content
                    self.download_stats['html_success'] += 1
                    
                    # 전문 파일 저장
                    fulltext_path = self.save_fulltext_content(html_content)
                    if fulltext_path:
                        processed['fulltext_path'] = fulltext_path
                        self.download_stats['fulltext_success'] += 1
                
                processed_articles.append(processed)
                time.sleep(2)  # API 예의
                
            except Exception as e:
                self.logger.error(f"논문 처리 실패 [{i}]: {e}")
                self.download_stats['failed'] += 1
        
        self.collected_data = processed_articles
        self.log_download_stats()
        return processed_articles
    
    def log_download_stats(self):
        """다운로드 통계 로깅"""
        stats = self.download_stats
        self.logger.info("=" * 60)
        self.logger.info("다운로드 통계")
        self.logger.info(f"총 논문 수: {stats['total']}")
        self.logger.info(f"PDF 다운로드 성공: {stats['pdf_success']}/{stats['total']} ({stats['pdf_success']/stats['total']*100 if stats['total'] > 0 else 0:.1f}%)")
        self.logger.info(f"HTML 추출 성공: {stats['html_success']}/{stats['total']} ({stats['html_success']/stats['total']*100 if stats['total'] > 0 else 0:.1f}%)")
        self.logger.info(f"전문 저장 성공: {stats['fulltext_success']}/{stats['total']} ({stats['fulltext_success']/stats['total']*100 if stats['total'] > 0 else 0:.1f}%)")
        self.logger.info(f"실패: {stats['failed']}")
        self.logger.info("=" * 60)
    
    def save_to_csv(self, filename: str = None) -> str:
        """CSV 저장"""
        if not self.collected_data:
            return ""
        
        if filename is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"jmcr_fulltext_collection_{timestamp}.csv"
        
        csv_data = []
        for article in self.collected_data:
            row = article.copy()
            
            if 'urls' in row:
                row['urls'] = json.dumps(row['urls'])
            if 'html_content' in row:
                content = row['html_content']
                row['extracted_title'] = content.get('title', '')
                row['full_text_length'] = len(content.get('full_text', ''))
                row['references_count'] = len(content.get('references', []))
                row['figures_count'] = len(content.get('figures', []))
                del row['html_content']
            
            csv_data.append(row)
        
        try:
            df = pd.DataFrame(csv_data)
            filepath = self.download_dir / filename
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
            filename = f"jmcr_fulltext_collection_{timestamp}.json"
        
        try:
            filepath = self.download_dir / filename
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(self.collected_data, f, ensure_ascii=False, indent=2)
            self.logger.info(f"JSON 저장 완료: {filepath}")
            return str(filepath)
        except Exception as e:
            self.logger.error(f"JSON 저장 실패: {e}")
            return ""

# ================================================================
# 메인 실행 부분
# ================================================================

def main(start_date: str, end_date: str, output_dir: str):
    """메인 실행 함수"""
    print(f"\n🚀 Journal of Medical Case Reports (JMCR) 전문 데이터 수집 시작!")
    print("=" * 70)
    
    # 2. 하드코딩된 값을 함수의 인자로 대체
    print(f"📅 수집 기간: {start_date} ~ {end_date}")
    print(f"📁 저장 디렉토리: {output_dir}")
    print("=" * 70)
    
    try:
        # 3. 수집기 초기화 시 인자로 받은 output_dir 사용
        collector = JMCRFullTextCollector(download_dir=output_dir)
        
        # 4. 데이터 수집 시 인자로 받은 날짜 사용
        articles = collector.collect_fulltext_data(start_date, end_date)
        
        if articles:
            print(f"\n🎉 수집 완료! 총 {len(articles)}개 논문")
            
            # 결과 저장
            csv_file = collector.save_to_csv()
            json_file = collector.save_to_json()
            
            print(f"\n📁 저장된 파일:")
            print(f"   📊 CSV: {csv_file}")
            print(f"   📄 JSON: {json_file}")
            print(f"   📂 전문 파일들: {output_dir}/fulltext/")
            print(f"   📂 HTML 파일들: {output_dir}/html/")
            
            # 최종 통계 (생략)
            # ...

            print(f"\n🎯 성공! 모든 데이터가 '{output_dir}' 폴더에 저장되었습니다.")
            print("📋 로그 파일: jmcr_fulltext_collection.log")
            
        else:
            print("❌ 수집된 데이터가 없습니다.")
            print("   • 날짜 범위를 확인해주세요")
            print("   • 네트워크 연결을 확인해주세요")
            print("   • 로그 파일을 확인해주세요")
            
        # 5. 수집된 데이터를 반환하도록 추가
        return articles

    except Exception as e:
        print(f"❌ 실행 중 오류 발생: {e}")
        print("📋 로그 파일에서 자세한 오류 정보를 확인하세요")
        return [] # 오류 발생 시 빈 리스트 반환


# 6. 스크립트를 직접 실행할 때를 위한 부분
if __name__ == "__main__":
    # 이 파일을 직접 실행할 경우 사용할 기본값 설정
    DEFAULT_START_DATE = "2023-09-01"
    DEFAULT_END_DATE = "2023-09-30"
    DEFAULT_OUTPUT_DIR = "jmcr_fulltext_202309_standalone"
    
    # 수정된 main 함수 호출
    main(start_date=DEFAULT_START_DATE, end_date=DEFAULT_END_DATE, output_dir=DEFAULT_OUTPUT_DIR)

    print("\n" + "=" * 70)
    print("🏁 JMCR 전문 데이터 수집 완료! (직접 실행 모드)")
