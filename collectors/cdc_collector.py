import requests
import feedparser
import csv
import json
import logging
from datetime import datetime, timedelta
from bs4 import BeautifulSoup
import time
import os
import re
from urllib.parse import urljoin
import pandas as pd
from typing import List, Dict, Optional
import sys
from functools import wraps

class EnhancedMMWRDataCollector:
    def __init__(self, start_date: str, end_date: str, output_dir: str = './mmwr_data'):
        """
        향상된 CDC MMWR 데이터 수집기 - JSON 저장 기능 추가
        
        Args:
            start_date: 시작 날짜 (YYYY-MM-DD)
            end_date: 종료 날짜 (YYYY-MM-DD)
            output_dir: 출력 디렉토리
        """
        self.start_date = datetime.strptime(start_date, '%Y-%m-%d')
        self.end_date = datetime.strptime(end_date, '%Y-%m-%d')
        self.output_dir = output_dir
        self.date_range_str = f"{start_date}_to_{end_date}"
        
        # 파일 경로 설정
        self.csv_file = os.path.join(output_dir, f'mmwr_reports_{self.date_range_str}.csv')
        self.json_file = os.path.join(output_dir, f'mmwr_reports_{self.date_range_str}.json')
        self.log_file = os.path.join(output_dir, f'mmwr_collection_{self.date_range_str}.log')
        self.progress_file = os.path.join(output_dir, f'progress_{self.date_range_str}.json')
        self.summary_file = os.path.join(output_dir, f'final_summary_{self.date_range_str}.json')
        self.debug_file = os.path.join(output_dir, f'debug_rss_data_{self.date_range_str}.json')
        
        # 출력 디렉토리 생성
        os.makedirs(output_dir, exist_ok=True)
        
        # 로깅 설정
        self.setup_logging()
        
        # 세션 설정
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        })
        
        # 진행 상태 추적
        self.progress = {
            'processed_reports': set(),
            'failed_reports': [],
            'total_reports': 0,
            'completed_reports': 0,
            'failed_count': 0,
            'last_update': datetime.now().isoformat()
        }
        
        # 수집된 데이터 저장
        self.collected_reports = []
        
        # 기존 진행 상태 로드
        self.load_progress()
        
        # CSV 파일 초기화
        self.initialize_csv()
        
        self.logger.info(f"Enhanced MMWR Data Collector initialized for period: {start_date} to {end_date}")
        self.logger.info(f"Output files: CSV={self.csv_file}, JSON={self.json_file}")
    
    def setup_logging(self):
        """향상된 로깅 설정"""
        for handler in logging.root.handlers[:]:
            logging.root.removeHandler(handler)
        
        self.logger = logging.getLogger('MMWRCollector')
        self.logger.setLevel(logging.DEBUG)
        
        # 파일 핸들러
        file_handler = logging.FileHandler(self.log_file, encoding='utf-8')
        file_handler.setLevel(logging.DEBUG)
        file_formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(funcName)s:%(lineno)d - %(message)s'
        )
        file_handler.setFormatter(file_formatter)
        
        # 콘솔 핸들러
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(logging.INFO)
        console_formatter = logging.Formatter(
            '%(asctime)s - %(levelname)s - %(message)s'
        )
        console_handler.setFormatter(console_formatter)
        
        self.logger.addHandler(file_handler)
        self.logger.addHandler(console_handler)
        
        self.logger.info("="*80)
        self.logger.info("MMWR Data Collection Session Started")
        self.logger.info("="*80)
    
    def load_progress(self):
        """기존 진행 상태 로드"""
        if os.path.exists(self.progress_file):
            try:
                with open(self.progress_file, 'r', encoding='utf-8') as f:
                    saved_progress = json.load(f)
                
                self.progress['processed_reports'] = set(saved_progress.get('processed_reports', []))
                self.progress['failed_reports'] = saved_progress.get('failed_reports', [])
                self.progress['total_reports'] = saved_progress.get('total_reports', 0)
                self.progress['completed_reports'] = saved_progress.get('completed_reports', 0)
                self.progress['failed_count'] = saved_progress.get('failed_count', 0)
                
                self.logger.info(f"Loaded existing progress: {len(self.progress['processed_reports'])} reports already processed")
                
            except Exception as e:
                self.logger.error(f"Failed to load progress file: {e}")
                self.logger.info("Starting fresh collection")
    
    def save_progress(self):
        """진행 상태 저장"""
        try:
            progress_data = {
                'processed_reports': list(self.progress['processed_reports']),
                'failed_reports': self.progress['failed_reports'],
                'total_reports': self.progress['total_reports'],
                'completed_reports': self.progress['completed_reports'],
                'failed_count': self.progress['failed_count'],
                'last_update': datetime.now().isoformat()
            }
            
            with open(self.progress_file, 'w', encoding='utf-8') as f:
                json.dump(progress_data, f, indent=2, ensure_ascii=False)
            
            self.logger.debug(f"Progress saved: {self.progress['completed_reports']}/{self.progress['total_reports']} completed")
            
        except Exception as e:
            self.logger.error(f"Failed to save progress: {e}")
    
    def initialize_csv(self):
        """CSV 파일 초기화"""
        if not os.path.exists(self.csv_file):
            try:
                with open(self.csv_file, 'w', newline='', encoding='utf-8-sig') as f:
                    writer = csv.writer(f)
                    writer.writerow([
                        'title', 'description', 'link', 'pub_date', 'pub_date_str', 
                        'categories', 'guid', 'full_text', 'collection_timestamp', 'status'
                    ])
                
                self.logger.info(f"Initialized new CSV file: {self.csv_file}")
                
            except Exception as e:
                self.logger.error(f"Failed to initialize CSV file: {e}")
                raise
    
    def append_to_csv(self, report_data: Dict):
        """CSV에 개별 보고서 추가"""
        try:
            with open(self.csv_file, 'a', newline='', encoding='utf-8-sig') as f:
                writer = csv.writer(f)
                writer.writerow([
                    report_data['title'],
                    report_data['description'],
                    report_data['link'],
                    report_data['pub_date'],
                    report_data['pub_date_str'],
                    report_data['categories'],
                    report_data['guid'],
                    report_data['full_text'],
                    report_data['collection_timestamp'],
                    report_data['status']
                ])
            
            self.logger.debug(f"Added report to CSV: {report_data['title'][:50]}...")
            
        except Exception as e:
            self.logger.error(f"Failed to append to CSV: {e}")
            raise
    
    def save_json_data(self):
        """JSON 파일에 수집된 데이터 저장"""
        try:
            # datetime 객체를 JSON 직렬화 가능한 형태로 변환
            json_data = []
            for report in self.collected_reports:
                json_report = report.copy()
                # datetime 객체를 ISO 형식 문자열로 변환
                if isinstance(json_report.get('pub_date'), datetime):
                    json_report['pub_date'] = json_report['pub_date'].isoformat()
                json_data.append(json_report)
            
            with open(self.json_file, 'w', encoding='utf-8') as f:
                json.dump(json_data, f, indent=2, ensure_ascii=False)
            
            self.logger.info(f"Saved {len(json_data)} reports to JSON file: {self.json_file}")
            
        except Exception as e:
            self.logger.error(f"Failed to save JSON data: {e}")
            raise
    
    def analyze_rss_feed(self, feed_entries):
        """RSS 피드 분석 및 디버그 정보 생성"""
        try:
            # RSS 피드 메타데이터 분석
            total_entries = len(feed_entries)
            
            # 날짜 분석
            dates_with_data = []
            dates_without_data = 0
            
            for entry in feed_entries:
                pub_date = None
                if hasattr(entry, 'published_parsed') and entry.published_parsed:
                    pub_date = datetime(*entry.published_parsed[:6])
                elif hasattr(entry, 'published'):
                    pub_date = self.parse_report_date(entry.published)
                
                if pub_date:
                    dates_with_data.append(pub_date)
                else:
                    dates_without_data += 1
            
            # 날짜 범위 분석
            if dates_with_data:
                earliest_date = min(dates_with_data)
                latest_date = max(dates_with_data)
                
                # 2023년 9월 데이터 카운트
                september_2023_count = len([d for d in dates_with_data 
                                           if d.year == 2023 and d.month == 9])
                august_31_2023_count = len([d for d in dates_with_data 
                                          if d.year == 2023 and d.month == 8 and d.day == 31])
            else:
                earliest_date = latest_date = None
                september_2023_count = august_31_2023_count = 0
            
            # 디버그 정보 구성
            debug_info = {
                'feed_metadata': {
                    'total_entries': total_entries,
                    'entries_with_dates': len(dates_with_data),
                    'entries_without_dates': dates_without_data,
                    'earliest_date': earliest_date.isoformat() if earliest_date else None,
                    'latest_date': latest_date.isoformat() if latest_date else None,
                    'september_2023_entries': september_2023_count,
                    'august_31_2023_entries': august_31_2023_count
                },
                'sample_entries': [
                    {
                        'title': entry.title if hasattr(entry, 'title') else 'No title',
                        'published': entry.published if hasattr(entry, 'published') else 'No date',
                        'link': entry.link if hasattr(entry, 'link') else 'No link'
                    }
                    for entry in feed_entries[:10]  # 처음 10개만 샘플로
                ],
                'date_analysis': {
                    'total_unique_dates': len(set(d.date() for d in dates_with_data)),
                    'year_distribution': {}
                }
            }
            
            # 연도별 분포 계산
            if dates_with_data:
                year_counts = {}
                for date in dates_with_data:
                    year = date.year
                    year_counts[year] = year_counts.get(year, 0) + 1
                debug_info['date_analysis']['year_distribution'] = year_counts
            
            # 디버그 파일 저장
            with open(self.debug_file, 'w', encoding='utf-8') as f:
                json.dump(debug_info, f, indent=2, ensure_ascii=False)
            
            self.logger.info(f"RSS feed analysis saved to: {self.debug_file}")
            self.logger.info(f"Feed contains {total_entries} entries spanning {earliest_date} to {latest_date}")
            self.logger.info(f"September 2023 entries: {september_2023_count}")
            self.logger.info(f"August 31, 2023 entries: {august_31_2023_count}")
            
            return debug_info
            
        except Exception as e:
            self.logger.error(f"Failed to analyze RSS feed: {e}")
            return None
    
    def fetch_rss_feed(self):
        """RSS 피드 데이터 수집"""
        rss_url = 'https://www.cdc.gov/mmwr/rss/mmwr.xml'
        
        try:
            self.logger.info(f"Fetching RSS feed from: {rss_url}")
            response = self.session.get(rss_url, timeout=30)
            response.raise_for_status()
            
            feed = feedparser.parse(response.content)
            self.logger.info(f"Successfully parsed RSS feed with {len(feed.entries)} entries")
            
            # RSS 피드 분석
            self.analyze_rss_feed(feed.entries)
            
            return feed.entries
            
        except Exception as e:
            self.logger.error(f"Failed to fetch RSS feed: {e}")
            raise
    
    def parse_report_date(self, date_str) -> Optional[datetime]:
        """날짜 파싱 - 더 많은 형식 지원"""
        if not date_str:
            return None
            
        date_formats = [
            '%a, %d %b %Y %H:%M:%S %Z',
            '%a, %d %b %Y %H:%M:%S GMT',
            '%a, %d %b %Y %H:%M:%S EST',
            '%a, %d %b %Y %H:%M:%S EDT',
            '%Y-%m-%d %H:%M:%S',
            '%Y-%m-%d',
            '%d %b %Y',
            '%b %d, %Y',
            '%m/%d/%Y',
            '%d/%m/%Y'
        ]
        
        for fmt in date_formats:
            try:
                return datetime.strptime(date_str, fmt)
            except ValueError:
                continue
        
        try:
            if hasattr(date_str, 'timetuple'):
                return datetime(*date_str.timetuple()[:6])
        except:
            pass
        
        self.logger.warning(f"Failed to parse date: {date_str}")
        return None
    
    def is_date_in_range(self, date_obj: datetime) -> bool:
        """날짜 범위 확인"""
        if not date_obj:
            return False
        return self.start_date <= date_obj <= self.end_date
    
    def extract_report_content(self, url: str) -> str:
        """보고서 내용 추출"""
        try:
            self.logger.debug(f"Extracting content from: {url}")
            
            time.sleep(1)  # 서버 부하 방지
            
            response = self.session.get(url, timeout=30)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.content, 'html.parser')
            
            # 여러 콘텐츠 선택자 시도
            content_selectors = [
                'div.content-area',
                'div.main-content',
                'article',
                'div.body-content',
                'div.content',
                'main',
                'div.syndicate',
                'div.row'
            ]
            
            content = None
            used_selector = None
            
            for selector in content_selectors:
                content = soup.select_one(selector)
                if content:
                    used_selector = selector
                    break
            
            if not content:
                content = soup.find('body')
                used_selector = 'body'
            
            if content:
                # 불필요한 요소 제거
                for element in content.find_all(['script', 'style', 'nav', 'footer', 'header']):
                    element.decompose()
                
                # 텍스트 추출
                text = content.get_text(separator='\n', strip=True)
                text = re.sub(r'\n\s*\n', '\n\n', text)
                
                self.logger.debug(f"Extracted {len(text)} characters using selector: {used_selector}")
                return text
            
            return "Content not found"
            
        except Exception as e:
            self.logger.error(f"Failed to extract content from {url}: {e}")
            return f"Error extracting content: {str(e)}"
    
    def process_single_report(self, entry) -> Optional[Dict]:
        """개별 보고서 처리"""
        try:
            # 날짜 파싱
            pub_date = None
            if hasattr(entry, 'published_parsed') and entry.published_parsed:
                pub_date = datetime(*entry.published_parsed[:6])
            elif hasattr(entry, 'published'):
                pub_date = self.parse_report_date(entry.published)
            
            if not pub_date or not self.is_date_in_range(pub_date):
                self.logger.debug(f"Skipping report outside date range: {pub_date}")
                return None
            
            # GUID 생성
            guid = entry.id if hasattr(entry, 'id') else entry.link
            
            # 이미 처리된 보고서인지 확인
            if guid in self.progress['processed_reports']:
                self.logger.debug(f"Skipping already processed report: {guid}")
                return None
            
            # 카테고리 추출
            categories = []
            if hasattr(entry, 'tags'):
                categories = [tag.term for tag in entry.tags]
            
            # 기본 보고서 데이터
            report_data = {
                'title': entry.title if hasattr(entry, 'title') else 'No title',
                'description': entry.description if hasattr(entry, 'description') else 'No description',
                'link': entry.link if hasattr(entry, 'link') else '',
                'pub_date': pub_date,
                'pub_date_str': pub_date.strftime('%Y-%m-%d'),
                'categories': ', '.join(categories),
                'guid': guid,
                'collection_timestamp': datetime.now().isoformat(),
                'status': 'processing'
            }
            
            self.logger.info(f"Processing report: {report_data['title'][:50]}...")
            
            # 전체 텍스트 추출
            full_text = self.extract_report_content(report_data['link'])
            report_data['full_text'] = full_text
            report_data['status'] = 'completed'
            
            # CSV에 즉시 저장
            self.append_to_csv(report_data)
            
            # 메모리에도 저장 (JSON 파일용)
            self.collected_reports.append(report_data)
            
            # 진행 상태 업데이트
            self.progress['processed_reports'].add(guid)
            self.progress['completed_reports'] += 1
            
            self.logger.info(f"Successfully processed report: {report_data['title'][:50]}...")
            
            return report_data
            
        except Exception as e:
            self.logger.error(f"Error processing report: {e}")
            
            # 실패한 보고서 기록
            failure_record = {
                'title': getattr(entry, 'title', 'Unknown'),
                'link': getattr(entry, 'link', 'Unknown'),
                'error': str(e),
                'timestamp': datetime.now().isoformat()
            }
            
            self.progress['failed_reports'].append(failure_record)
            self.progress['failed_count'] += 1
            
            return None
    
    def collect_reports(self):
        """보고서 수집 메인 로직"""
        self.logger.info("Starting enhanced report collection...")
        
        # RSS 피드 수집
        rss_entries = self.fetch_rss_feed()
        
        # 날짜 범위 내 보고서 필터링
        target_entries = []
        for entry in rss_entries:
            pub_date = None
            if hasattr(entry, 'published_parsed') and entry.published_parsed:
                pub_date = datetime(*entry.published_parsed[:6])
            elif hasattr(entry, 'published'):
                pub_date = self.parse_report_date(entry.published)
            
            if pub_date and self.is_date_in_range(pub_date):
                target_entries.append(entry)
        
        self.progress['total_reports'] = len(target_entries)
        self.logger.info(f"Found {len(target_entries)} reports in the target date range")
        
        # 이미 처리된 보고서 수 확인
        already_processed = len(self.progress['processed_reports'])
        remaining = len(target_entries) - already_processed
        
        if already_processed > 0:
            self.logger.info(f"Resuming collection: {already_processed} reports already processed, {remaining} remaining")
        
        # 개별 보고서 처리
        processed_count = 0
        for i, entry in enumerate(target_entries, 1):
            self.logger.info(f"Progress: {i}/{len(target_entries)} - Processing report...")
            
            try:
                result = self.process_single_report(entry)
                if result:
                    processed_count += 1
                    
                    # 진행 상태 주기적 저장 (5개마다)
                    if processed_count % 5 == 0:
                        self.save_progress()
                        # JSON 파일도 중간 저장
                        self.save_json_data()
                        self.logger.info(f"Processed {processed_count} reports, progress saved")
                
            except Exception as e:
                self.logger.error(f"Unexpected error processing report {i}: {e}")
                continue
        
        # 최종 저장
        self.save_progress()
        self.save_json_data()
        
        self.logger.info(f"Collection completed! Processed {processed_count} reports")
        self.logger.info(f"Total completed: {self.progress['completed_reports']}")
        self.logger.info(f"Total failed: {self.progress['failed_count']}")
        
        return processed_count
    
    def generate_final_summary(self):
        """최종 요약 생성"""
        try:
            # CSV 파일 읽기
            if os.path.exists(self.csv_file):
                df = pd.read_csv(self.csv_file)
                
                # 날짜별 분포 계산
                date_distribution = df['pub_date_str'].value_counts().sort_index().to_dict()
                
                # 텍스트 길이 통계
                text_lengths = df['full_text'].str.len()
                
                summary = {
                    'collection_info': {
                        'collection_date': datetime.now().isoformat(),
                        'date_range': {
                            'start': self.start_date.strftime('%Y-%m-%d'),
                            'end': self.end_date.strftime('%Y-%m-%d')
                        },
                        'output_files': {
                            'csv_file': self.csv_file,
                            'json_file': self.json_file,
                            'log_file': self.log_file,
                            'progress_file': self.progress_file,
                            'debug_file': self.debug_file
                        }
                    },
                    'statistics': {
                        'total_reports_found': self.progress['total_reports'],
                        'successfully_processed': self.progress['completed_reports'],
                        'failed_processing': self.progress['failed_count'],
                        'success_rate': f"{(self.progress['completed_reports'] / max(self.progress['total_reports'], 1)) * 100:.1f}%"
                    },
                    'content_analysis': {
                        'date_distribution': date_distribution,
                        'text_length_stats': {
                            'mean': int(text_lengths.mean()),
                            'median': int(text_lengths.median()),
                            'min': int(text_lengths.min()),
                            'max': int(text_lengths.max())
                        }
                    },
                    'failed_reports': self.progress['failed_reports'] if self.progress['failed_reports'] else []
                }
                
                # 요약 파일 저장
                with open(self.summary_file, 'w', encoding='utf-8') as f:
                    json.dump(summary, f, indent=2, ensure_ascii=False)
                
                self.logger.info(f"Final summary saved to: {self.summary_file}")
                
                return summary
            
        except Exception as e:
            self.logger.error(f"Failed to generate final summary: {e}")
            return None
    
    def print_collection_summary(self):
        """수집 결과 콘솔 출력"""
        print("\n" + "="*80)
        print("MMWR DATA COLLECTION SUMMARY")
        print("="*80)
        
        print(f"Period: {self.start_date.strftime('%Y-%m-%d')} to {self.end_date.strftime('%Y-%m-%d')}")
        print(f"Total Reports Found: {self.progress['total_reports']}")
        print(f"Successfully Processed: {self.progress['completed_reports']}")
        print(f"Failed Processing: {self.progress['failed_count']}")
        
        if self.progress['total_reports'] > 0:
            success_rate = (self.progress['completed_reports'] / self.progress['total_reports']) * 100
            print(f"Success Rate: {success_rate:.1f}%")
        
        print(f"\nOutput Files:")
        print(f"  - CSV Data: {self.csv_file}")
        print(f"  - JSON Data: {self.json_file}")
        print(f"  - Log File: {self.log_file}")
        print(f"  - Progress File: {self.progress_file}")
        print(f"  - Debug File: {self.debug_file}")
        print(f"  - Summary File: {self.summary_file}")
        
        if self.progress['failed_reports']:
            print(f"\nFailed Reports:")
            for failure in self.progress['failed_reports']:
                print(f"  - {failure['title']}: {failure['error']}")
        
        print("="*80)

def main():
    """메인 실행 함수"""
    try:
        # 2023년 8월 31일부터 9월 30일까지 데이터 수집
        collector = EnhancedMMWRDataCollector(
            start_date='2023-08-31',  # 8월 31일부터 시작
            end_date='2023-09-30',
            output_dir='./output'
        )
        
        # 보고서 수집
        processed_count = collector.collect_reports()
        
        # 최종 요약 생성
        summary = collector.generate_final_summary()
        
        # 결과 출력
        collector.print_collection_summary()
        
        if summary:
            print(f"\n✅ Collection completed successfully!")
            print(f"📊 {processed_count} reports processed")
            print(f"💾 Data saved in both CSV and JSON formats")
            print(f"📄 Full summary available in: {collector.summary_file}")
        
    except KeyboardInterrupt:
        print("\n⚠️  Collection interrupted by user")
        print("💾 Progress has been saved and can be resumed later")
    except Exception as e:
        print(f"\n❌ Collection failed: {e}")
        print("📋 Check the log file for detailed error information")

if __name__ == "__main__":
    main()
