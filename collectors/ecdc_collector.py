#!/usr/bin/env python3
"""
Enhanced ECDC Data Collector
============================

2023년 9월 기간의 모든 ECDC 데이터를 완전히 수집하는 개선된 코드
"""

import requests
from bs4 import BeautifulSoup
import pandas as pd
from datetime import datetime, timedelta
import json
import time
import os
import re
from urllib.parse import urljoin, urlparse, parse_qs
import calendar
from dateutil import parser as date_parser

# ==============================
# 설정
# ==============================

# 기본 설정 (main 함수에서 사용)
DEFAULT_START_DATE = datetime(2023, 9, 1)
DEFAULT_END_DATE = datetime(2023, 9, 30)
DEFAULT_OUTPUT_DIR = os.path.join(os.getcwd(), 'collected_data', 'ECDC')

class EnhancedECDCScraper:
    def __init__(self, start_date, end_date, output_dir=None):
        self.start_date = start_date
        self.end_date = end_date
        self.base_url = "https://www.ecdc.europa.eu"
        
        self.output_dir = output_dir or os.path.join('data', 'ECDC')
        os.makedirs(self.output_dir, exist_ok=True)
        
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1'
        })
        
        print(f"🎯 타겟 기간: {start_date.strftime('%Y-%m-%d')} ~ {end_date.strftime('%Y-%m-%d')}")
        print(f"📁 출력 디렉토리: {self.output_dir}")
        
    def search_with_filters(self):
        """ECDC 검색 API를 활용한 정확한 데이터 수집"""
        print("🔍 Enhanced 검색 시작...")
        all_items = []
        
        # 날짜 범위 파라미터 생성
        date_filter = f"period:custom:{self.start_date.strftime('%Y-%m-%d')},{self.end_date.strftime('%Y-%m-%d')}"
        
        # 카테고리 필터들
        category_filters = [
            "categories:1307",  # News
            "categories:1308",  # Publications  
            "categories:1309",  # Threats
            "categories:1310",  # Surveillance
        ]
        
        # 각 카테고리별로 검색
        for category_filter in category_filters:
            print(f"   📂 카테고리: {category_filter}")
            
            # 페이지네이션 처리
            page = 0
            while True:
                try:
                    # 검색 파라미터 구성
                    params = {
                        's': '',
                        'f[0]': date_filter,
                        'f[1]': category_filter,
                        'page': page if page > 0 else ''
                    }
                    
                    # 빈 값 제거
                    params = {k: v for k, v in params.items() if v != ''}
                    
                    print(f"      📄 페이지 {page + 1} 수집 중...")
                    
                    response = self.session.get(f"{self.base_url}/en/search", params=params, timeout=30)
                    
                    if response.status_code != 200:
                        print(f"      ❌ HTTP {response.status_code} 오류")
                        break
                    
                    soup = BeautifulSoup(response.content, 'html.parser')
                    
                    # 결과 추출
                    items = self.extract_search_results(soup)
                    
                    if not items:
                        print(f"      ⏹️ 더 이상 결과 없음")
                        break
                    
                    # 날짜 필터링
                    filtered_items = []
                    for item in items:
                        if self.is_item_in_date_range(item):
                            filtered_items.append(item)
                    
                    all_items.extend(filtered_items)
                    print(f"      ✅ {len(filtered_items)}개 수집")
                    
                    # 다음 페이지 확인
                    if not self.has_next_page(soup):
                        print(f"      🔚 마지막 페이지")
                        break
                    
                    page += 1
                    time.sleep(1)
                    
                except Exception as e:
                    print(f"      ❌ 페이지 {page + 1} 오류: {e}")
                    break
        
        print(f"📊 총 수집된 아이템: {len(all_items)}개")
        return all_items
    
    def extract_search_results(self, soup):
        """검색 결과에서 아이템 추출"""
        items = []
        
        # 다양한 결과 컨테이너 선택자 시도
        result_selectors = [
            '.view-content .views-row',
            '.search-results .search-result',
            '.node-teaser',
            '.views-row',
            'article',
            '.content-item'
        ]
        
        for selector in result_selectors:
            results = soup.select(selector)
            if results:
                print(f"      📋 {selector} 선택자로 {len(results)}개 발견")
                break
        
        for result in results:
            try:
                item = self.extract_item_from_result(result)
                if item:
                    items.append(item)
            except Exception as e:
                print(f"      ⚠️ 아이템 추출 오류: {e}")
                continue
        
        return items
    
    def extract_item_from_result(self, result_elem):
        """결과 요소에서 아이템 정보 추출"""
        try:
            # 제목과 링크 추출
            title_elem = result_elem.select_one('h2 a, h3 a, .title a, a')
            if not title_elem:
                return None
            
            title = title_elem.get_text(strip=True)
            link = title_elem.get('href')
            
            if not link:
                return None
            
            # 상대 URL을 절대 URL로 변환
            if link.startswith('/'):
                link = self.base_url + link
            
            # 날짜 추출
            date_text, date_obj = self.extract_date_from_result(result_elem)
            
            # 요약 추출
            summary = self.extract_summary_from_result(result_elem)
            
            # 카테고리 결정
            category = self.determine_category_from_link(link)
            
            item = {
                'title': title,
                'link': link,
                'published': date_text,
                'published_date': date_obj.strftime('%Y-%m-%d') if date_obj else '',
                'summary': summary,
                'category': category,
                'source': 'Enhanced_Search'
            }
            
            return item
            
        except Exception as e:
            print(f"        ❌ 아이템 추출 실패: {e}")
            return None
    
    def extract_date_from_result(self, result_elem):
        """결과 요소에서 날짜 추출"""
        date_text = ""
        date_obj = None
        
        # 날짜 선택자들
        date_selectors = [
            'time',
            '.date',
            '.published',
            '.field-name-post-date',
            '.submitted',
            '.created'
        ]
        
        for selector in date_selectors:
            date_elem = result_elem.select_one(selector)
            if date_elem:
                # datetime 속성 확인
                datetime_val = date_elem.get('datetime')
                if datetime_val:
                    try:
                        date_obj = self.parse_datetime(datetime_val)
                        date_text = date_elem.get_text(strip=True)
                        break
                    except:
                        pass
                
                # 텍스트에서 날짜 추출
                text = date_elem.get_text(strip=True)
                if text:
                    try:
                        date_obj = self.parse_date_flexible(text)
                        date_text = text
                        break
                    except:
                        continue
        
        return date_text, date_obj
    
    def extract_summary_from_result(self, result_elem):
        """결과 요소에서 요약 추출"""
        summary_selectors = [
            '.summary',
            '.teaser',
            '.excerpt',
            '.field-name-body',
            'p'
        ]
        
        for selector in summary_selectors:
            summary_elem = result_elem.select_one(selector)
            if summary_elem:
                text = summary_elem.get_text(strip=True)
                if len(text) > 20:
                    return text[:500] + "..." if len(text) > 500 else text
        
        return ""
    
    def determine_category_from_link(self, link):
        """링크에서 카테고리 결정"""
        if '/news-events/' in link:
            return 'news'
        elif '/publications-data/' in link:
            return 'publication'
        elif '/threats-and-outbreaks/' in link:
            return 'threat'
        elif '/surveillance/' in link:
            return 'surveillance'
        else:
            return 'other'
    
    def is_item_in_date_range(self, item):
        """아이템이 날짜 범위에 포함되는지 확인"""
        try:
            if not item.get('published_date'):
                return False
            
            item_date = datetime.strptime(item['published_date'], '%Y-%m-%d')
            return self.start_date <= item_date <= self.end_date
            
        except Exception as e:
            print(f"      ⚠️ 날짜 확인 오류: {e}")
            return False
    
    def has_next_page(self, soup):
        """다음 페이지 존재 여부 확인"""
        next_selectors = [
            '.pager-next a',
            '.next a',
            'a[rel="next"]',
            '.pagination .next:not(.disabled)'
        ]
        
        for selector in next_selectors:
            if soup.select_one(selector):
                return True
        
        return False
    
    def parse_datetime(self, datetime_str):
        """datetime 문자열 파싱"""
        try:
            # ISO 형식 처리
            if 'T' in datetime_str:
                datetime_str = datetime_str.replace('Z', '+00:00')
                return datetime.fromisoformat(datetime_str).replace(tzinfo=None)
            
            # 기타 형식
            return date_parser.parse(datetime_str).replace(tzinfo=None)
            
        except Exception as e:
            print(f"        ❌ DateTime 파싱 오류: {e}")
            return None
    
    def parse_date_flexible(self, date_str):
        """유연한 날짜 파싱"""
        try:
            # dateutil 파서 사용
            return date_parser.parse(date_str).replace(tzinfo=None)
            
        except Exception as e:
            # 수동 패턴 매칭
            patterns = [
                (r'(\d{1,2})\s+(\w+)\s+(\d{4})', self.parse_day_month_year),
                (r'(\d{4})-(\d{1,2})-(\d{1,2})', self.parse_year_month_day),
                (r'(\d{1,2})/(\d{1,2})/(\d{4})', self.parse_month_day_year),
            ]
            
            for pattern, parser_func in patterns:
                match = re.search(pattern, date_str)
                if match:
                    try:
                        return parser_func(match.groups())
                    except:
                        continue
            
            return None
    
    def parse_day_month_year(self, groups):
        """일 월 년 형식 파싱"""
        day, month_name, year = groups
        month_dict = {
            'jan': 1, 'january': 1, 'feb': 2, 'february': 2,
            'mar': 3, 'march': 3, 'apr': 4, 'april': 4,
            'may': 5, 'jun': 6, 'june': 6, 'jul': 7, 'july': 7,
            'aug': 8, 'august': 8, 'sep': 9, 'september': 9,
            'oct': 10, 'october': 10, 'nov': 11, 'november': 11,
            'dec': 12, 'december': 12
        }
        month = month_dict.get(month_name.lower())
        if month:
            return datetime(int(year), month, int(day))
        return None
    
    def parse_year_month_day(self, groups):
        """년-월-일 형식 파싱"""
        year, month, day = groups
        return datetime(int(year), int(month), int(day))
    
    def parse_month_day_year(self, groups):
        """월/일/년 형식 파싱"""
        month, day, year = groups
        return datetime(int(year), int(month), int(day))
    
    def collect_detailed_content(self, items):
        """개별 페이지에서 상세 내용 수집"""
        print(f"📝 {len(items)}개 아이템 상세 내용 수집 중...")
        
        for i, item in enumerate(items, 1):
            try:
                print(f"   {i:3d}/{len(items)} - {item['title'][:50]}...")
                
                response = self.session.get(item['link'], timeout=30)
                
                if response.status_code == 200:
                    soup = BeautifulSoup(response.content, 'html.parser')
                    
                    # 상세 내용 추출
                    content = self.extract_detailed_content(soup)
                    item['content'] = content
                    
                    # 더 정확한 날짜 추출 시도
                    if not item.get('published_date'):
                        date_text, date_obj = self.extract_date_from_page(soup)
                        if date_obj:
                            item['published'] = date_text
                            item['published_date'] = date_obj.strftime('%Y-%m-%d')
                    
                    print(f"       ✅ 수집 완료")
                else:
                    print(f"       ❌ HTTP {response.status_code}")
                    item['content'] = ""
                
                time.sleep(1)
                
            except Exception as e:
                print(f"       ❌ 오류: {e}")
                item['content'] = ""
                continue
        
        return items
    
    def extract_detailed_content(self, soup):
        """페이지에서 상세 내용 추출"""
        content_selectors = [
            '.field-name-body',
            '.node-content',
            '.content',
            'main',
            'article'
        ]
        
        for selector in content_selectors:
            content_elem = soup.select_one(selector)
            if content_elem:
                # 불필요한 요소 제거
                for unwanted in content_elem.select('script, style, .social-share, .breadcrumb'):
                    unwanted.decompose()
                
                text = content_elem.get_text(strip=True)
                if len(text) > 100:
                    return text
        
        return ""
    
    def extract_date_from_page(self, soup):
        """페이지에서 날짜 추출"""
        date_selectors = [
            'time[datetime]',
            '.date',
            '.published',
            '.field-name-post-date',
            '.submitted'
        ]
        
        for selector in date_selectors:
            date_elem = soup.select_one(selector)
            if date_elem:
                datetime_val = date_elem.get('datetime')
                if datetime_val:
                    try:
                        date_obj = self.parse_datetime(datetime_val)
                        if date_obj:
                            return date_elem.get_text(strip=True), date_obj
                    except:
                        pass
                
                text = date_elem.get_text(strip=True)
                if text:
                    try:
                        date_obj = self.parse_date_flexible(text)
                        if date_obj:
                            return text, date_obj
                    except:
                        continue
        
        return "", None
    
    def remove_duplicates(self, items):
        """중복 제거"""
        seen_links = set()
        unique_items = []
        
        for item in items:
            link = item.get('link', '')
            if link and link not in seen_links:
                seen_links.add(link)
                unique_items.append(item)
        
        removed = len(items) - len(unique_items)
        if removed > 0:
            print(f"🔄 중복 제거: {removed}개")
        
        return unique_items
    
    def save_results(self, items):
        """결과 저장"""
        if not items:
            print("❌ 저장할 데이터가 없습니다.")
            return
        
        # 타임스탬프 생성
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        period = f"{self.start_date.strftime('%Y%m%d')}_{self.end_date.strftime('%Y%m%d')}"
        
        # 출력 디렉토리 생성
        os.makedirs(self.output_dir, exist_ok=True)
        
        # CSV 저장
        csv_file = f"{self.output_dir}/ecdc_enhanced_{period}_{timestamp}.csv"
        df = pd.DataFrame(items)
        df.to_csv(csv_file, index=False, encoding='utf-8-sig')
        print(f"💾 CSV 저장: {csv_file}")
        
        # JSON 저장 (date 객체 제거)
        json_items = []
        for item in items:
            json_item = {k: v for k, v in item.items() if k != 'date_obj'}
            json_items.append(json_item)
        
        json_file = f"{self.output_dir}/ecdc_enhanced_{period}_{timestamp}.json"
        with open(json_file, 'w', encoding='utf-8') as f:
            json.dump(json_items, f, ensure_ascii=False, indent=2)
        print(f"💾 JSON 저장: {json_file}")
        
        return csv_file, json_file
    
    def display_results(self, items):
        """결과 표시"""
        print("\n" + "=" * 80)
        print("✅ 수집 완료!")
        print(f"📈 총 수집된 데이터: {len(items)}개")
        
        # 카테고리별 분포
        categories = {}
        for item in items:
            cat = item.get('category', 'unknown')
            categories[cat] = categories.get(cat, 0) + 1
        
        print(f"\n📊 카테고리별 분포:")
        for cat, count in sorted(categories.items()):
            print(f"   {cat}: {count}개")
        
        # 날짜별 분포
        dates = {}
        for item in items:
            date = item.get('published_date', 'unknown')
            dates[date] = dates.get(date, 0) + 1
        
        print(f"\n📅 날짜별 분포:")
        for date, count in sorted(dates.items()):
            print(f"   {date}: {count}개")
        
        # 샘플 데이터 표시
        print(f"\n📋 수집된 데이터 샘플:")
        for i, item in enumerate(items[:10], 1):
            print(f"{i:2d}. [{item.get('category', 'unknown'):12}] {item['title'][:60]}...")
            print(f"     📅 {item.get('published_date', 'N/A')} | 🔗 {item['link']}")
            print()
    
    def run(self):
        """메인 실행 함수"""
        print("🚀 Enhanced ECDC 데이터 수집기 시작")
        print(f"📅 기간: {self.start_date.strftime('%Y-%m-%d')} ~ {self.end_date.strftime('%Y-%m-%d')}")
        print("=" * 80)
        
        # 1. 검색을 통한 데이터 수집
        items = self.search_with_filters()
        
        if not items:
            print("❌ 검색 결과가 없습니다.")
            return []
        
        # 2. 중복 제거
        items = self.remove_duplicates(items)
        
        # 3. 상세 내용 수집
        items = self.collect_detailed_content(items)
        
        # 4. 날짜 기준 최종 필터링
        filtered_items = [item for item in items if self.is_item_in_date_range(item)]
        
        if filtered_items:
            # 5. 결과 저장 및 표시
            self.save_results(filtered_items)
            self.display_results(filtered_items)
        else:
            print("❌ 날짜 범위에 맞는 데이터가 없습니다.")
        
        return filtered_items

# ==============================
# 실행
# ==============================

def main():
    # 출력 디렉토리 생성
    os.makedirs(DEFAULT_OUTPUT_DIR, exist_ok=True)
    
    print("🎯 Enhanced ECDC 데이터 수집기")
    print(f"📅 설정된 기간: {DEFAULT_START_DATE.strftime('%Y-%m-%d')} ~ {DEFAULT_END_DATE.strftime('%Y-%m-%d')}")
    print()
    
    # 스크래퍼 실행
    scraper = EnhancedECDCScraper(DEFAULT_START_DATE, DEFAULT_END_DATE)
    results = scraper.run()
    
    if results:
        print(f"\n🎉 성공적으로 {len(results)}개의 데이터를 수집했습니다!")
        print("🔄 다른 날짜로 테스트하려면 main 함수의 매개변수를 변경하세요!")
    else:
        print("\n😞 해당 기간에 데이터가 없습니다.")
        print("💡 다른 날짜 범위를 시도해보세요.")

if __name__ == "__main__":
    main()
