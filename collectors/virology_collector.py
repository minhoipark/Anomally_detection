#!/usr/bin/env python3
"""
Virology.ws Blog Data Scraper
=================================

이 스크립트는 virology.ws 블로그에서 포스트 데이터를 수집하는 도구입니다.
RSS 피드와 WordPress REST API를 통해 데이터를 수집하고 CSV 및 JSON 형태로 저장합니다.

Author: Data Collection Tool
Version: 1.2 (Multi-Category Support)
"""

import requests
import feedparser
from bs4 import BeautifulSoup
import pandas as pd
from datetime import datetime, timedelta
from dateutil import parser
import json
import csv
import time
import logging
import os
from urllib.parse import urljoin

# ==============================
# 설정 섹션 - 여기서 날짜와 옵션을 설정하세요
# ==============================

# 기본 설정 (통합 시스템에서 동적으로 변경됨)
START_DATE = None   # 시작 날짜 (통합 시스템에서 설정)
END_DATE = None     # 종료 날짜 (통합 시스템에서 설정)

# 수집 설정
COLLECTION_METHOD = 'api'  # 'rss' 또는 'api'

# 카테고리 설정 - 여러 카테고리를 리스트로 설정 가능
CATEGORIES = ['gertrud_rey', 'virology_posts', 'david_tuller']  # 원하는 카테고리들을 나열
# 사용 가능한 카테고리: 'main', 'david_tuller', 'gertrud_rey', 'virology_posts'

# 또는 단일 카테고리로 설정 가능
# CATEGORIES = ['gertrud_rey']  # 단일 카테고리

AUTHOR_FILTER = None       # 특정 작성자만 수집하려면 이름 입력 (예: 'Gertrud Rey')
OUTPUT_DIR = None          # 출력 디렉토리 (통합 시스템에서 설정)
OUTPUT_FORMAT = 'both'     # 'csv', 'json', 'both'
VERBOSE = True             # 상세한 로그 출력 여부

# 다중 카테고리 출력 옵션
MERGE_CATEGORIES = True    # True: 모든 카테고리를 하나의 파일로 합침, False: 카테고리별로 별도 파일 생성
REMOVE_DUPLICATES = True   # True: 중복 포스트 제거, False: 중복 포스트 유지

# ==============================
# 메인 코드 - 수정 불필요
# ==============================

class VirologyScraper:
    def __init__(self, verbose=False):
        self.base_url = "https://virology.ws"
        self.feeds = {
            'main': 'https://virology.ws/feed/',
            'david_tuller': 'https://virology.ws/category/david-tuller/feed/',
            'gertrud_rey': 'https://virology.ws/category/gertrud-rey/feed/',
            'virology_posts': 'https://virology.ws/virology-posts/feed/'
        }
        self.rest_api_url = 'https://virology.ws/wp-json/wp/v2/posts'
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }
        self.session = requests.Session()
        self.session.headers.update(self.headers)
        
        # 로깅 설정
        log_level = logging.DEBUG if verbose else logging.INFO
        logging.basicConfig(
            level=log_level,
            format='%(asctime)s - %(levelname)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        self.logger = logging.getLogger(__name__)
        
    def parse_rss_feed(self, feed_url):
        """RSS 피드를 파싱하여 포스트 정보 추출"""
        try:
            self.logger.info(f"RSS 피드 파싱 시작: {feed_url}")
            feed = feedparser.parse(feed_url)
            
            if feed.bozo:
                self.logger.warning(f"RSS 피드 파싱 경고: {feed.bozo_exception}")
            
            posts = []
            for entry in feed.entries:
                # HTML 태그 제거
                summary = BeautifulSoup(entry.get('summary', ''), 'html.parser').get_text()
                content = ''
                if entry.get('content'):
                    content = BeautifulSoup(entry['content'][0]['value'], 'html.parser').get_text()
                
                post = {
                    'title': entry.get('title', ''),
                    'link': entry.get('link', ''),
                    'published': entry.get('published', ''),
                    'summary': summary,
                    'author': entry.get('author', ''),
                    'tags': [tag.term for tag in entry.get('tags', [])] if entry.get('tags') else [],
                    'category': entry.get('category', ''),
                    'content': content,
                    'source': 'RSS'
                }
                posts.append(post)
                
            self.logger.info(f"RSS 피드에서 {len(posts)}개 포스트 추출 완료")
            return posts
        except Exception as e:
            self.logger.error(f"RSS 피드 파싱 오류: {e}")
            return []

    def fetch_posts_from_api(self, per_page=100, max_pages=10):
        """WordPress REST API를 통해 포스트 데이터 수집"""
        all_posts = []
        page = 1
        
        while page <= max_pages:
            try:
                params = {
                    'per_page': per_page,
                    'page': page,
                    '_embed': True
                }
                
                self.logger.info(f"REST API 호출 (페이지 {page})")
                response = self.session.get(self.rest_api_url, params=params, timeout=30)
                response.raise_for_status()
                
                posts_data = response.json()
                
                if not posts_data:
                    self.logger.info("더 이상 포스트가 없습니다.")
                    break
                
                posts = []
                for post_data in posts_data:
                    # HTML 태그 제거
                    summary = BeautifulSoup(post_data.get('excerpt', {}).get('rendered', ''), 'html.parser').get_text()
                    content = BeautifulSoup(post_data.get('content', {}).get('rendered', ''), 'html.parser').get_text()
                    
                    post = {
                        'id': post_data.get('id', ''),
                        'title': post_data.get('title', {}).get('rendered', ''),
                        'link': post_data.get('link', ''),
                        'published': post_data.get('date', ''),
                        'modified': post_data.get('modified', ''),
                        'summary': summary,
                        'content': content,
                        'author': self.get_author_info(post_data),
                        'categories': self.get_categories_info(post_data),
                        'tags': self.get_tags_info(post_data),
                        'source': 'REST_API'
                    }
                    posts.append(post)
                
                all_posts.extend(posts)
                self.logger.info(f"페이지 {page}에서 {len(posts)}개 포스트 수집")
                
                # 다음 페이지 확인
                if len(posts_data) < per_page:
                    break
                    
                page += 1
                time.sleep(1)  # API 호출 간 지연
                
            except requests.exceptions.RequestException as e:
                self.logger.error(f"REST API 호출 오류 (페이지 {page}): {e}")
                break
            except Exception as e:
                self.logger.error(f"데이터 처리 오류 (페이지 {page}): {e}")
                break
                
        self.logger.info(f"REST API에서 총 {len(all_posts)}개 포스트 수집 완료")
        return all_posts

    def get_author_info(self, post_data):
        """포스트 작성자 정보 추출"""
        try:
            if '_embedded' in post_data and 'author' in post_data['_embedded']:
                author_data = post_data['_embedded']['author'][0]
                return author_data.get('name', '')
            return ''
        except:
            return ''

    def get_categories_info(self, post_data):
        """포스트 카테고리 정보 추출"""
        try:
            if '_embedded' in post_data and 'wp:term' in post_data['_embedded']:
                categories = []
                for term_group in post_data['_embedded']['wp:term']:
                    for term in term_group:
                        if term.get('taxonomy') == 'category':
                            categories.append(term.get('name', ''))
                return categories
            return []
        except:
            return []

    def get_tags_info(self, post_data):
        """포스트 태그 정보 추출"""
        try:
            if '_embedded' in post_data and 'wp:term' in post_data['_embedded']:
                tags = []
                for term_group in post_data['_embedded']['wp:term']:
                    for term in term_group:
                        if term.get('taxonomy') == 'post_tag':
                            tags.append(term.get('name', ''))
                return tags
            return []
        except:
            return []

    def filter_posts_by_date(self, posts, start_date, end_date):
        """날짜 범위로 포스트 필터링"""
        filtered_posts = []
        
        for post in posts:
            try:
                post_date = parser.parse(post['published']).replace(tzinfo=None)
                if start_date <= post_date <= end_date:
                    filtered_posts.append(post)
            except:
                continue
                
        self.logger.info(f"날짜 필터링 완료: {len(filtered_posts)}개 포스트")
        return filtered_posts

    def filter_posts_by_author(self, posts, author_name):
        """작성자로 포스트 필터링"""
        filtered_posts = []
        
        for post in posts:
            if author_name.lower() in post.get('author', '').lower():
                filtered_posts.append(post)
                
        self.logger.info(f"작성자 필터링 완료: {len(filtered_posts)}개 포스트")
        return filtered_posts

    def remove_duplicate_posts(self, posts):
        """중복 포스트 제거 (링크 기준)"""
        seen_links = set()
        unique_posts = []
        
        for post in posts:
            link = post.get('link', '')
            if link and link not in seen_links:
                seen_links.add(link)
                unique_posts.append(post)
        
        removed_count = len(posts) - len(unique_posts)
        if removed_count > 0:
            self.logger.info(f"중복 포스트 {removed_count}개 제거됨")
        
        return unique_posts

    def save_to_csv(self, posts, filename):
        """CSV 파일로 저장"""
        try:
            if not posts:
                self.logger.warning("저장할 포스트가 없습니다.")
                return
                
            df = pd.DataFrame(posts)
            df.to_csv(filename, index=False, encoding='utf-8-sig')
            self.logger.info(f"CSV 파일 저장 완료: {filename}")
            return True
        except Exception as e:
            self.logger.error(f"CSV 저장 오류: {e}")
            return False

    def save_to_json(self, posts, filename):
        """JSON 파일로 저장"""
        try:
            if not posts:
                self.logger.warning("저장할 포스트가 없습니다.")
                return
                
            with open(filename, 'w', encoding='utf-8') as f:
                json.dump(posts, f, ensure_ascii=False, indent=2)
            self.logger.info(f"JSON 파일 저장 완료: {filename}")
            return True
        except Exception as e:
            self.logger.error(f"JSON 저장 오류: {e}")
            return False

    def collect_data(self, method='rss', category='main', start_date=None, end_date=None, author=None):
        """데이터 수집 메인 함수"""
        posts = []
        
        if method == 'rss':
            feed_url = self.feeds.get(category, self.feeds['main'])
            posts = self.parse_rss_feed(feed_url)
        elif method == 'api':
            posts = self.fetch_posts_from_api()
        
        # 날짜 필터링
        if start_date and end_date:
            posts = self.filter_posts_by_date(posts, start_date, end_date)
        
        # 작성자 필터링
        if author:
            posts = self.filter_posts_by_author(posts, author)
        
        # 카테고리 정보 추가 (RSS의 경우)
        if method == 'rss':
            for post in posts:
                post['feed_category'] = category
        
        return posts

    def collect_multiple_categories(self, categories, method='rss', start_date=None, end_date=None, author=None):
        """여러 카테고리에서 데이터 수집"""
        all_posts = []
        category_results = {}
        
        for category in categories:
            self.logger.info(f"카테고리 '{category}' 수집 시작")
            posts = self.collect_data(method, category, start_date, end_date, author)
            
            category_results[category] = posts
            all_posts.extend(posts)
            
            self.logger.info(f"카테고리 '{category}': {len(posts)}개 포스트 수집")
            
            # API 호출 간 지연
            if method == 'api':
                time.sleep(2)
        
        return all_posts, category_results

def main(start_date=None, end_date=None, output_dir=None, categories=None, collection_method=None, verbose=None):
    """메인 실행 함수 - 매개변수로 설정을 받음"""
    # 매개변수가 제공되지 않은 경우 기본값 사용
    start_date = start_date or START_DATE
    end_date = end_date or END_DATE
    output_dir = output_dir or OUTPUT_DIR
    categories = categories or CATEGORIES
    collection_method = collection_method or COLLECTION_METHOD
    verbose = verbose if verbose is not None else VERBOSE
    
    # 필수 매개변수 검증
    if not start_date or not end_date:
        raise ValueError("start_date와 end_date는 필수입니다.")
    if not output_dir:
        raise ValueError("output_dir는 필수입니다.")
    
    print("=" * 60)
    print("🦠 Virology.ws Blog Data Scraper v1.2 (Multi-Category)")
    print("=" * 60)
    
    # 설정 정보 출력
    print(f"📅 수집 기간: {start_date.strftime('%Y-%m-%d')} ~ {end_date.strftime('%Y-%m-%d')}")
    print(f"📊 수집 방법: {collection_method}")
    print(f"📂 카테고리: {', '.join(categories)}")
    print(f"👤 작성자 필터: {AUTHOR_FILTER if AUTHOR_FILTER else '전체'}")
    print(f"📁 출력 디렉토리: {output_dir}")
    print(f"💾 출력 형식: {OUTPUT_FORMAT}")
    print(f"🔀 카테고리 병합: {'예' if MERGE_CATEGORIES else '아니오'}")
    print(f"🔍 중복 제거: {'예' if REMOVE_DUPLICATES else '아니오'}")
    print("-" * 60)
    
    # 출력 디렉토리 생성
    os.makedirs(output_dir, exist_ok=True)
    
    # 데이터 수집
    scraper = VirologyScraper(verbose=verbose)
    
    if len(categories) == 1:
        # 단일 카테고리 처리
        posts = scraper.collect_data(
            method=collection_method,
            category=categories[0],
            start_date=start_date,
            end_date=end_date,
            author=AUTHOR_FILTER
        )
        category_results = {categories[0]: posts}
        all_posts = posts
    else:
        # 다중 카테고리 처리
        all_posts, category_results = scraper.collect_multiple_categories(
            categories=categories,
            method=collection_method,
            start_date=start_date,
            end_date=end_date,
            author=AUTHOR_FILTER
        )
    
    # 중복 제거
    if REMOVE_DUPLICATES and len(all_posts) > 0:
        all_posts = scraper.remove_duplicate_posts(all_posts)
    
    # 결과 출력
    print("\n" + "=" * 60)
    print("📊 수집 결과:")
    print("-" * 60)
    total_posts = 0
    for category, posts in category_results.items():
        count = len(posts)
        total_posts += count
        print(f"📂 {category}: {count}개 포스트")
    
    if REMOVE_DUPLICATES:
        print(f"🔍 중복 제거 후: {len(all_posts)}개 포스트")
    
    if not all_posts:
        print("❌ 수집된 포스트가 없습니다.")
        return all_posts, category_results
    
    # 파일명 생성
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    date_str = f"{start_date.strftime('%Y%m%d')}_to_{end_date.strftime('%Y%m%d')}"
    
    saved_files = []
    
    if MERGE_CATEGORIES:
        # 모든 카테고리를 하나의 파일로 저장
        if AUTHOR_FILTER:
            base_filename = f"virology_{AUTHOR_FILTER.replace(' ', '_')}_multi_{date_str}_{timestamp}"
        else:
            categories_str = "_".join(categories)
            base_filename = f"virology_{categories_str}_{date_str}_{timestamp}"
        
        # 파일 저장
        if OUTPUT_FORMAT in ['csv', 'both']:
            csv_filename = os.path.join(output_dir, f"{base_filename}.csv")
            if scraper.save_to_csv(all_posts, csv_filename):
                saved_files.append(csv_filename)
        
        if OUTPUT_FORMAT in ['json', 'both']:
            json_filename = os.path.join(output_dir, f"{base_filename}.json")
            if scraper.save_to_json(all_posts, json_filename):
                saved_files.append(json_filename)
    else:
        # 카테고리별로 별도 파일 저장
        for category, posts in category_results.items():
            if not posts:
                continue
                
            if AUTHOR_FILTER:
                base_filename = f"virology_{AUTHOR_FILTER.replace(' ', '_')}_{category}_{date_str}_{timestamp}"
            else:
                base_filename = f"virology_{category}_{date_str}_{timestamp}"
            
            # 파일 저장
            if OUTPUT_FORMAT in ['csv', 'both']:
                csv_filename = os.path.join(output_dir, f"{base_filename}.csv")
                if scraper.save_to_csv(posts, csv_filename):
                    saved_files.append(csv_filename)
            
            if OUTPUT_FORMAT in ['json', 'both']:
                json_filename = os.path.join(output_dir, f"{base_filename}.json")
                if scraper.save_to_json(posts, json_filename):
                    saved_files.append(json_filename)
    
    # 최종 결과 출력
    print("\n" + "=" * 60)
    print("✅ 수집 완료!")
    print(f"📈 총 수집된 포스트: {len(all_posts)}개")
    print(f"📁 출력 디렉토리: {output_dir}")
    print(f"💾 저장된 파일 ({len(saved_files)}개):")
    for file in saved_files:
        print(f"   - {os.path.basename(file)}")
    
    return all_posts, category_results
    
    # 샘플 포스트 정보 출력
    if all_posts:
        print("\n" + "=" * 60)
        print("📋 첫 번째 포스트 정보:")
        print("-" * 60)
        sample = all_posts[0]
        print(f"📝 제목: {sample.get('title', 'N/A')}")
        print(f"👤 작성자: {sample.get('author', 'N/A')}")
        print(f"📅 날짜: {sample.get('published', 'N/A')}")
        print(f"🔗 링크: {sample.get('link', 'N/A')}")
        print(f"📄 요약: {sample.get('summary', 'N/A')[:100]}...")
        print(f"🏷️ 태그: {', '.join(sample.get('tags', []))}")
        print(f"📂 카테고리: {sample.get('category', 'N/A')}")
        print(f"📂 피드 카테고리: {sample.get('feed_category', 'N/A')}")
        print(f"🔍 소스: {sample.get('source', 'N/A')}")
    
    print("\n" + "=" * 60)
    print("🎉 모든 작업이 완료되었습니다!")
    print("=" * 60)

if __name__ == "__main__":
    main()
