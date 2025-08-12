import gspread
from oauth2client.service_account import ServiceAccountCredentials
import pandas as pd
from datetime import datetime

# ====== 설정 ======
SCOPES = [
    'https://www.googleapis.com/auth/spreadsheets',
    'https://www.googleapis.com/auth/drive'
]
CREDS_FILE = "C:\\Users\\oh200\\anaconda3\\envs\\hiju\\dirlqnswhxk-5f085d7fd949.json"
SPREADSHEET_URL = 'https://docs.google.com/spreadsheets/d/1TNXyz5QbxY4rvrw-MxiryqqvwtrvabI2lS_QFp5xEpU/edit?usp=sharing'

TARGET_METRICS = ["PER", "PBR", "ROE", "EPS", "BPS", "종가", "거래량"]

# ====== 헬퍼 ======
def log(msg):
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}")

def safe_float(v):
    try:
        return float(str(v).replace(",", "").strip())
    except:
        return None

# ====== 메인 ======
def main():
    creds = ServiceAccountCredentials.from_json_keyfile_name(CREDS_FILE, SCOPES)
    client = gspread.authorize(creds)
    ss = client.open_by_url(SPREADSHEET_URL)

    # 1. 날짜 형식 시트만 가져오기
    ws_list = ss.worksheets()
    date_sheets = []
    for ws in ws_list:
        try:
            pd.to_datetime(ws.title)
            date_sheets.append(ws)
        except:
            continue
    date_sheets = sorted(date_sheets, key=lambda w: w.title)
    last_30_sheets = date_sheets[-30:]

    # 2. 전체 시트 데이터 메모리에 저장
    all_data = {}
    for ws in last_30_sheets:
        values = ws.get_all_values()
        if not values:
            continue
        df = pd.DataFrame(values[1:], columns=values[0])
        df["종목코드"] = df["종목코드"].astype(str)
        all_data[ws.title] = df

    # 3. 최신 시트에서 시가총액 상위 10개 추출
    latest_date = last_30_sheets[-1].title
    df_latest = all_data[latest_date].copy()
    df_latest["시가총액"] = df_latest["시가총액"].apply(lambda x: int(str(x).replace(",", "") or "0"))
    top10_codes = df_latest.sort_values("시가총액", ascending=False).head(10)["종목코드"].tolist()

    # 4. 날짜별 데이터 수집
    result = {}
    dates = list(all_data.keys())
    for date_str in dates:
        df_day = all_data[date_str]
        for code in top10_codes:
            row = df_day[df_day["종목코드"] == code]
            if row.empty:
                continue
            name = row.iloc[0]["종목명"]
            if name not in result:
                result[name] = {m: {} for m in TARGET_METRICS}

            for metric in TARGET_METRICS:
                val = safe_float(row.iloc[0].get(metric, ""))
                result[name][metric][date_str] = val

    # 5. 열/행 변환된 데이터 구성
    header = ["날짜"]
    for name in result.keys():
        for metric in TARGET_METRICS:
            header.append(f"{name}_{metric}")

    output = [header]
    for date in dates:
        row_data = [date]
        for name in result.keys():
            for metric in TARGET_METRICS:
                row_data.append(result[name][metric].get(date, ""))
        output.append(row_data)

    # 6. "명령" 시트 업데이트
    try:
        cmd_ws = ss.worksheet("명령")
    except:
        cmd_ws = ss.add_worksheet("명령", rows="100", cols="40")
    cmd_ws.clear()
    cmd_ws.update(output)

    log("✅ 명령 시트 업데이트 완료! (행/열 변환됨)")

if __name__ == "__main__":
    main()
