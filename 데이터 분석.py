import gspread
from oauth2client.service_account import ServiceAccountCredentials
import pandas as pd
import numpy as np
import requests
import time
import os
import json
from datetime import datetime

SCOPES = [
    'https://www.googleapis.com/auth/spreadsheets',
    'https://www.googleapis.com/auth/drive'
]
CREDS_FILE = "C:\\Users\\oh200\\anaconda3\\envs\\hiju\\dirlqnswhxk-5f085d7fd949.json"
SPREADSHEET_URL = 'https://docs.google.com/spreadsheets/d/1TNXyz5QbxY4rvrw-MxiryqqvwtrvabI2lS_QFp5xEpU/edit?usp=sharing'
DART_KEY = "56cdf7153ed6f1a958989bb7fa3d39d5ce615d50"

indicator_names = [
    "상대강도지수", "단순상대강도지수", "15일이동평균선", "25일이동평균선",
    "스토캐스틱 %K", "스토캐스틱 %D",
    "볼린저밴드 상단", "볼린저밴드 중심선", "볼린저밴드 하단",
    "평균진폭범위", "누적거래량지표", "15일표준편차", "25일표준편차",
    "15일평균거래량"
]
dart_years = ["2020", "2021", "2022", "2023", "2024"]
dart_reprt_code = "11011"
json_save_dir = "dart_json"

def log(message):
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {message}")

def safe_int(val):
    try:
        return int(str(val).replace(',', '').replace("'", '').strip().lstrip('0') or '0')
    except:
        return 0

def read_ohlcv_by_sheets(client):
    log("[1/5] 구글시트 OHLCV 전체 데이터 읽기")
    spreadsheet = client.open_by_url(SPREADSHEET_URL)
    ws_list = spreadsheet.worksheets()
    date_ws_list = []

    for ws in ws_list:
        title = ws.title
        if title.count('-') == 2:
            try:
                pd.to_datetime(title)
                date_ws_list.append(ws)
            except:
                continue

    latest_ws = sorted(date_ws_list, key=lambda ws: ws.title)[-1]
    latest_date = latest_ws.title
    latest_values = latest_ws.get_all_values()
    header = latest_values[0]
    col_idx = {name: i for i, name in enumerate(header)}

    mcap_map = {}
    for row in latest_values[1:]:
        if '시가총액' in col_idx and '종목코드' in col_idx:
            code = row[col_idx['종목코드']]
            mcap = safe_int(row[col_idx['시가총액']])
            mcap_map[code] = mcap

    all_records = []
    for ws in date_ws_list:
        date = ws.title
        try:
            values = ws.get_all_values()
        except Exception as e:
            log(f"[{date}] get_all_values() 실패: {e}")
            time.sleep(3)
            continue

        if not values or len(values) < 2:
            time.sleep(1.5)
            continue

        header = values[0]
        col_idx = {name: i for i, name in enumerate(header)}

        for row in values[1:]:
            if len(row) < 7:
                continue
            try:
                code = row[col_idx['종목코드']]
                name = row[col_idx['종목명']]
                def fix_value(field):
                    try:
                        val = float(row[col_idx[field]])
                        return str(abs(val))
                    except:
                        return row[col_idx[field]]
                record = {
                    '종목코드': code,
                    '종목명': name,
                    '날짜': date,
                    '시가': fix_value('시가'),
                    '고가': fix_value('고가'),
                    '저가': fix_value('저가'),
                    '종가': fix_value('종가'),
                    '거래량': row[col_idx['거래량']],
                    '시가총액': safe_int(row[col_idx['시가총액']]) if '시가총액' in col_idx else mcap_map.get(code, 0)
                }
                if '현재가' in col_idx:
                    record['현재가'] = fix_value('현재가')
                all_records.append(record)
            except Exception as e:
                log(f"오류 발생: {e}")
                continue
        time.sleep(1.5)

    df = pd.DataFrame(all_records)
    if len(mcap_map) > 0:
        top_codes = [code for code, _ in sorted(mcap_map.items(), key=lambda x: -x[1])][:200]
        df = df[df['종목코드'].isin(top_codes)]

    log(f"   > {len(df['종목코드'].unique())}개 종목 데이터 적재 (시가총액 상위 200)")
    return df, mcap_map

def calc_indicators_for_group(df_group):
    df = df_group.sort_values('날짜')
    try:
        for col in ['시가', '고가', '저가', '종가', '거래량']:
            df[col] = pd.to_numeric(df[col], errors='coerce')
        result = {}
        result["15일이동평균선"] = df['종가'].rolling(window=15).mean().iloc[-1] if len(df) >= 15 else 0
        result["25일이동평균선"] = df['종가'].rolling(window=25).mean().iloc[-1] if len(df) >= 25 else 0
        delta = df['종가'].diff()
        gain = delta.clip(lower=0)
        loss = -delta.clip(upper=0)
        avg_gain = gain.ewm(alpha=1/14, min_periods=14).mean()
        avg_loss = loss.ewm(alpha=1/14, min_periods=14).mean()
        rs = avg_gain / avg_loss
        rsi = 100 - (100 / (1 + rs))
        result["상대강도지수"] = rsi.iloc[-1] if not rsi.isna().all() else 0
        avg_gain_simple = gain.rolling(window=14).mean()
        avg_loss_simple = loss.rolling(window=14).mean()
        rs_simple = avg_gain_simple / avg_loss_simple
        rsi_simple = 100 - (100 / (1 + rs_simple))
        result["단순상대강도지수"] = rsi_simple.iloc[-1] if not rsi_simple.isna().all() else 0
        low14 = df['저가'].rolling(window=14).min()
        high14 = df['고가'].rolling(window=14).max()
        percent_k = ((df['종가'] - low14) / (high14 - low14) * 100)
        percent_d = percent_k.rolling(window=3).mean()
        result["스토캐스틱 %K"] = percent_k.iloc[-1] if len(percent_k.dropna()) > 0 else 0
        result["스토캐스틱 %D"] = percent_d.iloc[-1] if len(percent_d.dropna()) > 0 else 0
        ma20 = df['종가'].rolling(window=20).mean()
        std20 = df['종가'].rolling(window=20).std()
        result["볼린저밴드 중심선"] = ma20.iloc[-1] if len(ma20.dropna()) > 0 else 0
        result["볼린저밴드 상단"] = (ma20 + 2 * std20).iloc[-1] if len(ma20.dropna()) > 0 else 0
        result["볼린저밴드 하단"] = (ma20 - 2 * std20).iloc[-1] if len(ma20.dropna()) > 0 else 0
        high_low = df['고가'] - df['저가']
        high_close = (df['고가'] - df['종가'].shift()).abs()
        low_close = (df['저가'] - df['종가'].shift()).abs()
        tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        atr = tr.rolling(window=14).mean()
        result["평균진폭범위"] = atr.iloc[-1] if len(atr.dropna()) > 0 else 0
        obv = [0]
        for i in range(1, len(df)):
            if df['종가'].iloc[i] > df['종가'].iloc[i-1]:
                obv.append(obv[-1] + df['거래량'].iloc[i])
            elif df['종가'].iloc[i] < df['종가'].iloc[i-1]:
                obv.append(obv[-1] - df['거래량'].iloc[i])
            else:
                obv.append(obv[-1])
        result["누적거래량지표"] = obv[-1]
        result["15일표준편차"] = df['종가'].rolling(window=15).std().iloc[-1] if len(df) >= 15 else 0
        result["25일표준편차"] = df['종가'].rolling(window=25).std().iloc[-1] if len(df) >= 25 else 0
        result["15일평균거래량"] = df['거래량'].rolling(window=15).mean().iloc[-1] if len(df) >= 15 else 0
        for k in result:
            if pd.isna(result[k]) or np.isinf(result[k]):
                result[k] = 0
        return result
    except Exception as e:
        log(f"[지표계산오류] {e}")
        return {k:0 for k in indicator_names}

def get_dart_corp_code_map():
    fname = "dart_corp_codes.csv"
    zipfile_name = "corpCode.zip"
    xmlfile_name = "CORPCODE.xml"
    if not os.path.exists(fname):
        log("[2/5] DART 기업코드 ZIP 다운로드 및 파싱")
        url = f"https://opendart.fss.or.kr/api/corpCode.xml?crtfc_key={DART_KEY}"
        for f in [zipfile_name, xmlfile_name]:
            if os.path.exists(f):
                os.remove(f)
        resp = requests.get(url)
        with open(zipfile_name, "wb") as f:
            f.write(resp.content)
        import xml.etree.ElementTree as ET
        import zipfile
        with zipfile.ZipFile(zipfile_name, 'r') as zipf:
            zipf.extractall()
        tree = ET.parse(xmlfile_name)
        root = tree.getroot()
        rows = []
        for child in root.findall('list'):
            code = child.find('corp_code').text.strip()
            name = child.find('corp_name').text.strip()
            stock = child.find('stock_code').text.strip()
            rows.append([name, code, stock])
        df = pd.DataFrame(rows, columns=["corp_name","corp_code","stock_code"])
        df.to_csv(fname, index=False)
        log(f"   > DART 기업코드 {len(df)}개 저장 완료")
    else:
        df = pd.read_csv(fname, dtype=str)
        log(f"   > DART 기업코드 CSV {len(df)}개 로드 완료")
    code_map = {}
    for _, row in df.iterrows():
        if pd.notna(row['stock_code']) and len(str(row['stock_code']))==6:
            code_map[str(row['stock_code'])] = row['corp_code']
    return code_map

def get_dart_all_financials(corp_code, stock_code, years):
    if not os.path.exists(json_save_dir):
        os.makedirs(json_save_dir)
    all_data = {}
    all_account_set = set()
    for year in years:
        params = {
            "crtfc_key": DART_KEY,
            "corp_code": corp_code,
            "bsns_year": year,
            "reprt_code": dart_reprt_code,
            "fs_div": "CFS"
        }
        fname = os.path.join(json_save_dir, f"{stock_code}_{year}_ALL.json")
        try:
            resp = requests.get("https://opendart.fss.or.kr/api/fnlttSinglAcnt.json", params=params, timeout=6)
            data = resp.json()
            with open(fname, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            if data.get("status") == "013":
                log(f"   - {stock_code} {year}: 데이터 없음")
                continue
            if "list" in data:
                for item in data["list"]:
                    k = (year, item["account_nm"])
                    v = item["thstrm_amount"]
                    all_data[k] = v
                    all_account_set.add((year, item["account_nm"]))
                log(f"   - {stock_code} {year}: 계정 {len(data['list'])}개")
        except Exception as e:
            log(f"   - {stock_code} {year} DART 오류: {e}")
    return all_data, all_account_set

def main():
    creds = ServiceAccountCredentials.from_json_keyfile_name(CREDS_FILE, SCOPES)
    client = gspread.authorize(creds)
    df, mcap_map = read_ohlcv_by_sheets(client)
    code2name = {}
    indi_rows = []
    log("[3/5] 기술적지표 계산")
    for code, df_group in df.groupby('종목코드'):
        code2name[code] = df_group['종목명'].iloc[-1] if '종목명' in df_group else code
    code_ranked = [code for code, _ in sorted(mcap_map.items(), key=lambda x: -x[1])][:200]
    log("[4/5] DART 전체계정 연도별 자동수집 및 JSON 저장")
    dart_code_map = get_dart_corp_code_map()
    all_possible_cols = set()
    rows_data = []
    for i, code in enumerate(code_ranked):
        group = df[df['종목코드'] == code]
        if group.empty:
            continue
        indi = calc_indicators_for_group(group)
        # [종목코드, 종목명, ...] 순서로 row 생성 (여기 수정)
        row = [code, code2name.get(code, code)] + [indi.get(k, 0) for k in indicator_names]
        corp_code = dart_code_map.get(code, "")
        dart_data = {}
        acc_set = set()
        log(f"\n---- [{i+1}/{len(code_ranked)}] {code} ({row[1]}) ----")
        if corp_code:
            dart_data, acc_set = get_dart_all_financials(corp_code, code, dart_years)
            all_possible_cols.update(acc_set)
        else:
            log(f"   - DART 기업코드 없음, 재무데이터 없음")
        rows_data.append((row, dart_data))
    all_possible_cols = sorted(list(all_possible_cols), key=lambda x: (x[0], x[1]))
    # [종목코드, 종목명, ...] 순서로 열 생성 (여기 수정)
    stat_cols = ['종목코드', '종목명'] + indicator_names + [f"{y}_{a}" for y, a in all_possible_cols]
    log(f"   > 전체 재무지표 열 {len(stat_cols)-2-len(indicator_names)}개 생성")
    safe_rows = []
    for row, dart_data in rows_data:
        dart_vals = []
        for y, a in all_possible_cols:
            dart_vals.append(dart_data.get((y, a), ""))
        full_row = row + dart_vals
        safe_row = []
        for v in full_row:
            if isinstance(v, (np.integer, np.int64, np.int32)):
                safe_row.append(int(v))
            elif isinstance(v, (np.floating, np.float64, np.float32)):
                safe_row.append(float(v))
            else:
                safe_row.append(v)
        safe_rows.append(safe_row)
    log("[5/5] 구글시트 통계데이터 시트에 저장")
    spreadsheet = client.open_by_url(SPREADSHEET_URL)
    stat_sheet = None
    for ws in spreadsheet.worksheets():
        if ws.title == "통계데이터":
            stat_sheet = ws
            break
    if stat_sheet is None:
        stat_sheet = spreadsheet.add_worksheet(title="통계데이터", rows="1000", cols=str(len(stat_cols)))
    stat_sheet.clear()
    stat_sheet.update([stat_cols] + safe_rows)
    log("✅ 모든 데이터 저장 및 JSON 백업, 과정 종료!")

if __name__ == '__main__':
    main()
