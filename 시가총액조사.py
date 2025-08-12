import platform
import gspread
import time
from PyQt5.QtWidgets import QApplication
from pykiwoom.kiwoom import *
from oauth2client.service_account import ServiceAccountCredentials

print(platform.architecture())

# ===== [설정] =====
SHEET_URL = "https://docs.google.com/spreadsheets/d/1TNXyz5QbxY4rvrw-MxiryqqvwtrvabI2lS_QFp5xEpU/edit"
KEY_PATH = "C:\\Users\\oh200\\anaconda3\\envs\\hiju\\dirlqnswhxk-5f085d7fd949.json"
LIMIT = 200
DB_SHEET_NAME = "시가총액 조사"   # <<== 여기만 변경

# ===== [Google Sheets 연결] =====
scope = [
    'https://spreadsheets.google.com/feeds',
    'https://www.googleapis.com/auth/spreadsheets',
    'https://www.googleapis.com/auth/drive.file',
    'https://www.googleapis.com/auth/drive'
]
creds = ServiceAccountCredentials.from_json_keyfile_name(KEY_PATH, scope)
client = gspread.authorize(creds)
sheet = client.open_by_url(SHEET_URL)

def get_or_create_db_ws(sheet, db_name, columns):
    try:
        ws = sheet.worksheet(db_name)
        # 헤더가 다르면 첫 행을 교체
        if ws.row_values(1) != columns:
            ws.delete_rows(1)
            ws.insert_row(columns, 1)
        return ws
    except Exception:
        ws = sheet.add_worksheet(title=db_name, rows="500", cols=str(len(columns)))
        ws.append_row(columns)
        return ws

# ===== PyQt5 및 키움 연결 =====
app = QApplication([])
kiwoom = Kiwoom()
kiwoom.CommConnect(block=True)
print("✅ 키움 API 로그인 완료")

def get_market_codes():
    codes_kospi = kiwoom.GetCodeListByMarket("0")
    codes_kosdaq = kiwoom.GetCodeListByMarket("10")
    codes = list(set(codes_kospi + codes_kosdaq))
    print(f"코스피: {len(codes_kospi)} / 코스닥: {len(codes_kosdaq)} / 전체: {len(codes)}")
    return codes

def get_marketcap_data_batch(codes, batch_size=100, sleep_sec=0.3):
    filter_keywords = ["ETF", "ETN", "스팩", "리츠", "인덱스", "선물", "예탁", "스펙"]
    batch = []
    for idx, code in enumerate(codes):
        try:
            name = kiwoom.GetMasterCodeName(code)
            if any(x in name.upper() for x in filter_keywords):
                continue
            df = kiwoom.block_request("opt10001",
                                      종목코드=code,
                                      output="주식기본정보",
                                      next=0)
            if df.empty:
                continue
            시가총액 = df.iloc[0].get("시가총액", "0")
            try:
                시가총액_int = int(str(시가총액).replace(",", "") or 0)
            except:
                시가총액_int = 0
            batch.append([code, name, 시가총액_int])
        except Exception as e:
            print(f"[{code}] 오류: {e}")
        time.sleep(sleep_sec)
        if len(batch) >= batch_size:
            yield batch
            batch = []
    if batch:
        yield batch

columns = ["종목코드", "종목명", "시가총액"]

print(f"📡 '{DB_SHEET_NAME}' 시트에 시가총액 데이터(중복 없이 신규만) 100개씩 쌓습니다.")

codes = get_market_codes()

ws_db = get_or_create_db_ws(sheet, DB_SHEET_NAME, columns)

# ====== 기존 데이터 중복검사용 종목코드 집합 ======
try:
    all_values = ws_db.get_all_values()
    exist_codes = set(row[0] for row in all_values[1:] if len(row) > 0)
    print(f"기존 시트 종목코드 수: {len(exist_codes)}")
except Exception as e:
    print(f"❌ 기존 데이터 로딩 오류: {e}")
    exist_codes = set()

# ====== 데이터 수집 및 신규만 append ======
new_row_count = 0
for batch in get_marketcap_data_batch(codes, batch_size=100, sleep_sec=0.3):
    for info in batch:
        code = info[0]
        if code in exist_codes:
            print(f"중복 건너뜀: {code}")
            continue
        try:
            ws_db.append_row(info)
            exist_codes.add(code)
            new_row_count += 1
            print(f"저장: {info[0]} ({info[1]})")
        except Exception as e:
            print(f"[{info[0]}] 시트 저장 오류: {e}")
        time.sleep(1)  # 구글 API 과부하 방지

print(f"✅ 시가총액 데이터 저장 완료! (신규 {new_row_count}건, 기존 데이터/정렬/삭제 없음)")
