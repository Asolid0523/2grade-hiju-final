import platform
import gspread
import pandas as pd
import datetime
import time
from PyQt5.QtWidgets import QApplication
from pykiwoom.kiwoom import *
from oauth2client.service_account import ServiceAccountCredentials

print(platform.architecture())

# ===== [설정] =====
SHEET_URL = "https://docs.google.com/spreadsheets/d/1TNXyz5QbxY4rvrw-MxiryqqvwtrvabI2lS_QFp5xEpU/edit"
KEY_PATH = "C:\\Users\\oh200\\anaconda3\\envs\\hiju\\dirlqnswhxk-5f085d7fd949.json"
MAX_ROWS = 200
DAYS = 30
SLEEP_SEC = 0.5
DB_SHEET_NAME = "시가총액 조사"
FIXED_SHEET_NAMES = ["통계분석", "통계데이터", "뉴스크롤링", "명령", "매매내역", "통장정보"]

COLUMNS = [
    "종목코드", "종목명",
    "시가", "고가", "저가", "종가", "거래량", "전일종가", "전일대비", "등락률",
    "PER", "PBR", "ROE", "EPS", "BPS", "부채비율"
]

# ===== [PyQt5, 키움 API 연결] =====
app = QApplication([])
kiwoom = Kiwoom()
kiwoom.CommConnect(block=True)
print("✅ 키움 API 로그인 완료")

# ===== [구글 시트 연결] =====
gscope = [
    'https://spreadsheets.google.com/feeds',
    'https://www.googleapis.com/auth/spreadsheets',
    'https://www.googleapis.com/auth/drive.file',
    'https://www.googleapis.com/auth/drive'
]
creds = ServiceAccountCredentials.from_json_keyfile_name(KEY_PATH, gscope)
client = gspread.authorize(creds)
sheet = client.open_by_url(SHEET_URL)

def clean_code(code_raw):
    code = code_raw.replace("'", "").replace("`", "").replace("’", "").strip()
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

def get_top200_codes_from_db(sheet, db_name="데이터베이스", limit=200):
    ws_db = sheet.worksheet(db_name)
    all_values = ws_db.get_all_values()
    if not all_values or len(all_values) < 2:
        print("데이터베이스 시트에 데이터 없음.")
        return []
    colnames = all_values[0]
    try:
        code_idx = colnames.index("종목코드")
        mcap_idx = colnames.index("시가총액")
    except Exception as e:
        print("필수 컬럼 없음:", e)
        return []
    stocks = []
    for row in all_values[1:]:
        try:
            code = clean_code(row[code_idx])
            mcap = clean_mcap(row[mcap_idx])
            if len(code) == 6 and mcap > 0:
                stocks.append((code, mcap))
        except Exception as e:
            continue
    stocks_sorted = sorted(stocks, key=lambda x: x[1], reverse=True)[:limit]
    codes_only = [code for code, mcap in stocks_sorted]
    return codes_only

def get_past_business_days(n, end_date=None):
    days = []
    today = datetime.datetime.now() if end_date is None else end_date
    today = today.replace(hour=0, minute=0, second=0, microsecond=0)
    today -= datetime.timedelta(days=1)
    delta = datetime.timedelta(days=1)
    while len(days) < n:
        if today.weekday() < 5:
            days.append(today)
        today -= delta
    return sorted(days)

def header_matches(row):
    if len(row) != len(COLUMNS):
        return False
    return all(a.strip() == b.strip() for a, b in zip(row, COLUMNS))

def safe_float(val):
    try:
        return float(str(val).replace(",", "").replace("%", ""))
    except:
        return 0.0

def get_col(row, *cols):
    for col in cols:
        if col in row:
            return row[col]
    return ""

dates = get_past_business_days(DAYS)
top200_codes = get_top200_codes_from_db(sheet, DB_SHEET_NAME, MAX_ROWS)

all_worksheets = sheet.worksheets()
ws_dict = {ws.title: ws for ws in all_worksheets}
date_ws_dict = {ws.title: ws for ws in all_worksheets if ws.title.count('-') == 2}

for dt in dates:
    date_str = dt.strftime("%Y-%m-%d")
    ymd = dt.strftime("%Y%m%d")
    print(f"▶️ [{date_str}] 데이터 수집 시작")

    # 날짜 시트가 이미 있다면, 1행 헤더 검사
    reset_needed = True
    if date_str in date_ws_dict:
        ws = date_ws_dict[date_str]
        try:
            all_values = ws.get_all_values()
            if all_values and header_matches(all_values[0]):
                print(f" - {date_str} 시트는 헤더 완벽 일치 → 그대로 둠 (skip)")
                reset_needed = False
        except Exception as e:
            print(f"   → {date_str} 시트 get_all_values 오류, 강제 리셋: {e}")
            reset_needed = True

        if reset_needed:
            ws.clear()
            time.sleep(SLEEP_SEC)
    else:
        ws = sheet.add_worksheet(title=date_str, rows="500", cols=str(len(COLUMNS)))
        date_ws_dict[date_str] = ws
        time.sleep(SLEEP_SEC)

    # 헤더 완벽 일치면 skip, 아니면 갱신
    if not reset_needed:
        continue

    rows = [COLUMNS]
    for code in top200_codes:
        try:
            name = kiwoom.GetMasterCodeName(code)
            print(f" - {code} opt10081 요청")
            chart = kiwoom.block_request("opt10081",
                                         종목코드=code,
                                         기준일자=ymd,
                                         수정주가구분=1,
                                         output="주식일봉차트조회",
                                         next=0)
            time.sleep(SLEEP_SEC)
            if chart is None or not isinstance(chart, pd.DataFrame) or chart.empty:
                print(f"   → opt10081 {code} empty, 건너뜀")
                continue
            row = chart.iloc[0]
            시가 = safe_float(row.get("시가", 0))
            고가 = safe_float(row.get("고가", 0))
            저가 = safe_float(row.get("저가", 0))
            종가 = safe_float(row.get("현재가", 0))
            거래량 = safe_float(row.get("거래량", 0))
            전일종가 = safe_float(chart.iloc[1]["현재가"]) if len(chart) >= 2 else 종가
            전일대비 = 종가 - 전일종가
            등락률 = round((전일대비 / 전일종가) * 100, 2) if 전일종가 != 0 else 0

            print(f" - {code} opt10001 요청")
            info = kiwoom.block_request("opt10001", 종목코드=code, output="주식기본정보", next=0)
            time.sleep(SLEEP_SEC)
            if isinstance(info, pd.DataFrame) and not info.empty:
                _row = info.iloc[0]
                PER = safe_float(get_col(_row, 'PER'))
                PBR = safe_float(get_col(_row, 'PBR'))
                ROE = safe_float(get_col(_row, 'ROE'))
                EPS = safe_float(get_col(_row, 'EPS'))
                BPS = safe_float(get_col(_row, 'BPS'))
                부채비율 = safe_float(get_col(_row, '부채비율', '부채 비율', 'DebtRatio', 'Debt Ratio'))
            else:
                PER = PBR = ROE = EPS = BPS = 부채비율 = 0.0

            rows.append([
                code, name, 시가, 고가, 저가, 종가, 거래량, 전일종가, 전일대비, 등락률,
                PER, PBR, ROE, EPS, BPS, 부채비율
            ])
            time.sleep(SLEEP_SEC)
        except Exception as e:
            print(f"{date_str} {code} 오류: {e}")
            continue

    try:
        ws.update(values=rows, range_name="A1")
        print(f"✅ [{date_str}] 시트 저장 완료 (종목 {len(rows)-1}개)")
        time.sleep(SLEEP_SEC)
    except Exception as e:
        print(f"시트 저장 오류: {e}")
        continue

# 날짜 시트는 앞으로, 고정 6개는 맨 뒤로
def reorder_sheets_with_fixed_last(sheet, fixed_names):
    worksheets = sheet.worksheets()
    date_ws = []
    fixed_ws = []
    for ws in worksheets:
        if ws.title in fixed_names:
            fixed_ws.append(ws)
        elif ws.title.count('-') == 2:
            try:
                dt = datetime.datetime.strptime(ws.title, "%Y-%m-%d")
                date_ws.append((ws, dt))
            except:
                date_ws.append((ws, None))
        else:
            date_ws.append((ws, None))
    date_ws.sort(key=lambda x: (x[1] is None, x[1] or ws.title))
    for idx, (ws, _) in enumerate(date_ws):
        ws.update_index(idx)
        time.sleep(0.2)
    for i, ws in enumerate(fixed_ws):
        ws.update_index(len(date_ws) + i)
        time.sleep(0.2)
    print("✅ 날짜 시트는 앞으로, 고정 시트 6개는 항상 맨 뒤로 정렬 완료.")

reorder_sheets_with_fixed_last(sheet, FIXED_SHEET_NAMES)
print("모든 날짜 데이터 수집/업데이트 및 시트 정렬 완료!")
