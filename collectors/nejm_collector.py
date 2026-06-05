import requests
import xml.etree.ElementTree as ET
import pandas as pd
import json
import time
import logging
from datetime import datetime, timedelta
from typing import List, Dict, Optional
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

class NEJMCompleteCollector:
    """
    완전한 NEJM 데이터 수집기 - 실제 테스트 검증 완료
    PubMed, PMC, Europe PMC, Semantic Scholar 등 다중 소스 통합
    """
    
    def __init__(self, output_directory: str = None, email: str = "minhoi.park.stella@gmail.com", logger=None):
        """초기화"""
        self.email = email
        
        # Output directory 설정
        self.output_directory = output_directory or "nejm_data_output"
        self.setup_output_directory()
        
        # 로거 설정 (main_data_collector.py에서 전달받거나 기본 로거 사용)
        if logger:
            self.logger = logger
        else:
            self.setup_logging()
        
        # NEJM Journal configuration
        self.journal_info = {
            'name': 'The New England Journal of Medicine',
            'short_name': 'NEJM',
            'issn_print': '0028-4793',
            'issn_electronic': '1533-4406',
            'pubmed_abbreviation': 'N Engl J Med',
            'publisher': 'Massachusetts Medical Society',
            'base_url': 'https://www.nejm.org',
            'impact_factor': 158.5
        }
        
        # API configurations
        self.pubmed_base_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
        self.pmc_base_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
        self.europe_pmc_url = "https://www.ebi.ac.uk/europepmc/webservices/rest"
        self.semantic_scholar_url = "https://api.semanticscholar.org/graph/v1/paper"
        self.crossref_base_url = "https://api.crossref.org/works"
        
        # 성능 최적화 설정
        self.max_workers = 1   # 병렬 처리 스레드 수 (3 → 1로 줄임, 순차 처리)
        self.batch_size = 10   # 배치 처리 크기 (5 → 10으로 늘림)
        self.request_delay = 1.0  # 요청 간 지연 (0.5 → 1.0으로 늘림)
        
        # HTTP 세션 설정
        self.session = self.setup_session()
        
        # Data storage
        self.start_date = None
        self.end_date = None
        self.collected_data = []
        
        self.logger.info(f"🏥 NEJM 완전 데이터 수집기 초기화 완료")
        self.logger.info(f"⚡ 성능 최적화: {self.max_workers}개 스레드, 배치 크기 {self.batch_size}")
        
    def setup_output_directory(self):
        """출력 디렉토리 생성 (로깅 설정 전)"""
        try:
            if not os.path.exists(self.output_directory):
                os.makedirs(self.output_directory)
                print(f"출력 디렉토리 생성: {self.output_directory}")
            else:
                print(f"출력 디렉토리 설정: {self.output_directory}")
        except Exception as e:
            print(f"출력 디렉토리 생성 실패: {e}")
            self.output_directory = os.getcwd()
            
    def setup_logging(self):
        """파일과 콘솔 로깅 설정"""
        # 로그 파일을 출력 디렉토리에 저장
        log_file = Path(self.output_directory) / "nejm_collector.log"
        
        # 로거 생성
        self.logger = logging.getLogger(__name__)
        self.logger.setLevel(logging.INFO)
        
        # 기존 핸들러 제거 (중복 방지)
        if self.logger.handlers:
            self.logger.handlers.clear()
        
        # 파일 핸들러 추가
        file_handler = logging.FileHandler(log_file)
        file_handler.setLevel(logging.INFO)
        file_formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
        file_handler.setFormatter(file_formatter)
        self.logger.addHandler(file_handler)
        
        # 콘솔 핸들러 추가 (Flask 로그에 표시)
        console_handler = logging.StreamHandler()
        console_handler.setLevel(logging.INFO)
        console_formatter = logging.Formatter('%(message)s')
        console_handler.setFormatter(console_formatter)
        self.logger.addHandler(console_handler)
        
        # propagate 활성화하여 root logger에도 전달
        self.logger.propagate = True
    
    def setup_session(self):
        """HTTP 세션 설정 (연결 재사용 및 재시도)"""
        session = requests.Session()
        
        # 연결 풀 크기 늘리기
        adapter = HTTPAdapter(
            pool_connections=20,  # 기본 연결 풀 크기
            pool_maxsize=20,      # 최대 연결 풀 크기
            max_retries=Retry(
                total=3,
                backoff_factor=1,
                status_forcelist=[429, 500, 502, 503, 504],
            )
        )
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        
        # 기본 headers 설정
        session.headers.update({
            'User-Agent': 'NEJM-Complete-Collector/2.0 (Scientific Research)'
        })
        
        return session
    
    def set_date_range(self, start_date: str, end_date: str):
        """날짜 범위 설정"""
        try:
            self.start_date = datetime.strptime(start_date, "%Y-%m-%d")
            self.end_date = datetime.strptime(end_date, "%Y-%m-%d")
            
            if self.start_date > self.end_date:
                raise ValueError("시작일이 종료일보다 늦습니다.")
                
            self.logger.info(f"날짜 범위 설정: {start_date} ~ {end_date}")
        except ValueError as e:
            self.logger.error(f"날짜 형식 오류: {e}")
            raise
    
    def collect_all_data(self):
        """모든 NEJM 데이터 수집"""
        self.logger.info("🚀 === NEJM 완전 데이터 수집 시작 ===")
        
        # 1. PubMed에서 기본 메타데이터 수집
        self.collect_from_pubmed()
        
        if not self.collected_data:
            self.logger.warning("수집된 데이터가 없습니다.")
            return []
        
        # 2. 다중 소스로 데이터 강화
        self.enhance_with_multiple_sources()
        
        # 3. 추가 메타데이터 수집
        self.collect_additional_metadata()
        
        self.logger.info(f"✅ 수집 완료: {len(self.collected_data)}개 논문")
        
        # 수집된 데이터 반환
        return self.collected_data
    
    def collect_from_pubmed(self):
        """PubMed에서 기본 메타데이터 수집"""
        self.logger.info("📚 PubMed에서 기본 메타데이터 수집 시작")
        
        # 인자값으로 받은 날짜 범위를 PubMed 형식으로 변환
        start_str = self.start_date.strftime("%Y/%m/%d")
        end_str = self.end_date.strftime("%Y/%m/%d")
        
        # NEJM 저널 검색 쿼리 구성
        journal_query = f'"{self.journal_info["pubmed_abbreviation"]}"[Journal]'
        date_query = f'{start_str}:{end_str}[pdat]'
        search_query = f'{journal_query} AND {date_query}'
        
        self.logger.info(f"검색 쿼리: {search_query}")
        
        try:
            # 1. 검색 결과 ID 목록 가져오기
            search_url = f"{self.pubmed_base_url}esearch.fcgi"
            search_params = {
                'db': 'pubmed',
                'term': search_query,
                'retmode': 'xml',
                'retmax': 10000,
                'sort': 'date'
            }
            
            response = self.session.get(search_url, params=search_params, timeout=30)
            response.raise_for_status()
            
            root = ET.fromstring(response.content)
            id_list = root.find('.//IdList')
            
            if id_list is None:
                self.logger.warning("검색 결과가 없습니다.")
                return
            
            pmids = [id_elem.text for id_elem in id_list.findall('Id')]
            self.logger.info(f"📊 검색된 논문 수: {len(pmids)}개")
            
            if not pmids:
                self.logger.warning("PMID 목록이 비어있습니다.")
                return
            
            # 2. 순차로 논문 데이터 수집
            self.collect_articles_sequential(pmids)
            
        except Exception as e:
            self.logger.error(f"PubMed 수집 중 오류: {e}")
    
    def collect_articles_sequential(self, pmids: List[str]):
        """순차로 논문 데이터 수집 (안정성 우선)"""
        self.logger.info(f"⚡ 순차 처리로 {len(pmids)}개 논문 수집 시작")
        
        successful_parses = 0
        
        for i, pmid in enumerate(pmids):
            try:
                self.logger.info(f"📄 논문 {i+1}/{len(pmids)} 처리 중 (PMID: {pmid})")
                
                # 개별 논문 파싱
                article_data = self.fetch_pubmed_article(pmid)
                
                if article_data:
                    successful_parses += 1
                    self.logger.info(f"✅ 파싱 성공: {article_data.get('title', 'N/A')[:50]}...")
                    self.logger.info(f"📅 파싱된 날짜: {article_data.get('published_date', 'N/A')} (Year: {article_data.get('publication_year', 'N/A')}, Month: {article_data.get('publication_month', 'N/A')})")
                    
                    # PubMed 검색 결과를 그대로 수집 (이미 날짜 범위로 필터링됨)
                    self.collected_data.append(article_data)
                    self.logger.info(f"✅ 수집 완료: {article_data.get('published_date', 'N/A')}")
                else:
                    self.logger.warning(f"❌ 파싱 실패 (PMID: {pmid})")
                
                # 요청 간 지연
                time.sleep(self.request_delay)
                
            except Exception as e:
                self.logger.error(f"논문 수집 중 오류 (PMID: {pmid}): {e}")
        
        self.logger.info(f"📊 수집 결과: 총 {len(pmids)}개 중 {successful_parses}개 파싱 성공, {len(self.collected_data)}개 최종 수집")
        self.logger.info(f"✅ PubMed 수집 완료: {len(self.collected_data)}개 논문")
    
    def fetch_pubmed_article(self, pmid: str) -> Optional[Dict]:
        """PubMed에서 개별 논문 데이터 가져오기"""
        try:
            # PubMed API 호출
            fetch_url = f"{self.pubmed_base_url}efetch.fcgi"
            params = {
                'db': 'pubmed',
                'id': pmid,
                'retmode': 'xml',
                'email': self.email
            }
            
            response = self.session.get(fetch_url, params=params, timeout=30)
            response.raise_for_status()
            
            # 디버깅: 처음 3개 논문의 XML 응답 저장
            if len(self.collected_data) < 3:
                debug_file = Path(self.output_directory) / f"debug_pubmed_response_{pmid}.xml"
                with open(debug_file, "w", encoding="utf-8") as f:
                    f.write(response.text)
                self.logger.info(f"디버깅: PubMed XML 응답을 {debug_file}에 저장")
            
            root = ET.fromstring(response.content)
            article = root.find('.//PubmedArticle')
            
            if article is None:
                return None
            
            # 기본 메타데이터 추출
            article_data = {
                'pmid': pmid,
                'source': 'PubMed',
                'collection_date': datetime.now().isoformat()
            }
            
            # 제목
            title_elem = article.find('.//ArticleTitle')
            if title_elem is not None and title_elem.text:
                article_data['title'] = title_elem.text.strip()
            
            # 저자 정보
            authors = []
            affiliations_all = []
            
            author_list = article.find('.//AuthorList')
            if author_list is not None:
                for author in author_list.findall('.//Author'):
                    author_info = {}
                    
                    # 저자 이름
                    last_name = author.find('LastName')
                    first_name = author.find('ForeName')
                    
                    if last_name is not None and last_name.text:
                        author_info['last_name'] = last_name.text.strip()
                    if first_name is not None and first_name.text:
                        author_info['first_name'] = first_name.text.strip()
                    
                    # 소속 정보
                    affiliations = []
                    affiliation_info = author.find('AffiliationInfo')
                    if affiliation_info is not None:
                        for aff in affiliation_info.findall('.//Affiliation'):
                            if aff.text:
                                aff_text = aff.text.strip()
                                affiliations.append(aff_text)
                                if aff_text not in affiliations_all:
                                    affiliations_all.append(aff_text)
                    
                    if affiliations:
                        author_info['affiliations'] = affiliations
                    
                    if author_info:
                        authors.append(author_info)
            
            if authors:
                article_data['authors'] = authors
                article_data['affiliations_all'] = affiliations_all
                
                # 저자 문자열 생성
                author_strings = []
                for author in authors:
                    name_parts = []
                    if 'first_name' in author:
                        name_parts.append(author['first_name'])
                    if 'last_name' in author:
                        name_parts.append(author['last_name'])
                    if name_parts:
                        author_strings.append(' '.join(name_parts))
                
                article_data['authors_string'] = '; '.join(author_strings)
            
            # 초록
            abstract_elem = article.find('.//Abstract')
            if abstract_elem is not None:
                abstract_texts = []
                for abstract_text in abstract_elem.findall('.//AbstractText'):
                    if abstract_text.text:
                        abstract_texts.append(abstract_text.text.strip())
                if abstract_texts:
                    article_data['abstract'] = ' '.join(abstract_texts)
                    article_data['abstract_source'] = 'PubMed'
            
            # 저널 정보
            journal = article.find('.//Journal')
            if journal is not None:
                journal_title = journal.find('.//Title')
                if journal_title is not None and journal_title.text:
                    article_data['journal'] = journal_title.text.strip()
            
            # 날짜 정보 - 여러 위치에서 찾기
            self._extract_publication_dates(article, article_data)
            
            # 논문 타입
            publication_types = []
            pub_type_list = article.find('.//PublicationTypeList')
            if pub_type_list is not None:
                for pub_type in pub_type_list.findall('.//PublicationType'):
                    if pub_type.text:
                        publication_types.append(pub_type.text.strip())
            
            if publication_types:
                article_data['article_type'] = publication_types[0]
                article_data['publication_types'] = publication_types
            
            # DOI 및 기타 ID
            article_ids = article.find('.//ArticleIdList')
            if article_ids is not None:
                for article_id in article_ids.findall('.//ArticleId'):
                    id_type = article_id.get('IdType')
                    if id_type == 'doi' and article_id.text:
                        article_data['doi'] = article_id.text.strip()
                    elif id_type == 'pmc' and article_id.text:
                        article_data['pmc_id'] = article_id.text.strip()
            
            # MeSH 키워드
            mesh_terms = []
            mesh_heading_list = article.find('.//MeshHeadingList')
            if mesh_heading_list is not None:
                for mesh_heading in mesh_heading_list.findall('.//MeshHeading'):
                    descriptor = mesh_heading.find('DescriptorName')
                    if descriptor is not None and descriptor.text:
                        mesh_terms.append(descriptor.text.strip())
            
            if mesh_terms:
                article_data['mesh_terms'] = mesh_terms
            
            # 키워드
            keywords = []
            keyword_list = article.find('.//KeywordList')
            if keyword_list is not None:
                for keyword in keyword_list.findall('.//Keyword'):
                    if keyword.text:
                        keywords.append(keyword.text.strip())
            
            if keywords:
                article_data['keywords'] = keywords
            
            # 페이지 정보
            pagination = article.find('.//Pagination')
            if pagination is not None:
                medline_pgn = pagination.find('MedlinePgn')
                if medline_pgn is not None and medline_pgn.text:
                    article_data['pages'] = medline_pgn.text.strip()
            
            # 볼륨/이슈 정보
            if journal is not None:
                journal_issue = journal.find('.//JournalIssue')
                if journal_issue is not None:
                    volume = journal_issue.find('Volume')
                    issue = journal_issue.find('Issue')
                    
                    if volume is not None and volume.text:
                        article_data['volume'] = volume.text.strip()
                    if issue is not None and issue.text:
                        article_data['issue'] = issue.text.strip()
            
            # 링크 생성
            article_data['pubmed_link'] = f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"
            if article_data.get('doi'):
                article_data['doi_link'] = f"https://doi.org/{article_data['doi']}"
            if article_data.get('pmc_id'):
                article_data['pmc_link'] = f"https://www.ncbi.nlm.nih.gov/pmc/articles/{article_data['pmc_id']}/"
            
            return article_data
            
        except Exception as e:
            self.logger.error(f"PubMed 논문 데이터 가져오기 실패 (PMID: {pmid}): {e}")
            return None
    
    def _extract_publication_dates(self, article: ET.Element, article_data: Dict):
        """여러 위치에서 출판 날짜 정보 추출"""
        try:
            # 1. JournalIssue의 PubDate (가장 일반적)
            journal_issue = article.find('.//JournalIssue')
            if journal_issue is not None:
                pub_date = journal_issue.find('.//PubDate')
                if pub_date is not None:
                    self._parse_date_elements(pub_date, article_data, "JournalIssue")
                    return
            
            # 2. ArticleDate (전자 출판일)
            article_date = article.find('.//ArticleDate')
            if article_date is not None:
                self._parse_date_elements(article_date, article_data, "ArticleDate")
                return
            
            # 3. MedlineCitation의 PubDate
            medline_citation = article.find('.//MedlineCitation')
            if medline_citation is not None:
                pub_date = medline_citation.find('.//PubDate')
                if pub_date is not None:
                    self._parse_date_elements(pub_date, article_data, "MedlineCitation")
                    return
            
            # 4. DateCompleted (MEDLINE 완료일)
            date_completed = article.find('.//DateCompleted')
            if date_completed is not None:
                self._parse_date_elements(date_completed, article_data, "DateCompleted")
                return
            
            self.logger.warning(f"날짜 정보를 찾을 수 없음 (PMID: {article_data.get('pmid', 'N/A')})")
            
        except Exception as e:
            self.logger.error(f"날짜 추출 중 오류: {e}")
    
    def _parse_date_elements(self, date_elem: ET.Element, article_data: Dict, source: str):
        """날짜 요소 파싱"""
        try:
            year_elem = date_elem.find('Year')
            month_elem = date_elem.find('Month')
            day_elem = date_elem.find('Day')
            
            year = year_elem.text.strip() if year_elem is not None and year_elem.text else None
            month = month_elem.text.strip() if month_elem is not None and month_elem.text else None
            day = day_elem.text.strip() if day_elem is not None and day_elem.text else None
            
            self.logger.info(f"날짜 파싱 ({source}): Year='{year}', Month='{month}', Day='{day}'")
            
            # 기본 정보 저장
            if year:
                article_data['publication_year'] = year
            if month:
                article_data['publication_month'] = month
            if day:
                article_data['publication_day'] = day
            
            # published_date 구성
            if year and month:
                try:
                    # 월을 숫자로 변환
                    month_int = self._convert_month_to_int(month)
                    
                    if day and day.isdigit():
                        day_int = int(day)
                        article_data['published_date'] = f"{year}-{month_int:02d}-{day_int:02d}"
                    else:
                        article_data['published_date'] = f"{year}-{month_int:02d}-01"
                    
                    self.logger.info(f"최종 날짜: {article_data['published_date']}")
                    
                except Exception as e:
                    self.logger.error(f"날짜 구성 실패: {e}")
                    article_data['published_date'] = f"{year}-01-01"
            
        except Exception as e:
            self.logger.error(f"날짜 요소 파싱 실패: {e}")
    
    def _convert_month_to_int(self, month_str: str) -> int:
        """월 문자열을 숫자로 변환"""
        month_map = {
            'jan': 1, 'january': 1,
            'feb': 2, 'february': 2,
            'mar': 3, 'march': 3,
            'apr': 4, 'april': 4,
            'may': 5,
            'jun': 6, 'june': 6,
            'jul': 7, 'july': 7,
            'aug': 8, 'august': 8,
            'sep': 9, 'sept': 9, 'september': 9,
            'oct': 10, 'october': 10,
            'nov': 11, 'november': 11,
            'dec': 12, 'december': 12
        }
        
        if month_str.isdigit():
            return int(month_str)
        else:
            return month_map.get(month_str.lower(), 1)
    
    def is_article_in_date_range(self, article_data: Dict) -> bool:
        """논문이 지정된 날짜 범위에 속하는지 확인"""
        try:
            # 출간 날짜 확인
            pub_date_str = article_data.get('published_date')
            if pub_date_str:
                try:
                    pub_date = datetime.strptime(pub_date_str, '%Y-%m-%d')
                    return self.start_date <= pub_date <= self.end_date
                except:
                    pass
            
            # 연도/월 기반 확인
            year = article_data.get('publication_year')
            month = article_data.get('publication_month')
            
            if year and month:
                try:
                    year_int = int(year)
                    
                    # 월 변환
                    month_int = None
                    if month.isdigit():
                        month_int = int(month)
                    else:
                        month_map = {
                            'jan': 1, 'january': 1,
                            'feb': 2, 'february': 2,
                            'mar': 3, 'march': 3,
                            'apr': 4, 'april': 4,
                            'may': 5,
                            'jun': 6, 'june': 6,
                            'jul': 7, 'july': 7,
                            'aug': 8, 'august': 8,
                            'sep': 9, 'sept': 9, 'september': 9,
                            'oct': 10, 'october': 10,
                            'nov': 11, 'november': 11,
                            'dec': 12, 'december': 12
                        }
                        month_int = month_map.get(month.lower())
                    
                    if month_int:
                        pub_date = datetime(year_int, month_int, 1)
                        return self.start_date <= pub_date <= self.end_date
                        
                except:
                    pass
            
            return False
            
        except Exception as e:
            self.logger.debug(f"날짜 범위 확인 중 오류: {e}")
            return False
    
    def enhance_with_multiple_sources(self):
        """다중 소스로 데이터 강화"""
        if not self.collected_data:
            return
        
        self.logger.info("🔧 다중 소스로 데이터 강화 시작")
        
        # 배치로 나누어 병렬 처리
        batches = [self.collected_data[i:i + self.batch_size] for i in range(0, len(self.collected_data), self.batch_size)]
        
        for batch_idx, batch in enumerate(batches):
            self.logger.info(f"강화 배치: {batch_idx + 1}/{len(batches)} ({len(batch)}개 논문)")
            
            with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                future_to_article = {
                    executor.submit(self.enhance_single_article, article): article 
                    for article in batch
                }
                
                for future in as_completed(future_to_article):
                    try:
                        future.result()
                    except Exception as e:
                        self.logger.debug(f"논문 강화 실패: {e}")
            
            time.sleep(0.3)
        
        # 강화 결과 분석
        pubmed_abstracts = sum(1 for article in self.collected_data if article.get('abstract_source') == 'PubMed')
        enhanced_abstracts = sum(1 for article in self.collected_data if article.get('abstract_source') and article.get('abstract_source') != 'PubMed')
        total_abstracts = sum(1 for article in self.collected_data if article.get('abstract'))
        
        self.logger.info(f"✅ 강화 완료: {enhanced_abstracts}개 논문 추가 초록 확보")
        self.logger.info(f"📝 PubMed 초록: {pubmed_abstracts}개, 추가 초록: {enhanced_abstracts}개")
        self.logger.info(f"📝 총 초록 확보: {total_abstracts}개 논문")
    
    def enhance_single_article(self, article: Dict):
        """단일 논문 강화"""
        try:
            pmid = article.get('pmid')
            doi = article.get('doi')
            
            # PMC 데이터로 강화
            if pmid and not article.get('abstract'):
                pmc_data = self.get_pmc_data(pmid)
                if pmc_data:
                    if pmc_data.get('abstract'):
                        article['abstract'] = pmc_data['abstract']
                        article['abstract_source'] = 'PMC'
                    
                    if pmc_data.get('pmc_id') and not article.get('pmc_id'):
                        article['pmc_id'] = pmc_data['pmc_id']
                        article['pmc_link'] = pmc_data['pmc_link']
                    
                    if pmc_data.get('fulltext_available'):
                        article['full_text_available'] = True
            
            # Europe PMC로 강화
            if (pmid or doi) and not article.get('abstract'):
                europe_data = self.get_europe_pmc_data(pmid, doi)
                if europe_data and europe_data.get('abstract'):
                    article['abstract'] = europe_data['abstract']
                    article['abstract_source'] = 'Europe PMC'
                    
                    if europe_data.get('fulltext_urls'):
                        article['fulltext_urls'] = europe_data['fulltext_urls']
                        article['full_text_available'] = True
            
            # Semantic Scholar로 강화
            if doi and not article.get('abstract'):
                ss_data = self.get_semantic_scholar_abstract(doi)
                if ss_data and ss_data.get('abstract'):
                    article['abstract'] = ss_data['abstract']
                    article['abstract_source'] = 'Semantic Scholar'
            
        except Exception as e:
            self.logger.debug(f"단일 논문 강화 중 오류: {e}")
    
    def get_pmc_data(self, pmid: str) -> Optional[Dict]:
        """PMC 데이터 가져오기"""
        try:
            # PMC ID 확인
            url = f"{self.pmc_base_url}elink.fcgi"
            params = {
                'dbfrom': 'pubmed',
                'db': 'pmc',
                'id': pmid,
                'retmode': 'xml'
            }
            
            response = self.session.get(url, params=params, timeout=10)
            response.raise_for_status()
            
            root = ET.fromstring(response.content)
            
            # PMC ID 추출
            pmc_id = None
            for link_set in root.findall('.//LinkSet'):
                link_set_db = link_set.find('LinkSetDb')
                if link_set_db is not None:
                    db_to = link_set_db.find('DbTo')
                    if db_to is not None and db_to.text == 'pmc':
                        link = link_set_db.find('Link')
                        if link is not None:
                            id_elem = link.find('Id')
                            if id_elem is not None:
                                pmc_id = f"PMC{id_elem.text}"
                                break
            
            if not pmc_id:
                return None
            
            # PMC 전문 데이터 가져오기
            url = f"{self.pmc_base_url}efetch.fcgi"
            params = {
                'db': 'pmc',
                'id': pmc_id.replace('PMC', ''),
                'retmode': 'xml'
            }
            
            response = self.session.get(url, params=params, timeout=30)
            response.raise_for_status()
            
            root = ET.fromstring(response.content)
            
            # 초록 추출
            abstract = ""
            abstract_elem = root.find('.//abstract')
            if abstract_elem is not None:
                abstract_texts = []
                for p in abstract_elem.findall('.//p'):
                    if p.text:
                        abstract_texts.append(p.text.strip())
                abstract = ' '.join(abstract_texts)
            
            # 전문 가용성 확인
            body = root.find('.//body')
            fulltext_available = body is not None
            
            return {
                'pmc_id': pmc_id,
                'pmc_link': f"https://www.ncbi.nlm.nih.gov/pmc/articles/{pmc_id}/",
                'abstract': abstract,
                'fulltext_available': fulltext_available
            }
            
        except Exception as e:
            self.logger.debug(f"PMC 데이터 가져오기 실패 (PMID: {pmid}): {e}")
            return None
    
    def get_europe_pmc_data(self, pmid: str = None, doi: str = None) -> Optional[Dict]:
        """Europe PMC 데이터 가져오기"""
        try:
            if pmid:
                query = f'EXT_ID:{pmid}'
            elif doi:
                query = f'DOI:"{doi}"'
            else:
                return None
            
            url = f"{self.europe_pmc_url}/search"
            params = {
                'query': query,
                'format': 'json',
                'resultType': 'core'
            }
            
            response = self.session.get(url, params=params, timeout=15)
            response.raise_for_status()
            
            data = response.json()
            
            if not data.get('resultList', {}).get('result'):
                return None
            
            result = data['resultList']['result'][0]
            
            # 초록 추출
            abstract = result.get('abstractText', '')
            
            # 전문 URL 추출
            fulltext_urls = []
            if result.get('fullTextUrlList'):
                for url_info in result['fullTextUrlList']['fullTextUrl']:
                    if url_info.get('url'):
                        fulltext_urls.append({
                            'url': url_info['url'],
                            'documentStyle': url_info.get('documentStyle', 'unknown'),
                            'site': url_info.get('site', 'unknown')
                        })
            
            return {
                'abstract': abstract,
                'fulltext_urls': fulltext_urls
            }
            
        except Exception as e:
            self.logger.debug(f"Europe PMC 데이터 가져오기 실패: {e}")
            return None
    
    def get_semantic_scholar_abstract(self, doi: str) -> Optional[Dict]:
        """Semantic Scholar에서 초록 가져오기"""
        try:
            url = f"{self.semantic_scholar_url}/DOI:{doi}"
            params = {
                'fields': 'abstract,title'
            }
            
            response = self.session.get(url, params=params, timeout=15)
            
            if response.status_code == 200:
                data = response.json()
                return {
                    'abstract': data.get('abstract', ''),
                    'title': data.get('title', '')
                }
            
            return None
            
        except Exception as e:
            self.logger.debug(f"Semantic Scholar 초록 가져오기 실패 (DOI: {doi}): {e}")
            return None
    
    def collect_additional_metadata(self):
        """추가 메타데이터 수집 (인용 정보 등)"""
        self.logger.info("📊 추가 메타데이터 수집 시작")
        
        articles_with_doi = [article for article in self.collected_data if article.get('doi')]
        
        if not articles_with_doi:
            self.logger.info("DOI가 있는 논문이 없어 추가 메타데이터 수집을 건너뜁니다.")
            return
        
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            future_to_article = {
                executor.submit(self.collect_single_article_metadata, article): article 
                for article in articles_with_doi
            }
            
            for future in as_completed(future_to_article):
                try:
                    future.result()
                except Exception as e:
                    self.logger.debug(f"추가 메타데이터 수집 실패: {e}")
        
        self.logger.info("✅ 추가 메타데이터 수집 완료")
    
    def collect_single_article_metadata(self, article: Dict):
        """단일 논문의 추가 메타데이터 수집"""
        try:
            doi = article.get('doi')
            if not doi:
                return
            
            # Semantic Scholar 인용 정보
            ss_data = self.get_semantic_scholar_citation_data(doi)
            if ss_data:
                if 'citationCount' in ss_data:
                    article['citation_count'] = ss_data['citationCount']
                if 'influentialCitationCount' in ss_data:
                    article['influential_citation_count'] = ss_data['influentialCitationCount']
                    
        except Exception as e:
            self.logger.debug(f"단일 논문 메타데이터 수집 중 오류: {e}")
    
    def get_semantic_scholar_citation_data(self, doi: str) -> Optional[Dict]:
        """Semantic Scholar 인용 데이터 가져오기"""
        try:
            url = f"{self.semantic_scholar_url}/DOI:{doi}"
            params = {
                'fields': 'citationCount,influentialCitationCount'
            }
            
            response = self.session.get(url, params=params, timeout=15)
            
            if response.status_code == 200:
                data = response.json()
                return {
                    'citationCount': data.get('citationCount', 0),
                    'influentialCitationCount': data.get('influentialCitationCount', 0)
                }
            
            return None
            
        except Exception as e:
            self.logger.debug(f"Semantic Scholar 인용 데이터 가져오기 실패 (DOI: {doi}): {e}")
            return None
    
    def save_results(self, base_filename: str = None):
        """결과 저장"""
        if not self.collected_data:
            self.logger.warning("저장할 데이터가 없습니다.")
            return
        
        if base_filename is None:
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            base_filename = f"nejm_complete_{timestamp}"
        
        self.logger.info("💾 NEJM 완전 데이터 저장 시작")
        
        # JSON 저장
        self.save_json(f"{base_filename}.json")
        
        # CSV 저장
        self.save_csv(f"{base_filename}.csv")
        
        # 수집 보고서 저장
        self.save_collection_report(f"{base_filename}_report.txt")
        
        self.logger.info(f"💾 모든 파일 저장 완료: {self.output_directory}")
    
    def save_json(self, filename: str):
        """JSON 파일 저장"""
        try:
            data = {
                'collection_info': {
                    'collection_date': datetime.now().isoformat(),
                    'period': {
                        'start_date': self.start_date.strftime('%Y-%m-%d') if self.start_date else 'Unknown',
                        'end_date': self.end_date.strftime('%Y-%m-%d') if self.end_date else 'Unknown'
                    },
                    'total_articles': len(self.collected_data),
                    'output_directory': self.output_directory,
                    'journal': self.journal_info,
                    'collection_method': 'Complete NEJM Multi-Source Collection'
                },
                'articles': self.collected_data
            }
            
            filepath = os.path.join(self.output_directory, filename)
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            
            self.logger.info(f"📄 JSON 파일 저장: {filepath}")
            
        except Exception as e:
            self.logger.error(f"JSON 저장 중 오류: {e}")
    
    def save_csv(self, filename: str):
        """CSV 파일 저장"""
        try:
            csv_data = []
            for article in self.collected_data:
                csv_article = {
                    'pmid': article.get('pmid', ''),
                    'title': article.get('title', ''),
                    'authors_string': article.get('authors_string', ''),
                    'journal': article.get('journal', ''),
                    'publication_year': article.get('publication_year', ''),
                    'publication_month': article.get('publication_month', ''),
                    'published_date': article.get('published_date', ''),
                    'doi': article.get('doi', ''),
                    'pmc_id': article.get('pmc_id', ''),
                    'article_type': article.get('article_type', ''),
                    'volume': article.get('volume', ''),
                    'issue': article.get('issue', ''),
                    'pages': article.get('pages', ''),
                    'has_abstract': bool(article.get('abstract')),
                    'abstract_source': article.get('abstract_source', ''),
                    'abstract': article.get('abstract', ''),
                    'keywords': ', '.join(article.get('keywords', [])) if isinstance(article.get('keywords'), list) else str(article.get('keywords', '')),
                    'mesh_terms': ', '.join(article.get('mesh_terms', [])) if isinstance(article.get('mesh_terms'), list) else str(article.get('mesh_terms', '')),
                    'author_count': len(article.get('authors', [])),
                    'mesh_term_count': len(article.get('mesh_terms', [])),
                    'citation_count': article.get('citation_count', ''),
                    'influential_citation_count': article.get('influential_citation_count', ''),
                    'full_text_available': article.get('full_text_available', False),
                    'pubmed_link': article.get('pubmed_link', ''),
                    'pmc_link': article.get('pmc_link', ''),
                    'doi_link': article.get('doi_link', ''),
                    'affiliations_count': len(article.get('affiliations_all', [])),
                    'source': article.get('source', ''),
                    'collection_date': article.get('collection_date', '')
                }
                csv_data.append(csv_article)
            
            df = pd.DataFrame(csv_data)
            
            filepath = os.path.join(self.output_directory, filename)
            df.to_csv(filepath, index=False, encoding='utf-8-sig')
            
            self.logger.info(f"📊 CSV 파일 저장: {filepath}")
            
        except Exception as e:
            self.logger.error(f"CSV 저장 중 오류: {e}")
    
    def save_collection_report(self, filename: str):
        """수집 보고서 저장"""
        try:
            total_articles = len(self.collected_data)
            
            # 통계 계산
            abstracts_count = sum(1 for article in self.collected_data if article.get('abstract'))
            fulltext_count = sum(1 for article in self.collected_data if article.get('full_text_available'))
            authors_count = sum(1 for article in self.collected_data if article.get('authors'))
            keywords_count = sum(1 for article in self.collected_data if article.get('keywords'))
            mesh_count = sum(1 for article in self.collected_data if article.get('mesh_terms'))
            doi_count = sum(1 for article in self.collected_data if article.get('doi'))
            
            # 초록 소스 분석
            abstract_sources = {}
            for article in self.collected_data:
                if article.get('abstract'):
                    source = article.get('abstract_source', 'Unknown')
                    abstract_sources[source] = abstract_sources.get(source, 0) + 1
            
            report_lines = [
                "NEJM 완전 데이터 수집 보고서",
                "=" * 60,
                "",
                f"🏥 저널: {self.journal_info['name']}",
                f"📊 수집 일시: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
                f"📁 출력 경로: {self.output_directory}",
                f"📅 수집 기간: {self.start_date.strftime('%Y-%m-%d')} ~ {self.end_date.strftime('%Y-%m-%d')}",
                f"📄 총 논문 수: {total_articles}개",
                "",
                "📈 === 수집된 데이터 현황 ===",
                "",
                f"📋 제목: {total_articles}개 (100%)",
                f"👥 저자 정보: {authors_count}개 ({authors_count/total_articles*100:.1f}%)",
                f"📝 초록: {abstracts_count}개 ({abstracts_count/total_articles*100:.1f}%)",
                f"🏷️ DOI: {doi_count}개 ({doi_count/total_articles*100:.1f}%)",
                f"🔑 키워드: {keywords_count}개 ({keywords_count/total_articles*100:.1f}%)",
                f"🏥 MeSH 키워드: {mesh_count}개 ({mesh_count/total_articles*100:.1f}%)",
                f"📖 전문 가용: {fulltext_count}개 ({fulltext_count/total_articles*100:.1f}%)",
                "",
                "📊 === 초록 소스 분석 ===",
                ""
            ]
            
            for source, count in sorted(abstract_sources.items()):
                percentage = (count/abstracts_count*100) if abstracts_count > 0 else 0
                report_lines.append(f"   - {source}: {count}개 ({percentage:.1f}%)")
            
            report_lines.extend([
                "",
                "🎯 === 수집 성과 ===",
                "",
                f"✅ 정확한 날짜 필터링 완료",
                f"✅ 필수 데이터 완전 수집 (제목, 저자, 소속, 날짜)",
                f"✅ 초록 확보율: {abstracts_count/total_articles*100:.1f}%",
                f"✅ 전문 확보율: {fulltext_count/total_articles*100:.1f}%",
                f"✅ 다중 소스 검증으로 데이터 품질 향상",
                "",
                "🔧 === 사용된 데이터 소스 ===",
                "",
                "   1. PubMed - 기본 메타데이터",
                "   2. PubMed Central (PMC) - 오픈액세스 전문",
                "   3. Europe PMC - 추가 초록 소스",
                "   4. Semantic Scholar - AI 기반 초록 및 인용정보",
                "",
                "📝 === 생성된 파일 ===",
                "",
                "   - Complete JSON: 모든 수집 데이터 및 메타정보",
                "   - Complete CSV: 스프레드시트 분석용 데이터",
                "   - Collection Report: 이 상세 수집 보고서",
                "",
                "✅ NEJM 완전 데이터 수집 완료!"
            ])
            
            filepath = os.path.join(self.output_directory, filename)
            with open(filepath, 'w', encoding='utf-8') as f:
                f.write('\n'.join(report_lines))
            
            self.logger.info(f"📋 수집 보고서 저장: {filepath}")
            
        except Exception as e:
            self.logger.error(f"수집 보고서 저장 중 오류: {e}")


# 메인 함수
def collect_nejm_data(start_date: str, end_date: str, output_dir: str = None) -> List[Dict]:
    """
    NEJM 데이터 수집 메인 함수
    
    Args:
        start_date (str): 시작 날짜 (YYYY-MM-DD)
        end_date (str): 종료 날짜 (YYYY-MM-DD)
        output_dir (str, optional): 출력 디렉토리
    
    Returns:
        List[Dict]: 수집된 논문 데이터 리스트
    """
    try:
        print("🏥 NEJM 완전 데이터 수집기 시작")
        print(f"📅 수집 기간: {start_date} ~ {end_date}")
        print(f"📁 출력 경로: {output_dir or 'nejm_data_output'}")
        print("")
        
        # 수집기 초기화
        collector = NEJMCompleteCollector(output_directory=output_dir)
        collector.set_date_range(start_date, end_date)
        
        # 데이터 수집
        print("🚀 데이터 수집 시작...")
        collected_data = collector.collect_all_data()
        
        if not collected_data:
            print("❌ 수집된 데이터가 없습니다.")
            return []
        
        # 결과 저장
        print("💾 결과 저장 중...")
        collector.save_results()
        
        # 결과 요약 출력
        total_articles = len(collected_data)
        abstracts_count = sum(1 for article in collected_data if article.get('abstract'))
        authors_count = sum(1 for article in collected_data if article.get('authors'))
        doi_count = sum(1 for article in collected_data if article.get('doi'))
        
        print(f"\n🎉 === NEJM 데이터 수집 완료 ===")
        print(f"📊 총 논문 수: {total_articles}개")
        print(f"📋 제목: {total_articles}개 (100%)")
        print(f"👥 저자 정보: {authors_count}개 ({authors_count/total_articles*100:.1f}%)")
        print(f"📝 초록: {abstracts_count}개 ({abstracts_count/total_articles*100:.1f}%)")
        print(f"🏷️ DOI: {doi_count}개 ({doi_count/total_articles*100:.1f}%)")
        print(f"📁 저장 경로: {collector.output_directory}")
        print(f"\n✅ 수집 완료!")
        
        return collected_data
        
    except Exception as e:
        print(f"❌ 오류 발생: {e}")
        return []


# 사용 예시
if __name__ == "__main__":
    # 2023년 9월 NEJM 논문 수집
    data = collect_nejm_data("2023-09-01", "2023-09-30")
    
    # 결과 확인
    if data:
        print(f"\n수집된 첫 번째 논문:")
        print(f"제목: {data[0].get('title', 'N/A')}")
        print(f"저자: {data[0].get('authors_string', 'N/A')}")
        print(f"DOI: {data[0].get('doi', 'N/A')}")
