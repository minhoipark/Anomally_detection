# -*- coding: utf-8 -*-
# 필요한 라이브러리를 임포트합니다.
import json
import os
import glob
import re
from pathlib import Path

def clean_html(raw_html):
    """
    문자열에서 HTML 태그를 제거하고 앞뒤 공백을 정리합니다.
    """
    if not isinstance(raw_html, str) or not raw_html:
        return ""
    clean_text = re.sub('<[^<]+?>', '', raw_html)
    return clean_text.strip()

def process_authors(author_data, source, full_text_content):
    """
    다양한 형태의 저자 데이터를 [저자명 리스트]와 [소속 리스트] 두 개로 분리하여 반환합니다.
    """
    author_names = []
    author_affiliations = []

    # 1. 먼저 author_data가 있으면 일반 처리 로직을 시도
    if author_data:
        if isinstance(author_data, list) and author_data:
            if all(isinstance(i, dict) for i in author_data):
                for author in author_data:
                    name = f"{author.get('first_name', '')} {author.get('last_name', '')}".strip() or author.get('name', 'N/A')
                    affs = author.get('affiliations', author.get('affiliation', author.get('institution')))
                    aff_str = '; '.join(map(str, affs)) if isinstance(affs, list) else str(affs or author.get('country', ''))
                    author_names.append(name)
                    author_affiliations.append(aff_str)
            else: # 문자열 리스트인 경우
                author_names.extend(str(name) for name in author_data)
                author_affiliations.extend("" for _ in author_data)
        elif isinstance(author_data, str): # 단일 문자열인 경우
            names = [name.strip() for name in author_data.replace(';', ',').split(',') if name.strip()]
            author_names.extend(names)
            author_affiliations.extend("" for _ in names)
        
        # author_data에서 저자 정보를 성공적으로 추출했다면 반환
        if author_names:
            return author_names, author_affiliations

    # 2. author_data가 없거나 추출에 실패한 경우, MEDRXIV, JMCR, JMC의 경우 full_text에서 직접 파싱 시도
    if source in ['MEDRXIV', 'JMCR', 'JMC']:
        # MEDRXIV의 "1. 저자명; 소속." 패턴
        if source == 'MEDRXIV':
            # full_text에서 "Authors:" 섹션을 찾아 더 정확하게 파싱
            author_section_match = re.search(r'Authors?:\s*\n(.*?)(?:Corresponding author:|\n\s*\n)', full_text_content, re.DOTALL | re.IGNORECASE)
            if author_section_match:
                author_section = author_section_match.group(1)
                # "숫자. 이름; 소속. Email:" 패턴으로 저자와 소속 추출
                matches = re.findall(r'^\s*\d+\.\s*(.*?);(.*?)(?:Email:|$)', author_section, re.MULTILINE)
                if matches:
                    for match in matches:
                        name = re.sub(r',\s*(Ph\.D\.|MD|MSc)', '', match[0].strip()).strip()
                        affiliation = match[1].replace('\n', ' ').strip()
                        author_names.append(name)
                        author_affiliations.append(affiliation)
                    return author_names, author_affiliations

        # JMCR의 "Authors and Affiliations" 섹션 파싱
        if source == 'JMCR':
            # full_text에서 저자 목록과 소속 정보 섹션을 각각 찾습니다.
            author_line_match = re.search(r'Show authors\n(.*?)\nJournal of Medical Case Reports', full_text_content, re.DOTALL)
            aff_section_match = re.search(r'Authors and Affiliations(.*?)(?:Contributions|Corresponding author)', full_text_content, re.DOTALL)
            
            if author_line_match and aff_section_match:
                # 저자 이름들을 순서대로 추출
                author_line = author_line_match.group(1).replace('&', ',').replace('…', '').replace('\n', '')
                all_authors = [name.strip() for name in author_line.split(',') if name.strip()]
                
                # 소속 정보를 딕셔너리에 매핑
                aff_section = aff_section_match.group(1)
                aff_map = {}
                # 각 소속별로 저자를 매칭하는 로직 개선
                affiliations_text = re.findall(r'((?:Department|Division) of .*?)\n(.*?)(?=\n(?:Department|Division) of|\Z)', aff_section, re.DOTALL)
                for aff, authors_str, _ in affiliations_text:
                    authors_in_aff = [name.strip() for name in authors_str.replace('&', ',').split(',') if name.strip()]
                    for author_name in authors_in_aff:
                        aff_map[author_name] = aff.replace('\n', ' ').strip()

                for author in all_authors:
                    author_names.append(author)
                    author_affiliations.append(aff_map.get(author, "")) # 매핑된 소속 정보 할당
                return author_names, author_affiliations

        # JMC의 저자 파싱 로직 (JMCR와 유사하지만 약간 다를 수 있음)
        if source == 'JMC':
            # full_text에서 저자 정보를 찾는 로직
            # JMC는 JMCR과 유사한 구조일 가능성이 높음
            author_line_match = re.search(r'Show authors\n(.*?)\nJournal of Medical Case Reports', full_text_content, re.DOTALL)
            aff_section_match = re.search(r'Authors and Affiliations(.*?)(?:Contributions|Corresponding author)', full_text_content, re.DOTALL)
            
            if author_line_match and aff_section_match:
                # 저자 이름들을 순서대로 추출
                author_line = author_line_match.group(1).replace('&', ',').replace('…', '').replace('\n', '')
                all_authors = [name.strip() for name in author_line.split(',') if name.strip()]
                
                # 소속 정보를 딕셔너리에 매핑
                aff_section = aff_section_match.group(1)
                aff_map = {}
                # 각 소속별로 저자를 매칭하는 로직
                affiliations_text = re.findall(r'((?:Department|Division) of .*?)\n(.*?)(?=\n(?:Department|Division) of|\Z)', aff_section, re.DOTALL)
                for aff, authors_str, _ in affiliations_text:
                    authors_in_aff = [name.strip() for name in authors_str.replace('&', ',').split(',') if name.strip()]
                    for author_name in authors_in_aff:
                        aff_map[author_name] = aff.replace('\n', ' ').strip()

                for author in all_authors:
                    author_names.append(author)
                    author_affiliations.append(aff_map.get(author, ""))
                return author_names, author_affiliations

    # 3. 모든 경우에 대한 fallback - 빈 리스트 반환
    return author_names, author_affiliations

def parse_data(data, source, uid):
    """
    모든 데이터 형식에 적용할 수 있는 통합 파싱 함수입니다.
    """
    processed_articles = []
    articles = data.get('articles', []) if isinstance(data, dict) and 'articles' in data else data if isinstance(data, list) else []

    for article in articles:
        # full_text를 먼저 추출하여 저자 및 날짜 파싱에 사용
        full_text = ''
        if source == 'JMCR' and 'html_content' in article and isinstance(article.get('html_content'), dict):
            full_text = article['html_content'].get('full_text', '')
        elif source == 'JMC' and 'html_content' in article and isinstance(article.get('html_content'), dict):
            full_text = article['html_content'].get('full_text', '')
        elif source == 'MMWR':
            full_text = article.get('content', '')
        else:
            full_text = article.get('full_text', article.get('content', ''))
        
        author_names, author_affiliations = process_authors(article.get('authors', article.get('author')), source, full_text)

        if not any(author_affiliations):
            final_affiliations = []
        else:
            final_affiliations = author_affiliations

        abstract = clean_html(article.get('abstract', article.get('summary', article.get('description', article.get('excerpt')))))
        full_text_cleaned = clean_html(full_text)
        keywords = article.get('keywords', article.get('tags', article.get('mesh_terms', [])))
        
        # --- 최종 게재일 추출 로직 ---
        # 1. 최상위 키 우선 탐색
        pub_date = article.get('published_date', article.get('publication_date', article.get('pub_date', article.get('published', article.get('date')))))
        
        # 2. 구조화된 날짜 조합 (NEJM 등)
        if not pub_date and all(k in article for k in ['publication_year', 'publication_month', 'publication_day']):
            pub_date = f"{article['publication_year']}-{article['publication_month']}-{article['publication_day']}"
        
        # 3. 텍스트 파싱 (JMCR, JMC 등 최후의 수단)
        if not pub_date and source in ['JMCR', 'JMC']:
            match = re.search(r"Published:\s*(\d{1,2}\s+\w+\s+\d{4})", full_text, re.IGNORECASE)
            if match:
                pub_date = match.group(1)
        
        # 최종적으로 날짜가 없으면 'N/A'로 처리
        if not pub_date:
            pub_date = 'N/A'

        processed_articles.append({
            'id': uid,
            'title': article.get('title', 'N/A'),
            'authors': author_names,
            'affiliations': final_affiliations,
            'abstract': abstract,
            'full_text': full_text_cleaned,
            'keywords': keywords,
            'publication_date': pub_date,
            'source': source
        })
        uid += 1
        
    return processed_articles, uid

def merge_json_files_from_folder(root_folder, output_file):
    """
    지정된 루트 폴더와 그 하위의 모든 폴더를 탐색하여 JSON 파일을 병합합니다.
    """
    all_articles = []
    unique_id_counter = 1
    
    search_pattern = os.path.join(root_folder, '**', '*.json')
    json_files = glob.glob(search_pattern, recursive=True)
    
    if not json_files:
        print(f"지정한 폴더 '{root_folder}'와 그 하위 폴더에서 JSON 파일을 찾을 수 없습니다.")
        return

    print(f"'{root_folder}' 폴더와 하위 폴더에서 총 {len(json_files)}개의 JSON 파일을 찾았습니다. 병합을 시작합니다.")
    
    for file_path in json_files:
        filename = os.path.basename(file_path)
        
        # 경로에서 소스명 추출 (data 폴더 다음의 첫 번째 폴더명)
        path_parts = Path(file_path).parts
        folder_name = None
        
        # 'data' 다음의 폴더명을 소스명으로 사용
        try:
            data_index = path_parts.index('data')
            if data_index + 1 < len(path_parts):
                folder_name = path_parts[data_index + 1].upper()
        except (ValueError, IndexError):
            # 'data' 폴더가 없으면 상위 폴더명 사용
            folder_name = os.path.basename(os.path.dirname(file_path)).upper()
        
        # 폴더명을 소스명으로 매핑
        source_mapping = {
            'JMC': 'JMC',
            'JMCR': 'JMC',
            'BMJ': 'BMJ',
            'NEJM': 'NEJM',
            'MEDRXIV': 'MEDRXIV',
            'PUBMED': 'PUBMED',
            'WHO': 'WHO',
            'CDC': 'CDC',
            'ECDC': 'ECDC',
            'IDSA': 'IDSA',
            'VIROLOGY': 'VIROLOGY'
        }
        
        source_name = source_mapping.get(folder_name, folder_name) if folder_name else 'UNKNOWN'
        
        print(f"처리 중: {folder_name} 폴더의 {filename} (소스: {source_name})...")
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)

            processed_data, unique_id_counter = parse_data(data, source_name, unique_id_counter)
            all_articles.extend(processed_data)
            print(f" -> {len(processed_data)}개의 기사 처리 완료.")

        except Exception as e:
            print(f"'{filename}' 파일 처리 중 에러 발생: {e}")

    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(all_articles, f, ensure_ascii=False, indent=4)
    
    print(f"\n총 {len(all_articles)}개의 기사를 성공적으로 병합하여 '{output_file}' 파일에 저장했습니다.")

if __name__ == '__main__':
    TARGET_ROOT_DIRECTORY = 'data' 
    OUTPUT_FILENAME = 'merged_data.json'
    
    merge_json_files_from_folder(TARGET_ROOT_DIRECTORY, OUTPUT_FILENAME)