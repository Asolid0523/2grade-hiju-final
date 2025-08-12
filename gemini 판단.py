import gspread
from oauth2client.service_account import ServiceAccountCredentials
import pandas as pd
import time
import re
import json
from datetime import datetime
import google.generativeai as genai

# ========== [설정] ==========
SHEET_URL = 'https://docs.google.com/spreadsheets/d/1TNXyz5QbxY4rvrw-MxiryqqvwtrvabI2lS_QFp5xEpU/edit?usp=sharing'
JSON_KEY_PATH = 'C:\\Users\\oh200\\anaconda3\\envs\\hiju\\dirlqnswhxk-5f085d7fd949.json'
GEMINI_API_KEY = "AIzaSyCtMUR8Ykq3V3MX2BBqPtL88Zf5rSjZYFw"
NEWS_DB_SHEET = '데이터베이스'
ORDER_SHEET = '명령'
GEMINI_MODEL_NAME = 'gemini-2.5-flash'

SCOPES = ['https://www.googleapis.com/auth/spreadsheets', 'https://www.googleapis.com/auth/drive']
creds = ServiceAccountCredentials.from_json_keyfile_name(JSON_KEY_PATH, SCOPES)
gc = gspread.authorize(creds)
sh = gc.open_by_url(SHEET_URL)
genai.configure(api_key=GEMINI_API_KEY)
model = genai.GenerativeModel(GEMINI_MODEL_NAME)

def log(msg):
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}")

def abs_price(v):
    try:
        v = float(str(v).replace(",", ""))
        return abs(v)
    except (ValueError, TypeError):
        return v

def to_code6(code):
    """모든 종목코드를 6자리 문자열로 보정"""
    try:
        return str(int(str(code))).zfill(6)
    except Exception:
        return str(code).zfill(6)

def get_sheet_df(sheet_title, abs_cols=None):
    try:
        ws = sh.worksheet(sheet_title)
        data = ws.get_all_values()
        if not data: return pd.DataFrame()
        df = pd.DataFrame(data[1:], columns=data[0])
        # 종목코드 6자리화
        if '종목코드' in df.columns:
            df['종목코드'] = df['종목코드'].apply(to_code6)
        if abs_cols:
            for col in abs_cols:
                if col in df.columns:
                    df[col] = df[col].apply(abs_price)
        return df
    except gspread.exceptions.WorksheetNotFound:
        log(f"'{sheet_title}' 시트를 찾을 수 없습니다.")
        return pd.DataFrame()

def safe_json_parse(s):
    if not isinstance(s, str):
        return None
    match = re.search(r'```json\s*([\s\S]+?)\s*```', s)
    if match:
        s = match.group(1)
    s = s.strip()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        pass
    s_fixed = re.sub(r'([{\[,])\s*\'', r'\1"', s)
    s_fixed = re.sub(r'\'\s*:', '":', s_fixed)
    s_fixed = re.sub(r':\s*\'', ': "', s_fixed)
    s_fixed = re.sub(r'\'\s*([,\}\]])', r'"\1', s_fixed)
    s_fixed = s_fixed.replace("'", '"')
    try:
        return json.loads(s_fixed)
    except json.JSONDecodeError:
        log(f"⚠️ JSON 파싱 최종 실패. 원본 텍스트: {s[:200]}")
        return None

def news_summary_batch_prompt(news_dict):
    prompt = (
        "너는 금융 데이터 분석가야. 아래는 여러 종목의 뉴스 기사 목록이야.\n"
        "각 종목별로 모든 뉴스를 종합해서 핵심 이슈를 1~3 문장으로 요약하고, 그에 기반한 투자판단('매수', '매도', '관망')을 제시해줘.\n"
        "반드시 아래 '응답형식'을 준수해서 Markdown JSON 코드 블록으로 응답해줘. 다른 설명은 절대 추가하지 마.\n\n"
        f"## 뉴스 목록:\n{json.dumps(news_dict, ensure_ascii=False)}\n\n"
        "## 응답 형식:\n"
        "```json\n"
        "{'005930': {'요약':'...', '판단':'매수'}, '000660': {'요약':'...', '판단':'관망'}}\n"
        "```"
    )
    return prompt

def stat_date_summary_batch_prompt(stat_block_dict, date_block_dict):
    prompt = (
        "너는 금융 데이터 분석가야. 아래는 여러 종목의 기술적 지표와 최근 15일치 일별 시세 데이터야.\n"
        "각 종목별로 데이터를 종합해서 최근 주가 추세, 거래량, 기술적 신호를 분석하고 투자판단('매수', '매도', '관망')을 제시해줘.\n"
        "반드시 아래 '응답형식'을 준수해서 Markdown JSON 코드 블록으로 응답해줘. 다른 설명은 절대 추가하지 마.\n\n"
        f"## 기술적 지표:\n{json.dumps(stat_block_dict, ensure_ascii=False)}\n\n"
        f"## 일별 시세 데이터:\n{json.dumps(date_block_dict, ensure_ascii=False)}\n\n"
        "## 응답 형식:\n"
        "```json\n"
        "{'005930': {'요약':'...', '판단':'매수'}, '000660': {'요약':'...', '판단':'관망'}}\n"
        "```"
    )
    return prompt

def gemini_judge(prompt, max_retry=5):
    for attempt in range(max_retry):
        try:
            response = model.generate_content(prompt)
            return safe_json_parse(response.text)
        except Exception as e:
            error_str = str(e).lower()
            if "429" in error_str and "resource_exhausted" in error_str:
                wait_time = (attempt + 1) * 60
                log(f"Gemini 쿼터 초과! {wait_time}초 대기 후 재시도... ({attempt + 1}/{max_retry})")
                time.sleep(wait_time)
                continue
            else:
                log(f"❗Gemini API 호출 중 예상치 못한 오류 발생: {e}")
                return None
    log("🚨 최대 재시도 횟수 초과. API 호출 실패.")
    return None

def get_news_chunks(news_list, chunk_size=50):
    return [news_list[i:i+chunk_size] for i in range(0, min(len(news_list), 100), chunk_size)]

def calc_buy_score(news1, news2, tech):
    score = 0.0
    for v in [news1, news2, tech]:
        if v == "매수":
            score += 1.0
        elif v == "관망":
            score += 0.5
    return score

def main():
    log("=== 파이프라인 시작 ===")
    all_sheet_titles = [ws.title for ws in sh.worksheets()]
    date_sheets = []
    for title in all_sheet_titles:
        try:
            datetime.strptime(title, "%Y-%m-%d")
            date_sheets.append(title)
        except ValueError:
            continue
    if not date_sheets:
        log("오류: 날짜 형식(YYYY-MM-DD)의 시트가 하나도 없습니다. 파이프라인을 종료합니다.")
        return
    date_sheets = sorted(date_sheets, reverse=True)
    today = date_sheets[0]

    log("▶ 주요 데이터 시트 로딩 중...")
    news_df = get_sheet_df('뉴스크롤링')
    stat_df = get_sheet_df('통계데이터')
    base_df = get_sheet_df(today, abs_cols=['현재가', '시가', '고가', '저가'])

    if base_df.empty:
        log(f"오류: 오늘 날짜({today}) 시트가 비어있습니다. 파이프라인을 종료합니다.")
        return

    codes = [to_code6(code) for code in base_df['종목코드']]
    names = list(base_df['종목명'])

    for sheet_name in [NEWS_DB_SHEET, ORDER_SHEET]:
        try:
            ws = sh.worksheet(sheet_name)
            ws.clear()
            log(f"'{sheet_name}' 시트를 초기화했습니다.")
        except gspread.exceptions.WorksheetNotFound:
            sh.add_worksheet(title=sheet_name, rows="1000", cols="100")
            log(f"'{sheet_name}' 시트를 새로 생성했습니다.")

    db_ws = sh.worksheet(NEWS_DB_SHEET)
    order_ws = sh.worksheet(ORDER_SHEET)

    db_header = ["종목코드", "종목명",
                 "뉴스요약1", "뉴스판단1",
                 "뉴스요약2", "뉴스판단2",
                 "기술적분석요약", "기술적분석판단", "추천도(매수만)"]
    all_db_rows = []
    result_dict = {'매수': [], '매도': [], '관망': []}

    batch_size = 10
    idx = 0

    while idx < len(codes):
        batch_codes = codes[idx:idx + batch_size]
        batch_names = names[idx:idx + batch_size]
        print(f"\n{'='*30}\n[배치] {idx+1}~{idx+len(batch_codes)} 종목 처리 중...\n{'='*30}")

        news_dict1 = {}
        news_dict2 = {}
        for code, name in zip(batch_codes, batch_names):
            news_list = []
            if code in news_df['종목코드'].values:
                rows = news_df[news_df['종목코드'] == code]
                for _, row in rows.iterrows():
                    for c in news_df.columns:
                        if c.startswith('뉴스') and row[c].strip():
                            news_list.append(row[c])
                    if len(news_list) >= 100:
                        news_list = news_list[:100]
                        break
            news_chunks = get_news_chunks(news_list, 50)
            news_dict1[code] = news_chunks[0] if len(news_chunks) > 0 else []
            news_dict2[code] = news_chunks[1] if len(news_chunks) > 1 else []

        print(f"[뉴스1] {list(news_dict1.keys())}")
        prompt1 = news_summary_batch_prompt(news_dict1)
        news_results1 = gemini_judge(prompt1) or {}
        print("[뉴스1] Gemini 결과:", news_results1)
        time.sleep(120)

        print(f"[뉴스2] {list(news_dict2.keys())}")
        prompt2 = news_summary_batch_prompt(news_dict2)
        news_results2 = gemini_judge(prompt2) or {}
        print("[뉴스2] Gemini 결과:", news_results2)
        time.sleep(120)

        print("[기술분석] 15일치 데이터 캐싱중 ...")
        date_cache = {s: get_sheet_df(s, abs_cols=['현재가', '시가', '고가', '저가']) for s in date_sheets[:15]}
        stat_block_dict = {}
        date_block_dict = {}
        for code, name in zip(batch_codes, batch_names):
            stat_rows = stat_df[(stat_df['종목명'] == name) | (stat_df['종목코드'] == code)]
            stat_block_dict[code] = stat_rows.iloc[0].to_dict() if not stat_rows.empty else {}
            date_block = [
                row.to_dict()
                for s in date_sheets[:15]
                if s in date_cache and not date_cache[s].empty
                for _, row in date_cache[s][date_cache[s]['종목코드'] == code].iterrows()
            ]
            date_block_dict[code] = date_block

        prompt_stat = stat_date_summary_batch_prompt(stat_block_dict, date_block_dict)
        stat_batch_result = gemini_judge(prompt_stat) or {}
        print("[기술분석] Gemini 결과:", stat_batch_result)
        time.sleep(120)

        print("[저장] 종목별 결과 정리 중 ...")
        for code, name in zip(batch_codes, batch_names):
            nres1 = news_results1.get(code, {})
            nres2 = news_results2.get(code, {})
            sres = stat_batch_result.get(code, {})

            news1 = nres1.get('판단', '관망')
            news2 = nres2.get('판단', '관망')
            tech  = sres.get('판단', '관망')

            score = calc_buy_score(news1, news2, tech) if any(x == '매수' for x in [news1, news2, tech]) else 0.0

            db_row = [
                code, name,
                nres1.get('요약', '판단 불가'), news1,
                nres2.get('요약', '판단 불가'), news2,
                sres.get('요약', '판단 불가'), tech,
                score if score > 0 else ""
            ]
            all_db_rows.append(db_row)

            # 최종 판단: 매도 > 매수 > 관망 우선
            news_judgements = [news1, news2]
            if '매도' in news_judgements:
                news_judge_final = '매도'
            elif any(j == '매수' for j in news_judgements):
                news_judge_final = '매수'
            else:
                news_judge_final = '관망'
            stat_judge = tech
            if news_judge_final == "매수" or stat_judge == "매수":
                final_decision = "매수"
            elif news_judge_final == "매도" or stat_judge == "매도":
                final_decision = "매도"
            else:
                final_decision = "관망"

            result_dict[final_decision].append({
                "종목코드": code, "종목명": name, "추천도": score
            })

        print(f"[완료] 배치 저장 및 분류 완료! (매수:{len(result_dict['매수'])}, 매도:{len(result_dict['매도'])}, 관망:{len(result_dict['관망'])})")
        idx += batch_size
        print("[배치 종료] 다음 배치까지 120초 대기...\n")
        time.sleep(120)

    print("[DB 시트 저장] ...")
    db_ws.update([db_header] + all_db_rows, value_input_option='USER_ENTERED')
    print("[DB 시트] 저장 완료.")

    # 매수 추천도 순 정렬 (내림차순, 동점시 종목명/코드 오름차순)
    buy_sorted = sorted(result_dict['매수'], key=lambda x: (-x['추천도'], x['종목명'], str(x['종목코드'])))
    sell_sorted = sorted(result_dict['매도'], key=lambda x: (x['종목명'], str(x['종목코드'])))
    wait_sorted = sorted(result_dict['관망'], key=lambda x: (x['종목명'], str(x['종목코드'])))

    # 명령시트(가로구조): 매수, 매도, 관망 영역 나란히 저장
    maxlen = max(len(buy_sorted), len(sell_sorted), len(wait_sorted))
    order_header = ["[매수]코드", "[매수]명", "[추천도]", "[매도]코드", "[매도]명", "[관망]코드", "[관망]명"]
    order_rows = [order_header]
    for i in range(maxlen):
        row = []
        # 매수
        if i < len(buy_sorted):
            row += [to_code6(buy_sorted[i]['종목코드']), buy_sorted[i]['종목명'], buy_sorted[i]['추천도']]
        else:
            row += ["", "", ""]
        # 매도
        if i < len(sell_sorted):
            row += [to_code6(sell_sorted[i]['종목코드']), sell_sorted[i]['종목명']]
        else:
            row += ["", ""]
        # 관망
        if i < len(wait_sorted):
            row += [to_code6(wait_sorted[i]['종목코드']), wait_sorted[i]['종목명']]
        else:
            row += ["", ""]
        order_rows.append(row)

    print("[명령 시트 저장] ...")
    order_ws.update(order_rows, value_input_option='USER_ENTERED')
    print("[명령 시트] 저장 완료.")

    print("\n===== 분석/추천 요약 =====")
    print(f"매수 추천 종목수: {len(buy_sorted)}")
    print("상위 10개 매수 종목 (추천도순):")
    for idx, item in enumerate(buy_sorted[:10], 1):
        print(f"{idx}. {item['종목명']}({to_code6(item['종목코드'])}) - 추천도: {item['추천도']}")
    print(f"매도 종목수: {len(sell_sorted)} / 관망 종목수: {len(wait_sorted)}")
    print("\n시트 저장이 모두 완료되었습니다. 결과를 확인하세요!")

if __name__ == "__main__":
    main()
