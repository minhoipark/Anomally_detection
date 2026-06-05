import os
import time
import requests
import pandas as pd
from bs4 import BeautifulSoup
import logging
from tqdm import tqdm
from datetime import datetime, timedelta

# ——————————————————————————
# 설정
# ——————————————————————————

# --- 로깅 및 디렉토리 설정 ---
def setup_logging_and_dirs(start_date, end_date, output_dir):
    """로깅 및 디렉토리 설정"""
    raw_data_dir = os.path.join(output_dir, f'raw_{start_date}_to_{end_date}')
    filtered_dir = os.path.join(output_dir, f'filtered_{start_date}_to_{end_date}')
    log_file = os.path.join(output_dir, f'who_crawl_{start_date}_to_{end_date}.log')
    # 디렉토리 생성 순서 보장
    os.makedirs(output_dir, exist_ok=True)
    os.makedirs(os.path.dirname(log_file), exist_ok=True)
    os.makedirs(raw_data_dir, exist_ok=True)
    os.makedirs(filtered_dir, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format='[%(asctime)s] %(levelname)s: %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S',
        handlers=[logging.FileHandler(log_file, encoding='utf-8'), logging.StreamHandler()]
    )
    return raw_data_dir, filtered_dir, log_file


# --- 1단계: 원본 데이터 수집 함수 ---
def collect_who_news(start_date, end_date, output_dir="collected_data/WHO"):
    """WHO 뉴스 API와 스크래핑을 통해 특정 기간의 모든 기사를 수집합니다."""
    raw_data_dir, filtered_dir, log_file = setup_logging_and_dirs(start_date, end_date, output_dir)
    
    logging.info(f"========= 1단계: {start_date} ~ {end_date} WHO 원본 뉴스 데이터 수집 시작 =========")
    
    # 날짜 파싱
    start_dt = datetime.strptime(start_date, "%Y-%m-%d")
    end_dt = datetime.strptime(end_date, "%Y-%m-%d")
    
    # 1. API로 모든 메타데이터 수집
    api_url = "https://www.who.int/api/news/newsitems"
    all_items = []
    while api_url:
        try:
            logging.info(f"▶ API 호출: {api_url}")
            resp = requests.get(api_url, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            items = data.get("value", [])
            if not items: break
            all_items.extend(items)
            api_url = data.get("@odata.nextLink")
        except requests.exceptions.RequestException as e:
            logging.error(f"API 호출 실패: {e}")
            break
            
    logging.info(f"✅ 전체 메타데이터 수집 완료: {len(all_items)}건")

    # 2. 특정 기간 메타데이터 필터링
    period_metadata = []
    for item in all_items:
        pub_date_str = item.get("PublicationDateAndTime", "")
        if pub_date_str:
            try:
                # ISO 날짜 형식 파싱 (예: 2023-03-15T10:30:00Z)
                pub_date = datetime.fromisoformat(pub_date_str.replace('Z', '+00:00')).replace(tzinfo=None)
                if start_dt <= pub_date <= end_dt:
                    period_metadata.append(item)
            except ValueError:
                # 날짜 파싱 실패 시 문자열 비교로 대체
                if start_date <= pub_date_str[:10] <= end_date:
                    period_metadata.append(item)
    
    logging.info(f"✅ {start_date} ~ {end_date} 기간 메타데이터 수: {len(period_metadata)}건")

    if not period_metadata:
        return pd.DataFrame() # 데이터 없으면 빈 DataFrame 반환

    # 3. 각 기사 본문 스크래핑
    results = []
    for meta in tqdm(period_metadata, desc=f"[1단계: {start_date}~{end_date} 기사 수집]"):
        path = meta.get("ItemDefaultUrl", "")
        if not path: continue
        
        # URL 경로 보정
        if not path.startswith("/news/item"):
            path = "/news/item" + path
        url = "https://www.who.int" + path

        try:
            r = requests.get(url, timeout=15)
            r.raise_for_status()
            r.encoding = r.apparent_encoding
            soup = BeautifulSoup(r.text, "html.parser")

            title_tag = soup.find("h1")
            title = title_tag.get_text(strip=True) if title_tag else meta.get("Title", "")
            date = meta.get("PublicationDateAndTime", "")

            # 본문 컨테이너 탐색
            body_container = (
                soup.find("article", class_="sf-detail-body-wrapper") or
                soup.find("div", class_="sf-detail-body-wrapper") or
                soup.find("div", class_="article-body")
            )
            content = "\n".join(p.get_text(strip=True) for p in body_container.find_all("p")) if body_container else ""

            results.append({"title": title, "date": date, "url": url, "content": content})
        except requests.exceptions.RequestException as e:
            logging.warning(f"스크래핑 실패: {url} - {e}")
        
        time.sleep(0.1)

    logging.info(f"✅ 본문 스크래핑 완료: {len(results)}건")
    raw_df = pd.DataFrame(results)
    # 1. 원본 데이터 저장
    if not raw_df.empty:
        raw_file_path = os.path.join(raw_data_dir, f"who_news_{start_date}_to_{end_date}_full.xlsx")
        raw_df.to_excel(raw_file_path, index=False)
        logging.info(f"📁 모든 원본 데이터가 '{raw_file_path}'에 저장되었습니다.")
        # 2. 날짜별 필터링 및 저장
        filter_and_save_by_date(raw_df, start_date, end_date, filtered_dir)
    return raw_df


# --- 2단계: 날짜별 필터링 및 저장 함수 ---
def filter_and_save_by_date(all_posts_df, start_date, end_date, filtered_dir):
    """DataFrame에서 날짜별로 데이터를 필터링하고 파일로 저장합니다."""
    logging.info("========= 2단계: 날짜별 필터링 및 저장 시작 =========")
    if all_posts_df.empty:
        logging.warning("필터링할 원본 데이터가 없습니다. 2단계를 건너뜁니다.")
        return

    # 날짜 컬럼을 datetime으로 변환 (timezone 정보 제거)
    all_posts_df['date_parsed'] = pd.to_datetime(all_posts_df['date']).dt.tz_localize(None)
    start_dt = datetime.strptime(start_date, "%Y-%m-%d")
    end_dt = datetime.strptime(end_date, "%Y-%m-%d")

    # 전체 기간 데이터 저장
    period_mask = (all_posts_df['date_parsed'] >= start_dt) & (all_posts_df['date_parsed'] <= end_dt)
    period_df = all_posts_df[period_mask].copy()
    
    if not period_df.empty:
        # 전체 기간 데이터 저장 (통합 파일만)
        period_file_prefix = os.path.join(filtered_dir, f"period_{start_date}_to_{end_date}")
        period_df.to_excel(f"{period_file_prefix}.xlsx", index=False)
        period_df.to_csv(f"{period_file_prefix}.csv", index=False, encoding='utf-8-sig')
        period_df.to_json(f"{period_file_prefix}.json", orient='records', force_ascii=False, indent=2)
        logging.info(f"✅ 전체 기간 데이터 저장 완료: {len(period_df)}건")
    else:
        logging.warning(f"지정된 기간 {start_date} ~ {end_date}에 해당하는 데이터가 없습니다.")
    
    logging.info(f"✅ 2단계 필터링 완료. '{filtered_dir}' 폴더를 확인하세요.")


# --- 메인 실행 ---
if __name__ == '__main__':
    # 하드코딩된 날짜 (독립 실행용)
    START_DATE = "2023-09-01"
    END_DATE = "2023-09-30"
    OUTPUT_DIR = "collected_data/WHO"
    
    # --- 1단계 실행: 원본 데이터 수집 ---
    raw_df = collect_who_news(START_DATE, END_DATE, OUTPUT_DIR)

    # 원본 데이터가 있을 경우, 날짜 형식 정리
    if not raw_df.empty:
        raw_df['date'] = pd.to_datetime(raw_df['date']).dt.strftime('%Y-%m-%d %H:%M:%S')
        logging.info("✨ 모든 작업이 완료되었습니다. ✨")
    else:
        logging.warning(f"{START_DATE} ~ {END_DATE} 기간에 수집된 원본 데이터가 없습니다.")
