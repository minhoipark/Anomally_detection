#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MedRxiv Collector v6 - 특정 기간의 MedRxiv 프리프린트 논문 수집 도구
- [v6] 파일 로깅(logging) 기능 추가
- [v5] 수집 시작 전 전체 논문 수 확인 기능 추가
- [v5] 주기적인 중간 저장 기능 추가로 데이터 유실 방지
- 변경된 API 응답 키('doi', 'title' 등)에 맞게 코드 수정
- PDF URL 생성 로직 명확화
- API 응답 자동 검증 및 디버깅 기능 추가
"""

import requests
import pandas as pd
import json
import time
import fitz  # PyMuPDF 라이브러리
import logging # 로깅 모듈 추가
from datetime import datetime
from typing import List, Dict, Optional
from pathlib import Path

class MedRxivCollector:
    """
    MedRxiv 데이터 수집 및 full text 접근을 위한 클래스 (안정성 및 편의성 강화)
    """
    
    def __init__(self, start_date: str, end_date: str, output_dir: str = "medrxiv_data", delay: float = 1.0):
        """
        초기화 함수

        Args:
            start_date (str): 시작 날짜 (YYYY-MM-DD 형식)
            end_date (str): 종료 날짜 (YYYY-MM-DD 형식)
            output_dir (str): 데이터 저장 디렉토리
            delay (float): API 요청 간 지연 시간 (초)
        """
        self.api_base = "https://api.medrxiv.org/details/medrxiv"
        self.start_date = start_date
        self.end_date = end_date
        self.delay = delay
        
        # 출력 디렉토리 설정
        self.output_path = Path(output_dir)
        self.metadata_path = self.output_path / "metadata"
        self.pdf_path = self.output_path / "pdfs"
        self.logs_path = self.output_path / "logs" # 로그 디렉토리 경로 추가
        self.metadata_path.mkdir(parents=True, exist_ok=True)
        self.pdf_path.mkdir(parents=True, exist_ok=True)
        self.logs_path.mkdir(parents=True, exist_ok=True) # 로그 디렉토리 생성

        # 로깅 설정 실행
        self._setup_logging()

        # 재사용을 위한 세션 객체 생성
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'MedRxiv-Collector-Bot/1.4 (mailto: your-email@example.com)'
        })
        self.logger.info(f"=== MedRxiv 데이터 수집기 v6 시작 ===")
        self.logger.info(f"기간: {self.start_date} ~ {self.end_date}")
        self.logger.info(f"데이터 저장 경로: {self.output_path.resolve()}")

    def _setup_logging(self):
        """파일 로깅만 설정합니다 (콘솔 출력은 main_data_collector.py에서 처리)."""
        self.logger = logging.getLogger("MedRxivCollector")
        self.logger.setLevel(logging.INFO)
        
        # 이미 핸들러가 설정되어 있으면 중복 추가 방지
        if self.logger.hasHandlers():
            self.logger.handlers.clear()

        # 로그 파일명 설정
        log_file = self.logs_path / f"collection_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        
        # 파일 핸들러만: 로그를 파일에 저장 (콘솔 출력 제거)
        file_handler = logging.FileHandler(log_file, encoding='utf-8')
        file_handler.setLevel(logging.INFO)
        
        # 로그 포맷 설정
        formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
        file_handler.setFormatter(formatter)
        
        # 로거에 파일 핸들러만 추가 (콘솔 핸들러 제거)
        self.logger.addHandler(file_handler)

    def get_total_count(self) -> int:
        """
        API를 호출하여 지정된 기간의 총 논문 수를 미리 확인합니다.
        
        Returns:
            int: 총 논문 수. 실패 시 0.
        """
        url = f"{self.api_base}/{self.start_date}/{self.end_date}/0"
        try:
            self.logger.info("🔍 해당 기간의 전체 논문 수를 확인 중입니다...")
            response = self.session.get(url, timeout=30)
            response.raise_for_status()
            data = response.json()
            total_count = data.get('messages', [{}])[0].get('total', 0)
            return total_count
        except Exception as e:
            self.logger.error(f"❌ 전체 논문 수 확인 실패: {e}")
            return 0

    def _extract_text_from_pdf(self, doi: str, pdf_url: str) -> str:
        """
        주어진 URL에서 PDF를 다운로드하고 텍스트를 추출합니다.
        """
        safe_doi = doi.replace('/', '_').replace('.', '-')
        pdf_file_path = self.pdf_path / f"{safe_doi}.pdf"
        
        try:
            self.logger.info(f"  -> PDF 다운로드 중: {doi}")
            response = self.session.get(pdf_url, timeout=60)
            response.raise_for_status()
            
            with open(pdf_file_path, 'wb') as f:
                f.write(response.content)

            text = ""
            with fitz.open(pdf_file_path) as doc:
                for page in doc:
                    text += page.get_text()
            
            self.logger.info(f"  -> 텍스트 추출 완료 (길이: {len(text)})")
            return text.strip()
            
        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 404:
                self.logger.warning(f"  -> ⚠️ PDF를 찾을 수 없음 (404): {pdf_url}")
            else:
                self.logger.error(f"  -> ❌ PDF 다운로드 실패 (HTTP 오류): {doi}, 오류: {e}")
        except requests.exceptions.RequestException as e:
            self.logger.error(f"  -> ❌ PDF 다운로드 실패 (연결 오류): {doi}, 오류: {e}")
        except Exception as e:
            self.logger.error(f"  -> ❌ PDF 텍스트 추출 실패: {doi}, 오류: {e}")
        
        return ""

    def fetch_all_papers(self, max_papers: int = 1000000, total_count: int = 0) -> List[Dict]:
        """
        지정된 기간의 모든 논문 메타데이터와 전문을 수집합니다.
        """
        all_papers = []
        cursor = 0
        
        self.logger.info(f"\n📚 MedRxiv 논문 메타데이터 수집 시작 (총 {total_count}개 중 최대 {max_papers}개 수집 예정)")
        
        while len(all_papers) < max_papers:
            url = f"{self.api_base}/{self.start_date}/{self.end_date}/{cursor}"
            
            try:
                self.logger.info(f"🔄 API 요청 (페이지 시작: {cursor}, 현재 {len(all_papers)}개 수집)...")
                response = self.session.get(url, timeout=30)
                response.raise_for_status()
                data = response.json()
                
                collection = data.get('collection')
                if not collection:
                    self.logger.info("✅ API가 빈 collection을 반환했습니다. 수집 종료.")
                    break
                
                batch_size = len(collection)
                self.logger.info(f"📄 {batch_size}개 논문 메타데이터 수신 완료.")

                for i, item in enumerate(collection):
                    if len(all_papers) >= max_papers:
                        break

                    doi = item.get('doi')
                    paper = {
                        "doi": doi,
                        "title": item.get('title'),
                        "authors": item.get('authors'),
                        "publication_date": item.get('date'),
                        "abstract": item.get('abstract'),
                        "journal": "medrxiv",
                        "full_text": ""
                    }
                    
                    self.logger.info(f"  [{len(all_papers) + 1}/{max_papers}] 처리 중: {paper.get('title', '제목 없음')[:60]}...")
                    
                    # PDF 다운로드는 선택적으로 (성능 향상을 위해)
                    if doi :  
                        pdf_url = f"https://www.medrxiv.org/content/{doi}.full.pdf"
                        paper['pdf_url'] = pdf_url
                        paper['full_text'] = self._extract_text_from_pdf(doi, pdf_url)
                    else:
                        paper['pdf_url'] = ""
                        paper['full_text'] = ""
                    
                    all_papers.append(paper)

                    # 100개 단위로 중간 저장
                    if len(all_papers) % 100 == 0 and len(all_papers) > 0:
                        self.logger.info(f"\n💾 중간 저장 진행... ({len(all_papers)}개)")
                        self.save_results(all_papers, f"medrxiv_data_{self.start_date}_to_{self.end_date}_partial")

                if cursor + batch_size >= total_count:
                    self.logger.info("✅ 모든 페이지를 수집했습니다.")
                    break
                
                cursor += batch_size
                time.sleep(self.delay)
                
            except requests.exceptions.RequestException as e:
                self.logger.error(f"❌ API 요청 중 심각한 오류 발생: {e}")
                break
            except json.JSONDecodeError:
                self.logger.error(f"❌ 수신된 데이터를 JSON으로 파싱할 수 없습니다.")
                self.logger.error(f"   -> 원본 응답: {response.text}")
                break

        self.logger.info(f"\n🎉 총 {len(all_papers)}개의 논문 수집 완료!")
        return all_papers

    def collect_fulltext_data(self, start_date: str, end_date: str) -> List[Dict]:
        """
        MedRxiv 전문 데이터 수집 메서드 (main_data_collector.py 호환용)
        """
        self.start_date = start_date
        self.end_date = end_date
        
        # 1. 전체 논문 수 확인
        total_papers = self.get_total_count()
        if total_papers == 0:
            self.logger.warning("해당 기간에 수집할 논문이 없습니다.")
            return []
            
        self.logger.info(f"✅ 확인 완료: 해당 기간에 총 {total_papers}개의 논문이 있습니다.")
        
        # 2. 지정된 기간의 모든 논문 수집
        papers_data = self.fetch_all_papers(max_papers=100000, total_count=total_papers)
        
        # 3. 최종 결과 저장
        if papers_data:
            filename = f"medrxiv_data_{start_date}_to_{end_date}_final"
            self.save_results(papers_data, filename)
        
        return papers_data

    def save_to_csv(self, filename: str = None) -> str:
        """CSV 저장 (main_data_collector.py 호환용)"""
        if not hasattr(self, 'collected_data') or not self.collected_data:
            return ""
        
        if filename is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"medrxiv_collection_{timestamp}.csv"
        
        try:
            filepath = self.metadata_path / filename
            df = pd.DataFrame(self.collected_data)
            df.to_csv(filepath, index=False, encoding='utf-8-sig')
            self.logger.info(f"CSV 저장 완료: {filepath}")
            return str(filepath)
        except Exception as e:
            self.logger.error(f"CSV 저장 실패: {e}")
            return ""

    def save_to_json(self, filename: str = None) -> str:
        """JSON 저장 (main_data_collector.py 호환용)"""
        if not hasattr(self, 'collected_data') or not self.collected_data:
            return ""
        
        if filename is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"medrxiv_collection_{timestamp}.json"
        
        try:
            filepath = self.metadata_path / filename
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(self.collected_data, f, ensure_ascii=False, indent=2)
            self.logger.info(f"JSON 저장 완료: {filepath}")
            return str(filepath)
        except Exception as e:
            self.logger.error(f"JSON 저장 실패: {e}")
            return ""

    def save_results(self, papers: List[Dict], filename_prefix: str):
        """
        수집된 결과를 CSV와 JSON 파일로 저장합니다.
        """
        if not papers:
            self.logger.warning("❌ 저장할 데이터가 없습니다.")
            return
        
        output_file = self.metadata_path / filename_prefix
        
        df = pd.DataFrame(papers)
        
        csv_path = f"{output_file}.csv"
        df.to_csv(csv_path, index=False, encoding='utf-8-sig')
        self.logger.info(f"💾 CSV 파일 저장 완료: {csv_path}")
        
        json_path = f"{output_file}.json"
        df.to_json(json_path, orient='records', indent=2, force_ascii=False)
        self.logger.info(f"💾 JSON 파일 저장 완료: {json_path}")


def main(start_date=None, end_date=None, output_dir=None, max_papers=None):
    """
    메인 실행 함수 - 매개변수로 설정을 받음
    """
    # 매개변수가 제공되지 않은 경우 기본값 사용
    start_date = start_date or "2023-09-01"
    end_date = end_date or "2023-09-30"
    output_dir = output_dir or "medrxiv_collection_results"
    max_papers = max_papers or 50000
    
    collector = MedRxivCollector(
        start_date=start_date,
        end_date=end_date,
        output_dir=output_dir
    )
    
    # 1. 전체 논문 수 확인
    total_papers = collector.get_total_count()
    if total_papers == 0:
        collector.logger.warning("해당 기간에 수집할 논문이 없습니다. 프로그램을 종료합니다.")
        return []
        
    collector.logger.info(f"✅ 확인 완료: 해당 기간에 총 {total_papers}개의 논문이 있습니다.")
    
    # 2. 지정된 기간의 모든 논문 수집
    papers_data = collector.fetch_all_papers(max_papers=max_papers, total_count=total_papers)
    
    # 3. 최종 결과 저장
    if papers_data:
        filename = f"medrxiv_data_{start_date}_to_{end_date}_final"
        collector.save_results(papers_data, filename)
    
    collector.logger.info("\n🎉 모든 작업이 완료되었습니다!")
    
    return papers_data


if __name__ == "__main__":
    main()
