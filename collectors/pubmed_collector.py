#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PubMed Case Report Collector - 특정 기간의 PubMed Case Report 논문 및 PMC 전문 수집 도구
- Case Report 논문만 특정적으로 검색
- 기존 형식과 호환되는 JSON 구조 사용
- 날짜 기반 필터링
- 전체 전문(full-text) 수집 지원
"""

import csv
import json
import logging
import os
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime
import requests
from pathlib import Path


# 상수 정의
EUTILS_BASE_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
MAX_RETRY_ATTEMPTS = 3
RETRY_DELAY = 1  # 초
DEFAULT_BATCH_SIZE = 100


class PubMedCaseReportCollector:
    """PubMed Case Report 논문과 PMC 전문을 수집하는 클래스"""
    
    def __init__(self, start_date, end_date, output_dir="./pubmed_data", 
                 max_papers=50000, batch_size=100, api_key=None, email=None, tool_name=None,
                 case_report_only=True):
        """
        초기화 함수
        
        Args:
            start_date (str): 시작 날짜 (YYYY/MM/DD 형식)
            end_date (str): 종료 날짜 (YYYY/MM/DD 형식)
            output_dir (str): 데이터 저장 디렉토리
            max_papers (int): 최대 수집 논문 수
            batch_size (int): 한 번에 처리할 논문 수
            api_key (str, optional): NCBI API 키
            email (str, optional): 사용자 이메일
            tool_name (str, optional): 도구 이름
            case_report_only (bool): Case Report만 검색할지 여부
        """
        # Case Report 검색 쿼리 설정
        if case_report_only:
            # Case Report만 검색하는 쿼리
            self.search_term = '("case reports"[Publication Type] OR "case report"[Title/Abstract])'
        else:
            # 모든 논문 검색
            self.search_term = ""
            
        self.start_date = start_date
        self.end_date = end_date
        self.output_dir = output_dir
        self.max_papers = max_papers
        self.batch_size = min(batch_size, 100)  # API 제한을 고려하여 최대 100으로 제한
        self.api_key = api_key
        self.email = email if email else "anonymous@example.com"
        self.tool_name = tool_name if tool_name else "PubMedCaseReportCollector"
        self.case_report_only = case_report_only
        
        # 결과 저장 변수
        self.papers = []
        self.fulltext_papers = {}
        
        # 디렉토리 구조 생성
        self._setup_directories()
        
        # 로깅 설정
        self._setup_logging()
        
        # 통계 정보 초기화
        self.stats = {
            "search_type": "Case Reports Only" if case_report_only else "All Papers",
            "search_term": self.search_term,
            "date_range": f"{start_date} to {end_date}",
            "start_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "end_time": None,
            "elapsed_seconds": None,
            "total_papers_found": 0,
            "papers_collected": 0,
            "papers_with_abstract": 0,
            "papers_with_pmc_id": 0,
            "fulltext_retrieved": 0,
            "fulltext_retrieval_failed": 0,
            "retry_attempts": 0
        }

    def _setup_directories(self):
        """필요한 디렉토리 구조 생성"""
        # 메인 디렉토리
        Path(self.output_dir).mkdir(exist_ok=True, parents=True)
        
        # 서브 디렉토리
        self.metadata_dir = os.path.join(self.output_dir, "metadata")
        self.fulltext_dir = os.path.join(self.output_dir, "fulltext")
        self.logs_dir = os.path.join(self.output_dir, "logs")
        
        Path(self.metadata_dir).mkdir(exist_ok=True)
        Path(self.fulltext_dir).mkdir(exist_ok=True)
        Path(self.logs_dir).mkdir(exist_ok=True)
        
        # 파일 이름 베이스 생성
        search_type = "case_reports" if self.case_report_only else "all_papers"
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.file_base = f"pubmed_{search_type}_{self.start_date.replace('/', '')}_{self.end_date.replace('/', '')}_{timestamp}"

    def _setup_logging(self):
        """파일 로깅만 설정 (콘솔 출력은 main_data_collector.py에서 처리)"""
        # 로그 파일 경로
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        log_file = os.path.join(self.logs_dir, f"collection_{timestamp}.log")
        
        # 로거 설정
        self.logger = logging.getLogger("PubMedCaseReportCollector")
        self.logger.setLevel(logging.INFO)
        
        # 이전 핸들러 제거
        for handler in self.logger.handlers[:]:
            self.logger.removeHandler(handler)
        
        # 파일 핸들러만 (콘솔 핸들러 제거)
        file_handler = logging.FileHandler(log_file, encoding='utf-8')
        file_handler.setLevel(logging.INFO)
        
        # 포맷 설정
        formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
        file_handler.setFormatter(formatter)
        
        # 파일 핸들러만 추가 (콘솔 핸들러 제거)
        self.logger.addHandler(file_handler)
        
        self.logger.info("=== PubMed Case Report 논문 수집 시작 ===")
        search_type_desc = "Case Report 논문만" if self.case_report_only else "모든 논문"
        self.logger.info(f"검색 유형: {search_type_desc}")
        self.logger.info(f"검색 쿼리: {self.search_term}")
        self.logger.info(f"기간: {self.start_date} ~ {self.end_date}")
        self.logger.info(f"최대 수집 논문 수: {self.max_papers}")
        self.logger.info(f"출력 디렉토리: {self.output_dir}")

    def _make_api_request(self, url, params, retry_count=0):
        """
        API 요청 함수 (재시도 메커니즘 포함)
        
        Args:
            url (str): API URL
            params (dict): API 파라미터
            retry_count (int): 현재 재시도 횟수
            
        Returns:
            response: API 응답 (성공 시) 또는 None (실패 시)
        """
        # 공통 파라미터 추가
        common_params = {
            'email': self.email,
            'tool': self.tool_name
        }
        
        if self.api_key:
            common_params['api_key'] = self.api_key
            
        params.update(common_params)
        
        try:
            response = requests.get(url, params=params, timeout=30)
            response.raise_for_status()
            return response
        except requests.exceptions.RequestException as e:
            if retry_count < MAX_RETRY_ATTEMPTS:
                self.logger.warning(f"API 요청 실패: {e}. {retry_count + 1}번째 재시도 중...")
                self.stats["retry_attempts"] += 1
                time.sleep(RETRY_DELAY * (retry_count + 1))  # 지수적 백오프
                return self._make_api_request(url, params, retry_count + 1)
            else:
                self.logger.error(f"최대 재시도 횟수 초과. API 요청 실패: {e}")
                return None

    def search_pubmed(self):
        """
        특정 기간의 PubMed Case Report 논문 검색
        
        Returns:
            dict: 검색 결과 정보 (성공 시) 또는 None (실패 시)
        """
        search_desc = "Case Report 논문" if self.case_report_only else "모든 논문"
        self.logger.info(f"PubMed 검색 시작: {search_desc} ({self.start_date} ~ {self.end_date})")
        
        search_url = f"{EUTILS_BASE_URL}esearch.fcgi"
        
        # 검색 쿼리 구성
        if self.search_term and self.search_term.strip():
            # Case Report + 날짜 범위
            search_query = f"{self.search_term} AND {self.start_date}:{self.end_date}[pdat]"
        else:
            # 날짜 범위만 (모든 논문)
            search_query = f"{self.start_date}:{self.end_date}[pdat]"
        
        self.logger.info(f"실제 검색 쿼리: {search_query}")
        
        params = {
            'db': 'pubmed',
            'term': search_query,
            'retmode': 'xml',
            'usehistory': 'y',
            'retmax': 0  # 처음에는 총 개수만 확인
        }
        
        response = self._make_api_request(search_url, params)
        if not response:
            self.logger.error("PubMed 검색 실패")
            return None
        
        try:
            root = ET.fromstring(response.content)
            total_count = int(root.find('.//Count').text)
            web_env = root.find('.//WebEnv').text
            query_key = root.find('.//QueryKey').text
            
            self.logger.info(f"총 {total_count}개 논문 검색됨")
            self.stats["total_papers_found"] = total_count
            
            return {
                'total_count': total_count,
                'web_env': web_env,
                'query_key': query_key,
                'search_query': search_query
            }
        except (ET.ParseError, AttributeError) as e:
            self.logger.error(f"PubMed 검색 결과 파싱 실패: {e}")
            return None

    def fetch_pubmed_papers(self, search_result):
        """
        검색된 논문의 메타데이터 수집 (10,000개 제한 우회)
        
        Args:
            search_result (dict): search_pubmed()의 결과
            
        Returns:
            bool: 성공 여부
        """
        if not search_result:
            return False
        
        # 수집할 논문 수 결정 (최대 max_papers)
        total_papers = search_result['total_count']
        fetch_count = min(total_papers, self.max_papers)
        self.logger.info(f"논문 메타데이터 수집 시작 ({fetch_count}개)")
        
        fetch_url = f"{EUTILS_BASE_URL}efetch.fcgi"
        
        # 배치 처리
        for start in range(0, fetch_count, self.batch_size):
            end = min(start + self.batch_size, fetch_count)
            self.logger.info(f"논문 {start+1}~{end} 수집 중...")
            
            params = {
                'db': 'pubmed',
                'retmode': 'xml',
                'retstart': start,
                'retmax': self.batch_size,
                'WebEnv': search_result['web_env'],
                'query_key': search_result['query_key']
            }
            
            response = self._make_api_request(fetch_url, params)
            if not response:
                self.logger.error(f"논문 {start+1}~{end} 수집 실패")
                continue
                
            try:
                root = ET.fromstring(response.content)
                
                # 각 논문별 정보 추출
                for article in root.findall('.//PubmedArticle'):
                    if len(self.papers) >= self.max_papers:
                        break
                        
                    paper = self._parse_pubmed_article(article)
                    if paper:
                        self.papers.append(paper)
                        
                        # 초록이 있는 논문 수 카운트
                        if paper.get('abstract'):
                            self.stats["papers_with_abstract"] += 1
                            
                        # PMC ID가 있는 논문 수 카운트
                        if paper.get('pmc_id'):
                            self.stats["papers_with_pmc_id"] += 1
                
                # 중간 저장
                if len(self.papers) % 1000 == 0 and len(self.papers) > 0:
                    self.logger.info(f"중간 저장: {len(self.papers)}개 논문 메타데이터 저장 중...")
                    self._save_intermediate_results()
                
            except ET.ParseError as e:
                self.logger.error(f"배치 파싱 실패: {e}")
            
            # API 요청 간격 조절
            delay = 0.1 if self.api_key else 0.5
            time.sleep(delay)
        
        self.stats["papers_collected"] = len(self.papers)
        self.logger.info(f"총 {len(self.papers)}개 논문 메타데이터 수집 완료")
        
        return len(self.papers) > 0

    def _save_intermediate_results(self):
        """중간 결과 저장 (대량 수집 중에 사용)"""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        intermediate_json = os.path.join(self.metadata_dir, f"intermediate_{timestamp}.json")
        
        try:
            with open(intermediate_json, 'w', encoding='utf-8') as f:
                json.dump(self.papers, f, ensure_ascii=False, indent=2)
            self.logger.info(f"중간 결과 저장 완료: {intermediate_json}")
        except Exception as e:
            self.logger.error(f"중간 결과 저장 실패: {e}")

    def _parse_pubmed_article(self, article_element):
        """
        PubMed 논문 XML 요소를 파싱하여 구조화된 데이터로 변환 (기존 형식에 맞춤)
        
        Args:
            article_element: XML 요소 (PubmedArticle)
            
        Returns:
            dict: 구조화된 논문 정보
        """
        try:
            paper = {}
            
            # PMID
            pmid_elem = article_element.find('.//PMID')
            if pmid_elem is None:
                return None
            paper['pmid'] = pmid_elem.text
            
            # 제목
            title_elem = article_element.find('.//ArticleTitle')
            paper['title'] = title_elem.text if title_elem is not None and title_elem.text else ""
            
            # 초록
            abstract_parts = article_element.findall('.//AbstractText')
            abstract_text = []
            
            if abstract_parts:
                for part in abstract_parts:
                    label = part.get('Label')
                    text = part.text if part.text else ""
                    
                    if label:
                        abstract_text.append(f"{label}: {text}")
                    else:
                        abstract_text.append(text)
                        
                paper['abstract'] = " ".join(abstract_text)
            else:
                paper['abstract'] = ""
            
            # 저자 정보
            authors = []
            author_list = article_element.findall('.//Author')
            for author in author_list:
                author_name_parts = []
                
                last_name = author.find('.//LastName')
                fore_name = author.find('.//ForeName')
                initials = author.find('.//Initials')
                
                if last_name is not None and last_name.text:
                    author_name_parts.append(last_name.text)
                
                if fore_name is not None and fore_name.text:
                    author_name_parts.append(fore_name.text)
                elif initials is not None and initials.text:
                    author_name_parts.append(initials.text)
                
                if author_name_parts:
                    authors.append(", ".join(author_name_parts))
            
            paper['authors'] = "; ".join(authors)
            
            # 저널 정보
            journal_elem = article_element.find('.//Journal/Title')
            paper['journal'] = journal_elem.text if journal_elem is not None else ""
            
            # 발행일
            pub_date = article_element.find('.//PubDate')
            if pub_date is not None:
                year = pub_date.find('Year')
                month = pub_date.find('Month')
                day = pub_date.find('Day')
                
                date_parts = []
                if year is not None and year.text:
                    date_parts.append(year.text)
                if month is not None and month.text:
                    date_parts.append(month.text)
                if day is not None and day.text:
                    date_parts.append(day.text)
                    
                paper['publication_date'] = "/".join(date_parts) if date_parts else ""
            else:
                paper['publication_date'] = ""
            
            # DOI
            doi = None
            article_ids = article_element.findall('.//ArticleId')
            for id_elem in article_ids:
                if id_elem.get('IdType') == 'doi' and id_elem.text:
                    doi = id_elem.text
                    break
            
            paper['doi'] = doi if doi else ""
            
            # PMC ID
            pmc_id = None
            for id_elem in article_ids:
                if id_elem.get('IdType') == 'pmc' and id_elem.text:
                    pmc_id = id_elem.text
                    break
            
            paper['pmc_id'] = pmc_id
            
            # MeSH 키워드
            keywords = []
            mesh_terms = article_element.findall('.//MeshHeading/DescriptorName')
            for term in mesh_terms:
                if term.text:
                    keywords.append(term.text)
            paper['keywords'] = "; ".join(keywords)
            
            # Publication Type 확인 (Case Report 여부)
            pub_types = []
            pub_type_elems = article_element.findall('.//PublicationType')
            for pt in pub_type_elems:
                if pt.text:
                    pub_types.append(pt.text)
            paper['publication_types'] = "; ".join(pub_types)
            
            # 기본 필드 추가
            paper['full_text'] = ""  # 나중에 PMC 전문이 있으면 업데이트
            paper['collected_at'] = datetime.now().isoformat()
            
            return paper
            
        except Exception as e:
            self.logger.error(f"논문 정보 파싱 중 오류: {e}")
            return None

    def fetch_pmc_fulltext(self):
        """
        PMC ID가 있는 논문의 전문 수집
        
        Returns:
            bool: 성공 여부
        """
        # PMC ID가 있는 논문만 필터링
        pmc_papers = [p for p in self.papers if p.get('pmc_id')]
        
        if not pmc_papers:
            self.logger.info("PMC ID가 있는 논문이 없습니다.")
            return False
        
        self.logger.info(f"PMC 전문 수집 시작 (총 {len(pmc_papers)}개 논문)")
        
        fetch_url = f"{EUTILS_BASE_URL}efetch.fcgi"
        
        for i, paper in enumerate(pmc_papers):
            pmc_id = paper['pmc_id']
            pmid = paper['pmid']
            
            # PMC 접두사 확인 및 추가/제거
            if pmc_id.startswith('PMC'):
                pmc_id_clean = pmc_id.replace('PMC', '')
            else:
                pmc_id_clean = pmc_id
                pmc_id = f"PMC{pmc_id}"
            
            self.logger.info(f"[{i+1}/{len(pmc_papers)}] PMC ID {pmc_id} 전문 수집 중...")
            
            params = {
                'db': 'pmc',
                'id': pmc_id_clean,
                'retmode': 'xml'
            }
            
            response = self._make_api_request(fetch_url, params)
            if not response:
                self.logger.error(f"PMC ID {pmc_id} 전문 수집 실패")
                self.stats["fulltext_retrieval_failed"] += 1
                continue
                
            try:
                # 전문 텍스트 추출
                fulltext = self._extract_pmc_fulltext(response.content)
                if fulltext:
                    # 해당 논문의 full_text 필드 업데이트
                    for p in self.papers:
                        if p.get('pmid') == pmid:
                            p['full_text'] = fulltext
                            break
                    
                    # 개별 전문 파일 저장 (선택사항)
                    fulltext_file = os.path.join(self.fulltext_dir, f"{pmc_id}_fulltext.txt")
                    with open(fulltext_file, 'w', encoding='utf-8') as f:
                        f.write(fulltext)
                    
                    self.logger.info(f"PMC ID {pmc_id} 전문 수집 및 저장 완료")
                    self.stats["fulltext_retrieved"] += 1
                else:
                    self.logger.warning(f"PMC ID {pmc_id} 전문 파싱 실패")
                    self.stats["fulltext_retrieval_failed"] += 1
                    
            except Exception as e:
                self.logger.error(f"PMC ID {pmc_id} 전문 처리 중 오류: {e}")
                self.stats["fulltext_retrieval_failed"] += 1
                continue
                
            # API 요청 간격 조절
            delay = 0.1 if self.api_key else 0.5
            time.sleep(delay)
            
        self.logger.info(f"총 {self.stats['fulltext_retrieved']}개 논문 전문 수집 완료 "
                         f"(실패: {self.stats['fulltext_retrieval_failed']}개)")
        
        return self.stats["fulltext_retrieved"] > 0

    def _extract_pmc_fulltext(self, xml_content):
        """
        PMC 전문 XML에서 텍스트 추출 (단일 텍스트로 변환)
        
        Args:
            xml_content (bytes): XML 내용
            
        Returns:
            str: 전문 텍스트
        """
        try:
            root = ET.fromstring(xml_content)
            
            # 모든 텍스트 섹션 수집
            all_texts = []
            
            # 제목
            title_elem = root.find(".//article-title")
            if title_elem is not None:
                title_text = ''.join(title_elem.itertext()).strip()
                all_texts.append(f"제목: {title_text}")
            
            # 초록
            abstract_texts = []
            abstract_paras = root.findall(".//abstract//p")
            for p in abstract_paras:
                text = ''.join(p.itertext()).strip()
                if text:
                    abstract_texts.append(text)
            
            if abstract_texts:
                all_texts.append("초록:")
                all_texts.extend(abstract_texts)
            
            # 본문 섹션들
            body = root.find(".//body")
            if body is not None:
                for sec in body.findall(".//sec"):
                    # 섹션 제목
                    sec_title_elem = sec.find(".//title")
                    if sec_title_elem is not None:
                        sec_title = ''.join(sec_title_elem.itertext()).strip()
                        all_texts.append(f"\n{sec_title}:")
                    
                    # 섹션 텍스트
                    for p in sec.findall(".//p"):
                        text = ''.join(p.itertext()).strip()
                        if text:
                            all_texts.append(text)
            
            # 모든 텍스트 병합
            return "\n\n".join(all_texts)
            
        except ET.ParseError as e:
            self.logger.error(f"PMC 전문 XML 파싱 실패: {e}")
            return ""

    def save_metadata_json(self):
        """메타데이터를 JSON 파일로 저장"""
        if not self.papers:
            self.logger.warning("저장할 메타데이터가 없습니다.")
            return False
            
        json_file = os.path.join(self.metadata_dir, f"{self.file_base}.json")
        self.logger.info(f"메타데이터 JSON 저장 중: {json_file}")
        
        try:
            with open(json_file, 'w', encoding='utf-8') as f:
                json.dump(self.papers, f, ensure_ascii=False, indent=2)
                
            self.logger.info(f"메타데이터 JSON 저장 완료: {json_file}")
            return True
            
        except Exception as e:
            self.logger.error(f"메타데이터 JSON 저장 실패: {e}")
            return False

    def save_metadata_csv(self):
        """메타데이터를 CSV 파일로 저장"""
        if not self.papers:
            self.logger.warning("저장할 메타데이터가 없습니다.")
            return False
            
        csv_file = os.path.join(self.metadata_dir, f"{self.file_base}.csv")
        self.logger.info(f"메타데이터 CSV 저장 중: {csv_file}")
        
        try:
            with open(csv_file, 'w', newline='', encoding='utf-8') as f:
                # CSV 헤더 정의
                fieldnames = ['pmid', 'title', 'abstract', 'authors', 'journal', 
                              'publication_date', 'doi', 'keywords', 'publication_types', 
                              'full_text', 'collected_at']
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                
                # 각 논문 데이터 저장
                for paper in self.papers:
                    writer.writerow(paper)
                    
            self.logger.info(f"메타데이터 CSV 저장 완료: {csv_file}")
            return True
            
        except Exception as e:
            self.logger.error(f"메타데이터 CSV 저장 실패: {e}")
            return False

    def save_statistics(self):
        """수집 통계 정보 저장"""
        # 종료 시간 및 소요 시간 기록
        self.stats["end_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        start_time = datetime.strptime(self.stats["start_time"], "%Y-%m-%d %H:%M:%S")
        end_time = datetime.strptime(self.stats["end_time"], "%Y-%m-%d %H:%M:%S")
        elapsed = end_time - start_time
        self.stats["elapsed_seconds"] = elapsed.total_seconds()
        
        # JSON 통계 파일
        stats_file = os.path.join(self.output_dir, "collection_stats.json")
        self.logger.info(f"통계 정보 저장 중: {stats_file}")
        
        try:
            with open(stats_file, 'w', encoding='utf-8') as f:
                json.dump(self.stats, f, ensure_ascii=False, indent=2)
            
            # 사람이 읽기 쉬운 보고서 파일
            report_file = os.path.join(self.output_dir, "collection_report.txt")
            
            with open(report_file, 'w', encoding='utf-8') as f:
                f.write("===== PubMed Case Report 수집 보고서 =====\n\n")
                f.write(f"검색 유형: {self.stats['search_type']}\n")
                f.write(f"검색 쿼리: {self.stats['search_term']}\n")
                f.write(f"기간: {self.stats['date_range']}\n")
                f.write(f"수집 시작: {self.stats['start_time']}\n")
                f.write(f"수집 종료: {self.stats['end_time']}\n")
                f.write(f"소요 시간: {self.stats['elapsed_seconds']:.2f}초\n\n")
                
                f.write("--- 수집 통계 ---\n")
                f.write(f"총 검색된 논문 수: {self.stats['total_papers_found']:,}개\n")
                f.write(f"수집된 논문 수: {self.stats['papers_collected']:,}개\n")
                
                if self.stats['papers_collected'] > 0:
                    abstract_percent = self.stats['papers_with_abstract'] / self.stats['papers_collected'] * 100
                    pmc_percent = self.stats['papers_with_pmc_id'] / self.stats['papers_collected'] * 100
                    
                    f.write(f"초록 포함 논문 수: {self.stats['papers_with_abstract']:,}개 ({abstract_percent:.1f}%)\n")
                    f.write(f"PMC ID 포함 논문 수: {self.stats['papers_with_pmc_id']:,}개 ({pmc_percent:.1f}%)\n")
                    
                    if self.stats['papers_with_pmc_id'] > 0:
                        fulltext_percent = self.stats['fulltext_retrieved'] / self.stats['papers_with_pmc_id'] * 100
                        f.write(f"전문 수집 성공 논문 수: {self.stats['fulltext_retrieved']:,}개 ({fulltext_percent:.1f}%)\n")
                        f.write(f"전문 수집 실패 논문 수: {self.stats['fulltext_retrieval_failed']:,}개\n")
                
                f.write(f"\nAPI 재시도 횟수: {self.stats['retry_attempts']}회\n")
                f.write(f"\n저장 디렉토리: {os.path.abspath(self.output_dir)}")
            
            self.logger.info(f"통계 정보 저장 완료")
            return True
            
        except Exception as e:
            self.logger.error(f"통계 정보 저장 실패: {e}")
            return False

    def run(self):
        """전체 수집 프로세스 실행"""
        try:
            # 1. PubMed 검색
            search_result = self.search_pubmed()
            if not search_result:
                self.logger.error("PubMed 검색 실패, 프로세스 종료")
                return False
            
            # 2. 논문 메타데이터 수집
            if not self.fetch_pubmed_papers(search_result):
                self.logger.error("논문 메타데이터 수집 실패, 프로세스 종료")
                return False
            
            # 3. JSON 및 CSV 저장
            self.save_metadata_json()
            self.save_metadata_csv()
            
            # 4. PMC 전문 수집
            self.fetch_pmc_fulltext()
            
            # 5. 최종 JSON 저장 (full_text가 업데이트된 후)
            self.save_metadata_json()
            self.save_metadata_csv()
            
            # 6. 통계 저장
            self.save_statistics()
            
            self.logger.info("=== PubMed Case Report 논문 수집 완료 ===")
            return True
            
        except Exception as e:
            self.logger.error(f"수집 프로세스 중 오류 발생: {e}")
            return False


if __name__ == "__main__":
    # 코드에서 직접 설정값 지정
    settings = {
        "start_date": "2023/09/01",           # 시작 날짜 (YYYY/MM/DD 형식)
        "end_date": "2023/09/30",             # 종료 날짜 (YYYY/MM/DD 형식) 
        "output_dir": "./case_reports_data",   # 출력 디렉토리
        "max_papers": 50000,                  # 최대 수집 논문 수
        "batch_size": 100,                    # 배치 처리 단위
        "api_key": None,                      # NCBI API 키 (있으면 입력, 없으면 None)
        "email": "minhoi.park.stella@gmail.com",  # 이메일 (권장)
        "tool_name": "PubMedCaseReportCollector", # 도구 이름
        "case_report_only": True              # Case Report만 수집 (True) 또는 모든 논문 (False)
    }
    
    print("=== PubMed Case Report 데이터 수집기 ===")
    print(f"설정된 기간: {settings['start_date']} ~ {settings['end_date']}")
    print(f"검색 유형: {'Case Report 논문만' if settings['case_report_only'] else '모든 논문'}")
    print(f"최대 수집 논문 수: {settings['max_papers']:,}개")
    print(f"출력 디렉토리: {settings['output_dir']}")
    print("\n수집을 시작합니다...")
    
    collector = PubMedCaseReportCollector(
        start_date=settings["start_date"],
        end_date=settings["end_date"],
        output_dir=settings["output_dir"],
        max_papers=settings["max_papers"],
        batch_size=settings["batch_size"],
        api_key=settings["api_key"],
        email=settings["email"],
        tool_name=settings["tool_name"],
        case_report_only=settings["case_report_only"]
    )
    
    success = collector.run()
    
    if success:
        print("\n✅ 데이터 수집이 성공적으로 완료되었습니다!")
        print(f"📁 결과 파일들이 '{settings['output_dir']}' 디렉토리에 저장되었습니다.")
        print("\n파일 구조:")
        print("├── metadata/")
        print("│   ├── [파일명].json  # JSON 형식 메타데이터")
        print("│   └── [파일명].csv   # CSV 형식 메타데이터")
        print("├── fulltext/")
        print("│   └── PMC*.txt       # 개별 논문 전문 파일들")
        print("├── logs/")
        print("│   └── collection_*.log  # 수집 과정 로그")
        print("├── collection_stats.json  # 수집 통계")
        print("└── collection_report.txt  # 수집 보고서")
    else:
        print("\n❌ 데이터 수집 중 오류가 발생했습니다. 로그 파일을 확인해주세요.")
    
    sys.exit(0 if success else 1)