import gspread
from oauth2client.service_account import ServiceAccountCredentials
import requests
import time
import sys

# 본인 네이버 개발자센터의 실제 Client ID/Secret
NAVER_CLIENT_ID = "nITL6KmFwWrqfTmx54JM"
NAVER_CLIENT_SECRET = "KnPQzYUou4"

SCOPES = [
    'https://www.googleapis.com/auth/spreadsheets',
    'https://www.googleapis.com/auth/drive'
]
CREDS_FILE = "C:\\Users\\oh200\\anaconda3\\envs\\hiju\\dirlqnswhxk-5f085d7fd949.json"
SPREADSHEET_URL = 'https://docs.google.com/spreadsheets/d/1TNXyz5QbxY4rvrw-MxiryqqvwtrvabI2lS_QFp5xEpU/edit?usp=sharing'
NEWS_MAX = 100  # 한 번에 최대 100개 뉴스

def colnum_to_excel(col):
    """숫자를 구글시트 열 문자열(A, B, ..., Z, AA, AB ...)로 변환"""
    col_str = ''
    while col > 0:
        col, remainder = divmod(col - 1, 26)
        col_str = chr(65 + remainder) + col_str
    return col_str

def get_news_sheet(client):
    spreadsheet = client.open_by_url(SPREADSHEET_URL)
    try:
        ws = spreadsheet.worksheet("뉴스크롤링")
    except gspread.exceptions.WorksheetNotFound:
        ws = spreadsheet.add_worksheet(title="뉴스크롤링", rows="1000", cols=str(NEWS_MAX + 2))
    return ws

def fetch_code_name_from_latest_datesheet(client):
    spreadsheet = client.open_by_url(SPREADSHEET_URL)
    ws_list = spreadsheet.worksheets()
    date_ws = []
    for ws in ws_list:
        title = ws.title
        if title.count('-') == 2:
            try:
                time.strptime(title, '%Y-%m-%d')
                date_ws.append(ws)
            except:
                continue
    if not date_ws:
        print("❗️ 날짜 시트가 없습니다.")
        sys.exit(1)
    latest_ws = sorted(date_ws, key=lambda x: x.title)[-1]
    values = latest_ws.get_all_values()
    if not values or len(values) < 2:
        print("❗️ 최신 날짜 시트에 데이터가 없습니다.")
        sys.exit(1)
    header = values[0]
    try:
        code_idx = header.index("종목코드")
        name_idx = header.index("종목명")
    except ValueError:
        print("❗️ 종목코드/종목명 칼럼을 찾을 수 없습니다.")
        sys.exit(1)
    code_list, name_list = [], []
    for row in values[1:]:
        if len(row) > max(code_idx, name_idx):
            code = row[code_idx].strip().replace("'", "")
            name = row[name_idx].strip()
            if code and name:
                code_list.append(code)
                name_list.append(name)
    print(f"최신 시트에서 {len(code_list)}개 종목코드/명 추출 완료")
    return code_list, name_list

def naver_news_api_search(stock_name, max_news=NEWS_MAX):
    url = "https://openapi.naver.com/v1/search/news.json"
    headers = {
        "X-Naver-Client-Id": NAVER_CLIENT_ID,
        "X-Naver-Client-Secret": NAVER_CLIENT_SECRET,
    }
    params = {
        "query": stock_name,
        "display": max_news,      # 한 번에 100개까지
        "start": 1,
        "sort": "date",
    }
    try:
        resp = requests.get(url, headers=headers, params=params, timeout=10)
    except Exception as e:
        print(f"❗️ 네이버 API 연결실패({stock_name}): {e}")
        return ["API 연결실패"] * max_news
    news_list = []
    if resp.status_code != 200:
        print(f"❗️네이버 뉴스 API 에러({stock_name}): {resp.status_code} / {resp.text}")
        return ["API오류"] * max_news
    items = resp.json().get("items", [])
    for item in items:
        title = item.get("title", "").replace("<b>", "").replace("</b>", "")
        description = item.get("description", "").replace("<b>", "").replace("</b>", "")
        link = item.get("originallink", "")
        content = f"{title}\n{description}\n{link}"
        news_list.append(content)
    while len(news_list) < max_news:
        news_list.append("")
    return news_list

def main():
    print("프로그램 시작")
    creds = ServiceAccountCredentials.from_json_keyfile_name(CREDS_FILE, SCOPES)
    client = gspread.authorize(creds)
    news_sheet = get_news_sheet(client)

    code_list, name_list = fetch_code_name_from_latest_datesheet(client)
    if not code_list or not name_list:
        print("❗️ 종목 데이터가 없습니다.")
        sys.exit(1)

    # 모든 종목 뉴스 데이터를 한 번에 메모리에 모아서
    all_rows = []
    for idx, stock_name in enumerate(name_list):
        print(f"[{idx+1}/{len(name_list)}] '{stock_name}' 뉴스 수집 중...")
        news_list = naver_news_api_search(stock_name, NEWS_MAX)
        row = [code_list[idx], stock_name] + news_list
        all_rows.append(row)
        print(f"[{idx+1}] '{stock_name}' 완료.")

    # 구글 시트에 한 번에 전체 업로드
    news_sheet.clear()
    header = ["종목코드", "종목명"] + [f"뉴스{i+1}" for i in range(NEWS_MAX)]
    end_col = colnum_to_excel(NEWS_MAX + 2)
    news_sheet.update(values=[header] + all_rows, range_name=f"A1:{end_col}{len(all_rows)+1}")
    print("✅ 모든 뉴스 크롤링 및 시트 저장 완료")

if __name__ == '__main__':
    main()
