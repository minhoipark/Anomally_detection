#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
IDSA Science Speaks 블로그 완전 자동화 크롤링 시스템 (연도 무관 버전)
어떤 연도든 자동으로 해당 기간의 모든 블로그 포스트를 수집

사용법:
    posts = crawl_idsa_blog_by_date_range("2024-01-01", "2024-12-31")
"""

import requests
from bs4 import BeautifulSoup
import pandas as pd
import time
from datetime import datetime, timedelta
import re
import json
import os
import logging
import random
from urllib.parse import urljoin, quote_plus

# 로깅 설정
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class UniversalIDSABlogCrawler:
    def __init__(self):
        self.base_url = "https://www.idsociety.org"
        self.blog_base = "https://www.idsociety.org/science-speaks-blog"
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1',
        })
    
    def search_blog_urls_by_year(self, year):
        """
        구글 검색을 시뮬레이션하여 특정 연도의 블로그 URL 발견
        """
        logger.info(f"{year}년 블로그 URL 검색 중...")
        
        # 다양한 검색 패턴으로 URL 발견
        search_patterns = [
            f"site:idsociety.org/science-speaks-blog/{year}/",
            f"site:idsociety.org/science-speaks-blog {year}",
            f"site:idsociety.org science-speaks-blog {year}",
        ]
        
        # 월별 검색도 추가
        months = ['january', 'february', 'march', 'april', 'may', 'june',
                 'july', 'august', 'september', 'october', 'november', 'december']
        
        for month in months:
            search_patterns.extend([
                f"site:idsociety.org/science-speaks-blog/{year} {month}",
                f"site:idsociety.org/science-speaks-blog {month} {year}",
            ])
        
        # 실제 구현에서는 여기서 웹 검색 API를 사용하거나
        # 사이트맵을 파싱하거나 사이트 내 검색을 사용해야 함
        
        # 임시로 알려진 패턴 기반 URL 생성
        candidate_urls = set()
        
        # 기본 패턴으로 URL 생성 시도
        base_patterns = [
            f"https://www.idsociety.org/science-speaks-blog/{year}/",
        ]
        
        # 실제로는 사이트맵이나 RSS 피드를 확인해야 함
        sitemap_url = "https://www.idsociety.org/sitemap.xml"
        try:
            response = self.session.get(sitemap_url, timeout=10)
            if response.status_code == 200:
                # 사이트맵에서 블로그 URL 추출
                soup = BeautifulSoup(response.content, 'xml')
                for loc in soup.find_all('loc'):
                    url = loc.get_text()
                    if '/science-speaks-blog/' in url and f'/{year}/' in url:
                        candidate_urls.add(url)
        except:
            pass
        
        # RSS 피드 확인
        rss_urls = [
            "https://www.idsociety.org/science-speaks-blog/rss/",
            "https://www.idsociety.org/rss/",
        ]
        
        for rss_url in rss_urls:
            try:
                response = self.session.get(rss_url, timeout=10)
                if response.status_code == 200:
                    soup = BeautifulSoup(response.content, 'xml')
                    for link in soup.find_all('link'):
                        url = link.get_text()
                        if '/science-speaks-blog/' in url and f'/{year}/' in url:
                            candidate_urls.add(url)
            except:
                continue
        
        # 블로그 메인 페이지에서 링크 추출
        try:
            response = self.session.get(self.blog_base, timeout=30)
            if response.status_code == 200:
                soup = BeautifulSoup(response.content, 'html.parser')
                
                # 블로그 포스트 링크 찾기
                for link in soup.find_all('a', href=True):
                    href = link['href']
                    if '/science-speaks-blog/' in href and f'/{year}/' in href:
                        if not href.startswith('http'):
                            href = urljoin(self.base_url, href)
                        candidate_urls.add(href)
        except:
            pass
        
        logger.info(f"{year}년 발견된 URL 수: {len(candidate_urls)}")
        return list(candidate_urls)
    
    def discover_blog_urls_dynamic(self, start_date, end_date):
        """
        동적으로 블로그 URL을 발견하는 개선된 메서드
        """
        logger.info(f"동적 URL 발견 시작: {start_date.year}-{end_date.year}")
        
        all_urls = set()
        
        # 연도별로 URL 검색
        for year in range(start_date.year, end_date.year + 1):
            year_urls = self.search_blog_urls_by_year(year)
            all_urls.update(year_urls)
        
        # 추가 발견 방법들
        additional_urls = self.discover_additional_urls(start_date, end_date)
        all_urls.update(additional_urls)
        
        logger.info(f"총 발견된 URL 수: {len(all_urls)}")
        return list(all_urls)
    
    def discover_additional_urls(self, start_date, end_date):
        """
        추가 URL 발견 방법들
        """
        additional_urls = set()
        
        # 방법 1: 아카이브 페이지 확인
        archive_patterns = [
            f"{self.blog_base}/archive/",
            f"{self.blog_base}/posts/",
            f"{self.blog_base}/articles/",
        ]
        
        for archive_url in archive_patterns:
            try:
                response = self.session.get(archive_url, timeout=10)
                if response.status_code == 200:
                    soup = BeautifulSoup(response.content, 'html.parser')
                    for link in soup.find_all('a', href=True):
                        href = link['href']
                        if '/science-speaks-blog/' in href:
                            # 연도 확인
                            year_match = re.search(r'/(\d{4})/', href)
                            if year_match:
                                year = int(year_match.group(1))
                                if start_date.year <= year <= end_date.year:
                                    if not href.startswith('http'):
                                        href = urljoin(self.base_url, href)
                                    additional_urls.add(href)
            except:
                continue
        
        # 방법 2: 검색 페이지 활용
        search_patterns = []
        for year in range(start_date.year, end_date.year + 1):
            search_patterns.append(f"{self.blog_base}/?search={year}")
        
        return list(additional_urls)
    
    def parse_date_flexible(self, date_str):
        """기존과 동일한 날짜 파싱 메서드"""
        if not date_str:
            return None
        
        date_patterns = [
            '%B %d, %Y',      # September 22, 2023
            '%b %d, %Y',      # Sep 22, 2023
            '%Y-%m-%d',       # 2023-09-22
            '%m/%d/%Y',       # 09/22/2023
            '%d/%m/%Y',       # 22/09/2023
            '%Y.%m.%d',       # 2023.09.22
            '%m.%d.%Y',       # 09.22.2023
        ]
        
        clean_date = re.sub(r'Last Updated\s*\.?\s*', '', date_str).strip()
        clean_date = re.sub(r'Published\s*\.?\s*', '', clean_date).strip()
        
        for pattern in date_patterns:
            try:
                return datetime.strptime(clean_date, pattern)
            except ValueError:
                continue
        
        return None
    
    def is_date_in_range(self, date_str, start_date, end_date):
        """기존과 동일한 날짜 범위 확인 메서드"""
        if not date_str:
            return False
        
        post_date = self.parse_date_flexible(date_str)
        if not post_date:
            return False
        
        return start_date <= post_date <= end_date
    
    def extract_blog_metadata(self, url):
        """기존과 동일한 메타데이터 추출 메서드 (연도 무관)"""
        try:
            response = self.session.get(url, timeout=30)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.content, 'html.parser')
            
            metadata = {
                'url': url,
                'title': '',
                'date': '',
                'author': '',
                'content': '',
                'excerpt': '',
                'word_count': 0,
                'status': 'success'
            }
            
            # 제목 추출
            title_selectors = [
                'h1.blog-post-title',
                'h1[class*="title"]',
                '.blog-header h1',
                '.post-title',
                'h1',
                'title'
            ]
            
            for selector in title_selectors:
                title_elem = soup.select_one(selector)
                if title_elem and title_elem.get_text(strip=True):
                    metadata['title'] = title_elem.get_text(strip=True)
                    break
            
            # 날짜 추출 (연도 무관)
            page_text = soup.get_text()
            date_patterns = [
                r'Last Updated\s*\.?\s*([A-Za-z]+ \d{1,2}, \d{4})',
                r'Published\s*\.?\s*([A-Za-z]+ \d{1,2}, \d{4})',
                r'([A-Za-z]+ \d{1,2}, \d{4})'
            ]
            
            for pattern in date_patterns:
                date_match = re.search(pattern, page_text)
                if date_match:
                    metadata['date'] = date_match.group(1)
                    break
            
            # 저자 추출
            author_patterns = [
                r'Authored By\s*\.?\s*([^.\n]+)',
                r'By\s+([^.\n]+)',
                r'Author[s]?\s*:?\s*([^.\n]+)'
            ]
            
            for pattern in author_patterns:
                author_match = re.search(pattern, page_text)
                if author_match:
                    author_text = author_match.group(1).strip()
                    author_text = re.sub(r'\s*(Copy Link|Phone:).*', '', author_text)
                    if 0 < len(author_text) < 100:
                        metadata['author'] = author_text
                        break
            
            # 본문 내용 추출
            content_selectors = [
                '.blog-post-content',
                '.post-content',
                '.entry-content',
                '.content',
                'main',
                'article'
            ]
            
            for selector in content_selectors:
                content_elem = soup.select_one(selector)
                if content_elem:
                    for unwanted in content_elem.select('script, style, nav, header, footer, .sidebar, .menu'):
                        unwanted.decompose()
                    
                    content_text = content_elem.get_text(separator=' ', strip=True)
                    if len(content_text) > 200:
                        metadata['content'] = content_text
                        metadata['excerpt'] = content_text[:500] + "..." if len(content_text) > 500 else content_text
                        metadata['word_count'] = len(content_text.split())
                        break
            
            if not metadata['content']:
                for unwanted in soup.select('script, style, nav, header, footer, .sidebar, .menu, .navigation'):
                    unwanted.decompose()
                
                full_text = soup.get_text(separator=' ', strip=True)
                if len(full_text) > 300:
                    metadata['content'] = full_text
                    metadata['excerpt'] = full_text[:500] + "..." if len(full_text) > 500 else full_text
                    metadata['word_count'] = len(full_text.split())
            
            return metadata
            
        except Exception as e:
            logger.error(f"메타데이터 추출 실패 ({url}): {e}")
            return {
                'url': url,
                'title': f'Error: {str(e)}',
                'date': '',
                'author': '',
                'content': '',
                'excerpt': '',
                'word_count': 0,
                'status': f'error: {str(e)}'
            }
    
    def crawl_by_date_range(self, start_date_str, end_date_str, output_dir='./output/ids_update'):
        """
        연도 무관 크롤링 메서드
        """
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d')
        end_date = datetime.strptime(end_date_str, '%Y-%m-%d')
        
        print(f"🎯 IDSA Science Speaks 블로그 크롤링 (연도 무관 버전)")
        print(f"📅 기간: {start_date_str} ~ {end_date_str}")
        print("=" * 70)
        
        os.makedirs(output_dir, exist_ok=True)
        
        # 1단계: 동적 URL 발견
        print("📡 1단계: 동적 URL 발견 중...")
        all_urls = self.discover_blog_urls_dynamic(start_date, end_date)
        print(f"   발견된 URL 수: {len(all_urls)}")
        
        # 2단계: 메타데이터 추출
        print("\n🔍 2단계: 메타데이터 추출 중...")
        all_posts = []
        failed_urls = []
        
        for i, url in enumerate(all_urls, 1):
            if i % 5 == 0:
                print(f"   진행률: {i}/{len(all_urls)}")
            
            if i > 1:
                time.sleep(random.uniform(1, 3))
            
            metadata = self.extract_blog_metadata(url)
            
            if metadata['status'] == 'success':
                all_posts.append(metadata)
            else:
                failed_urls.append(url)
        
        print(f"   성공: {len(all_posts)}개, 실패: {len(failed_urls)}개")
        
        # 3단계: 날짜 필터링
        print(f"\n📅 3단계: 날짜 필터링 ({start_date_str} ~ {end_date_str})...")
        filtered_posts = []
        
        for post in all_posts:
            if self.is_date_in_range(post['date'], start_date, end_date):
                filtered_posts.append(post)
                print(f"   ✅ 포함: {post['date']} - {post['title'][:50]}...")
        
        print(f"   필터링된 게시글: {len(filtered_posts)}개")
        
        # 4단계: 정렬 및 저장
        print("\n📊 4단계: 정렬 및 저장 중...")
        filtered_posts.sort(key=lambda x: self.parse_date_flexible(x['date']) or datetime.min, reverse=True)
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        
        if filtered_posts:
            # CSV 저장
            df = pd.DataFrame(filtered_posts)
            csv_filename = f'idsa_blog_posts_{start_date_str}_to_{end_date_str}_{timestamp}.csv'
            csv_path = os.path.join(output_dir, csv_filename)
            
            csv_columns = ['title', 'date', 'url', 'author', 'excerpt', 'word_count', 'status']
            df[csv_columns].to_csv(csv_path, index=False, encoding='utf-8')
            
            # JSON 저장
            json_filename = f'idsa_blog_posts_{start_date_str}_to_{end_date_str}_{timestamp}.json'
            json_path = os.path.join(output_dir, json_filename)
            
            with open(json_path, 'w', encoding='utf-8') as f:
                json.dump(filtered_posts, f, ensure_ascii=False, indent=2)
            
            print(f"   📄 CSV 파일: {csv_path}")
            print(f"   📄 JSON 파일: {json_path}")
        
        # 결과 요약
        print("\n" + "=" * 70)
        print("🎉 크롤링 완료!")
        print(f"📊 최종 결과:")
        print(f"   • 전체 URL 수: {len(all_urls)}")
        print(f"   • 성공적으로 크롤링: {len(all_posts)}")
        print(f"   • 날짜 범위 내 게시글: {len(filtered_posts)}")
        print(f"   • 실패한 URL: {len(failed_urls)}")
        
        if filtered_posts:
            print(f"\n📝 수집된 게시글:")
            total_words = sum(post['word_count'] for post in filtered_posts)
            
            for i, post in enumerate(filtered_posts, 1):
                print(f"   {i}. [{post['date']}] {post['title']}")
                print(f"      저자: {post['author']}")
                print(f"      단어 수: {post['word_count']:,}개")
                print(f"      URL: {post['url']}")
                print()
            
            print(f"📈 통계:")
            print(f"   • 총 단어 수: {total_words:,}개")
            if len(filtered_posts) > 0:
                print(f"   • 평균 단어 수: {total_words//len(filtered_posts):,}개")
        
        return filtered_posts

# 편의 함수 (연도 무관 버전)
def crawl_idsa_blog_by_date_range(start_date, end_date, output_dir='./output'):
    """
    연도 무관 편의 함수
    
    사용 예시:
        posts = crawl_idsa_blog_by_date_range("2024-01-01", "2024-12-31")
        posts = crawl_idsa_blog_by_date_range("2023-09-01", "2023-09-30")
    """
    crawler = UniversalIDSABlogCrawler()
    return crawler.crawl_by_date_range(start_date, end_date, output_dir)

def main(start_date=None, end_date=None, output_dir=None):
    """
    메인 실행 함수 - 매개변수로 설정을 받음
    """
    # 매개변수가 제공되지 않은 경우 기본값 사용
    start_date = start_date or "2023-09-01"
    end_date = end_date or "2023-09-30"
    output_dir = output_dir or "./output/ids_update"
    
    print("🚀 IDSA Science Speaks 블로그 자동 크롤링 시스템 (연도 무관)")
    print("=" * 70)
    
    posts = crawl_idsa_blog_by_date_range(start_date, end_date, output_dir)
    print(f"수집된 게시글: {len(posts)}개")
    
    return posts

if __name__ == "__main__":
    main()