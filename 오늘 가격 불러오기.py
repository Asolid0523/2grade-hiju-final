import platform
import gspread
import datetime
import time
from PyQt5.QtWidgets import QApplication
from pykiwoom.kiwoom import *
from oauth2client.service_account import ServiceAccountCredentials

print(platform.architecture())

# ===== [설정] =====
SHEET_URL = "https://docs.google.com/spreadsheets/d/1TNXyz5QbxY4rvrw-MxiryqqvwtrvabI2lS_QFp5xEpU/edit"
KEY_PATH = "C:\\Users\\oh200\\anaconda3\\envs\\hiju\\dirlqnswhxk-5f085d7fd949.json"
LIMIT = 200  # 200개 제한
UPDATE_INTERVAL = 180
DB_SHEET_NAME = "시가총액 조사"   # 또는 "시가총액 조사" (원하는 시트명으로 바꿔도 됨)

columns = [
    "종목코드", "종목명", "현재가", "시가", "고가", "저가", "전일가", "거래량", "등락률",
    "PER", "PBR", "ROE", "EPS", "BPS", "시가총액"
]

scope = [
    'https://spreadsheets.google.com/feeds',
    'https://www.googleapis.com/auth/spreadsheets',
    'https://www.googleapis.com/auth/drive.file',
    'https://www.googleapis.com/auth/drive'
]
creds = ServiceAccountCredentials.from_json_keyfile_name(KEY_PATH, scope)
client = gspread.authorize(creds)
sheet = client.open_by_url(SHEET_URL)

def get_or_create_today_ws(today_name, ws_list):
    for ws in ws_list:
        if ws.title == today_name:
            return ws
    try:
        ws = sheet.add_worksheet(title=today_name, rows="500", cols="16")
        print(f"✅ '{today_name}' 시트 새로 생성")
        return ws
    except Exception as e:
        print(f"❌ 시트 생성 오류: {e}")
        return sheet.worksheet(today_name)

def clean_code(code_raw):
    code = str(code_raw).replace("'", "").replace("`", "").replace("’", "").strip()
    try:
        code_int = int(code.lstrip("0"))
        code = str(code_int).zfill(6)
    except:
        code = code.zfill(6)
    return code

def clean_mcap(mcap_raw):
    mcap = str(mcap_raw).replace(",", "").replace("'", "").replace("`", "").replace("’", "").strip()
    try:
        mcap = int(mcap)
    except:
        mcap = 0
    return mcap

def get_top200_codes_from_db(sheet, db_name=DB_SHEET_NAME, limit=200):
    ws_db = sheet.worksheet(db_name)
    all_values = ws_db.get_all_values()
    if not all_values or len(all_values) < 2:
        print("DB 시트에 데이터 없음.")
        return []
    colnames = all_values[0]
    try:
        code_idx = colnames.index("종목코드")
        name_idx = colnames.index("종목명")
        mcap_idx = colnames.index("시가총액")
    except Exception as e:
        print("필수 컬럼 없음:", e)
        return []
    stocks = []
    for row in all_values[1:]:
        try:
            code = clean_code(row[code_idx])
            name = row[name_idx].strip()
            mcap = clean_mcap(row[mcap_idx])
            if len(code) == 6 and mcap > 0:
                stocks.append({"code": code, "name": name, "mcap": mcap})
        except Exception as e:
            continue
    stocks_sorted = sorted(stocks, key=lambda x: x["mcap"], reverse=True)[:limit]
    code_name_list = [[stock["code"], stock["name"]] for stock in stocks_sorted]
    return code_name_list

# ===== PyQt5 및 키움 연결 =====
app = QApplication([])
kiwoom = Kiwoom()
kiwoom.CommConnect(block=True)
print("✅ 키움 API 로그인 완료")

def get_realtime_stock_infos(code_name_list):
    infos = []
    for idx, (code, name) in enumerate(code_name_list):
        try:
            df = kiwoom.block_request("opt10001",
                                      종목코드=code,
                                      output="주식기본정보",
                                      next=0)
            if df.empty:
                print(f"({idx+1}/{len(code_name_list)}) {code} : 조회 결과 없음")
                continue
            row = df.iloc[0]
            def safe_int(x):
                try: return int(str(x).replace(",", "").replace("'", "").strip())
                except: return ""
            infos.append([
                code,
                name,
                safe_int(row.get("현재가", "")),
                safe_int(row.get("시가", "")),
                safe_int(row.get("고가", "")),
                safe_int(row.get("저가", "")),
                safe_int(row.get("전일가", "")),
                safe_int(row.get("거래량", "")),
                row.get("등락율", ""),
                row.get("PER", ""),
                row.get("PBR", ""),
                row.get("ROE", ""),
                row.get("EPS", ""),
                row.get("BPS", ""),
                safe_int(row.get("시가총액", "")),
            ])
            print(f"({idx+1}/{len(code_name_list)}) {code} {name} 시가총액: {row.get('시가총액','')}")
        except Exception as e:
            print(f"({idx+1}/{len(code_name_list)}) {code} 오류: {e}")
        time.sleep(0.3)
    return infos

print("📡 DB 시트 기준 시가총액 상위 200개 종목 실시간 데이터 → 오늘 날짜 시트에 업데이트")

while True:
    today_name = datetime.datetime.now().strftime("%Y-%m-%d")
    ws_list = sheet.worksheets()
    ws_today = get_or_create_today_ws(today_name, ws_list)

    # 매번 DB 시트에서 시가총액 상위 200개 추출
    code_name_list = get_top200_codes_from_db(sheet, DB_SHEET_NAME, LIMIT)
    if not code_name_list:
        print("❌ DB 시트에서 코드/명 추출 실패. 3분 후 재시도.")
        time.sleep(UPDATE_INTERVAL)
        continue

    # 실시간 데이터 수집
    stock_infos = get_realtime_stock_infos(code_name_list)
    rows = [columns] + stock_infos

    # 오늘 시트 전체 clear/update
    try:
        ws_today.clear()
        ws_today.update(rows)
        print(f"✅ {datetime.datetime.now()} [{today_name}] 시가총액 상위 200개 실시간 업데이트 완료 ({len(stock_infos)} 종목)")
    except Exception as e:
        print(f"❌ 구글 시트 업데이트 실패: {e}")

    time.sleep(UPDATE_INTERVAL)
