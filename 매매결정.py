import gspread
from oauth2client.service_account import ServiceAccountCredentials
from pykiwoom.kiwoom import *
from PyQt5.QtWidgets import QApplication
import time
import datetime

# ====== [구글 시트 연결] ======
SHEET_URL = "https://docs.google.com/spreadsheets/d/1TNXyz5QbxY4rvrw-MxiryqqvwtrvabI2lS_QFp5xEpU/edit"
JSON_KEY_PATH = "C:\\Users\\oh200\\anaconda3\\envs\\hiju\\dirlqnswhxk-5f085d7fd949.json"

scope = [
    'https://spreadsheets.google.com/feeds',
    'https://www.googleapis.com/auth/spreadsheets',
    'https://www.googleapis.com/auth/drive.file',
    'https://www.googleapis.com/auth/drive'
]
creds = ServiceAccountCredentials.from_json_keyfile_name(JSON_KEY_PATH, scope)
client = gspread.authorize(creds)
spreadsheet = client.open_by_url(SHEET_URL)

# 수수료/세금 기준값 (2024, 키움 현행 기준)
COMMISSION = 0.00015    # 위탁수수료 0.015% (0.00015)
TAX = 0.0023            # 거래세 0.23% (0.0023, 코스피/코스닥 공통)

def get_sheet_by_title(title, cols=12):
    for ws in spreadsheet.worksheets():
        if ws.title == title:
            return ws
    return spreadsheet.add_worksheet(title=title, rows="1000", cols=str(cols))

def get_deposit(kiwoom, acc_no, passwd):
    try:
        df = kiwoom.block_request(
            "opw00001",
            계좌번호=acc_no,
            비밀번호=passwd,
            비밀번호입력매체구분="00",
            조회구분=2,
            output="예수금상세현황",
            next=0
        )
        if len(df) > 0 and "예수금" in df.columns:
            val = int(str(df["예수금"].iloc[0]).replace(",", ""))
            print(f"[예수금] {val}")
            return val
        else:
            print("[예수금] 조회결과 없음")
            return 0
    except Exception as e:
        print(f"[예수금] 조회 실패: {e}")
        return 0

def calc_profit(buy_price, eval_amt, qty):
    """순수 수익률(%) 계산"""
    try:
        total_buy = buy_price * qty
        if total_buy == 0:
            return 0.0
        profit = (eval_amt - total_buy) / total_buy * 100
        return round(profit, 2)
    except:
        return 0.0

def calc_profit_after_tax(buy_price, eval_amt, qty):
    """실제 매도시 세금/수수료까지 반영한 수익률(%)"""
    try:
        total_buy = buy_price * qty
        gross_profit = eval_amt - total_buy
        sell_amount = eval_amt
        # 실제 세금/수수료: 매도 기준(매수수수료는 생략, 매도만 계산)
        comm = int(sell_amount * COMMISSION)
        tax = int(sell_amount * TAX)
        net_profit = eval_amt - comm - tax - total_buy
        if total_buy == 0:
            return 0.0
        profit_rate = net_profit / total_buy * 100
        return round(profit_rate, 2)
    except:
        return 0.0

def update_account_sheet(kiwoom, acc_no, passwd, account_ws):
    print("\n[통장정보 시트 업데이트 시작]")
    account_ws.clear()
    cash = get_deposit(kiwoom, acc_no, passwd)
    stocks = []
    try:
        stocks = kiwoom.GetHoldings() if hasattr(kiwoom, "GetHoldings") else []
        print(f"[보유종목 조회] {stocks}")
    except Exception as e:
        print(f"[보유주식 정보 조회 오류: {e}]")
    total_eval = 0
    for stock in stocks:
        try:
            eval_amt = int(str(stock.get('평가금액', 0)).replace(",", ""))
        except Exception:
            eval_amt = 0
        total_eval += eval_amt

    # 2줄: 계좌요약/헤더
    account_ws.append_row(["계좌번호", acc_no, "예수금", cash, "총평가금액", total_eval, "총보유종목", len(stocks)])
    account_ws.append_row(['종목코드', '종목명', '보유수량', '매입가', '평가금액', '순수수익률(%)', '실제수익률(%)'])

    for stock in stocks:
        try:
            qty = int(str(stock.get('보유수량', 0)).replace(",", "")) if stock.get('보유수량', 0) else 0
        except Exception:
            qty = 0
        try:
            price = int(str(stock.get('매입가', 0)).replace(",", "")) if stock.get('매입가', 0) else 0
        except Exception:
            price = 0
        try:
            eval_amt = int(str(stock.get('평가금액', 0)).replace(",", "")) if stock.get('평가금액', 0) else 0
        except Exception:
            eval_amt = 0
        profit_rate = calc_profit(price, eval_amt, qty)
        real_rate = calc_profit_after_tax(price, eval_amt, qty)
        account_ws.append_row([
            stock.get('종목코드', ''), stock.get('종목명', ''), qty, price, eval_amt,
            profit_rate, real_rate
        ])
        print(f"[보유종목] {stock.get('종목코드', '')} {stock.get('종목명', '')} {qty}주 @ {price}원 ({eval_amt}) {profit_rate}% {real_rate}%")
    print(f"[통장정보 업데이트 완료] 계좌={acc_no}, 예수금={cash}, 보유종목={len(stocks)}, 평가금액={total_eval}")

def safe_append_rows(ws, rows, sleep_sec=1.5, retry=2):
    for i in range(retry):
        try:
            ws.append_rows(rows)
            time.sleep(sleep_sec)
            return True
        except Exception as e:
            print(f"[ERROR] 시트쓰기({i+1}/{retry}) 실패: {e}")
            time.sleep(2)
    print("[ERROR] 시트쓰기 최종실패: 로그 drop")
    return False

def auto_sell_if_needed(account_ws, today_ws, kiwoom, acc_no, trade_ws):
    print("\n[자동 손절/익절 체크]")
    stocks = account_ws.get_all_values()[2:]
    today_data = today_ws.get_all_records()
    cur_price_dict = {
        str(row['종목코드']): abs(int(str(row['현재가']).replace(",", "")))
        for row in today_data if row.get('현재가')
    }
    batch_log = []
    for row in stocks:
        # 헤더/비어있는 행 스킵
        if not row or row[2] == '보유수량' or not str(row[2]).replace(",", "").isdigit():
            continue
        code, name, qty, buy_price, eval_amt, *_ = row + [0]*2
        qty = int(str(qty).replace(",", ""))
        buy_price = int(str(buy_price).replace(",", ""))
        if code not in cur_price_dict or qty == 0 or buy_price == 0: continue
        now_price = cur_price_dict[code]
        rate = (now_price - buy_price) / buy_price * 100
        print(f"[익절/손절체크] {code} {name} 매입가:{buy_price} 현재가:{now_price} 수익률:{rate:.2f}%")
        if rate >= 5.0 or rate <= -3.0:
            try:
                ret = kiwoom.SendOrder("매도", "0101", acc_no, 2, code, qty, 0, "03", "")
                result = "익절매도" if rate >= 5.0 else "손절매도"
                log = f"{result} {qty}주, 매입가:{buy_price}, 현재가:{now_price}, 수익률:{rate:.2f}%"
                if ret == -300 or (isinstance(ret, int) and ret < 0):
                    log += f" [주문실패:{ret}]"
                    result = "주문실패"
            except Exception as e:
                result = "매도실패"
                log = str(e)
                print(f"[매도실패] {code} {e}")
                ret = ""
            now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            batch_log.append([now, code, name, "매도", result, ret, log])
    if batch_log:
        safe_append_rows(trade_ws, batch_log)

def execute_commands(kiwoom, acc_no, command_ws, trade_ws, account_ws, today_ws):
    print("\n[명령 시트 자동매매 실행]")
    holdings = {}
    account_values = account_ws.get_all_values()[2:]
    for row in account_values:
        if not row or row[2] == '보유수량' or not str(row[2]).replace(",", "").isdigit():
            continue
        try:
            qty = int(str(row[2]).replace(",", "")) if row[2] else 0
        except Exception:
            qty = 0
        holdings[row[0]] = qty
    print(f"[보유현황] {holdings}")
    cash_row = account_ws.get_all_values()[0]
    try:
        cash = int(str(cash_row[3]).replace(",", "")) if len(cash_row) > 3 and str(cash_row[3]).isdigit() else 0
    except Exception:
        cash = 0

    commands = command_ws.get_all_values()[1:]
    today_data = today_ws.get_all_records()
    price_dict = {
        str(row['종목코드']): abs(int(str(row['현재가']).replace(",", "")))
        for row in today_data if row.get('현재가')
    }
    print(f"[오늘시트 현재가] {price_dict}")

    batch_log = []
    for row in commands:
        row = (row + [""] * 7)[:7]
        buy_code, buy_name, rating, sell_code, sell_name, watch_code, watch_name = row
        try:
            rating_f = float(rating)
        except Exception:
            rating_f = 0.0
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # ---- [매수] ----
        if rating_f >= 2 and buy_code and buy_code in price_dict:
            price = price_dict[buy_code]
            buy_qty = max(1, int(cash * 0.1) // price)
            if buy_qty <= 0: continue
            print(f"[매수판단] {buy_code} {buy_name} 추천도:{rating_f} 현재가:{price} 매수수량:{buy_qty}")
            try:
                ret = kiwoom.SendOrder("매수", "0101", acc_no, 1, buy_code, buy_qty, price, "03", "")
                order_no = str(ret)
                result = "성공"
                log = f"매수 {buy_qty}주, 단가 {price}, 주문번호:{order_no}"
                if ret == -300 or (isinstance(ret, int) and ret < 0):
                    result = "주문실패"
                    log += f" [주문실패:{ret}]"
            except Exception as e:
                order_no = ""
                result = "오류"
                log = f"매수오류:{e}"
                print(f"[매수오류] {buy_code} {buy_name} {e}")
            batch_log.append([now, buy_code, buy_name, "매수", result, order_no, log])

        # ---- [매도] ----
        if sell_code and sell_code in holdings and holdings[sell_code] > 0 and sell_code in price_dict:
            sell_qty = holdings[sell_code]
            price = price_dict[sell_code]
            print(f"[매도판단] {sell_code} {sell_name} 현재가:{price} 매도수량:{sell_qty}")
            try:
                ret = kiwoom.SendOrder("매도", "0101", acc_no, 2, sell_code, sell_qty, price, "03", "")
                order_no = str(ret)
                result = "성공"
                log = f"매도 {sell_qty}주, 단가 {price}, 주문번호:{order_no}"
                if ret == -300 or (isinstance(ret, int) and ret < 0):
                    result = "주문실패"
                    log += f" [주문실패:{ret}]"
            except Exception as e:
                order_no = ""
                result = "오류"
                log = f"매도오류:{e}"
                print(f"[매도오류] {sell_code} {sell_name} {e}")
            batch_log.append([now, sell_code, sell_name, "매도", result, order_no, log])
    if batch_log:
        safe_append_rows(trade_ws, batch_log)

def main_trade_loop():
    app = QApplication([])
    kiwoom = Kiwoom()
    kiwoom.CommConnect(block=True)
    print("[키움 API 로그인 완료]")
    acc_nos = kiwoom.GetLoginInfo("ACCNO")
    acc_no = acc_nos[0] if isinstance(acc_nos, list) else acc_nos.split(';')[0]
    passwd = "0000"  # 본인 계좌 비번

    while True:
        now = datetime.datetime.now()
        today_sheet_name = now.strftime("%Y-%m-%d")
        command_ws = get_sheet_by_title("명령", cols=7)
        trade_ws = get_sheet_by_title("매매내역", cols=8)
        account_ws = get_sheet_by_title("통장정보", cols=8)
        today_ws = get_sheet_by_title(today_sheet_name, cols=8)

        print("\n========== NEW LOOP ==========")
        print(f"[{now.strftime('%Y-%m-%d %H:%M:%S')}] 자동매매 루프 시작")

        update_account_sheet(kiwoom, acc_no, passwd, account_ws)
        auto_sell_if_needed(account_ws, today_ws, kiwoom, acc_no, trade_ws)
        execute_commands(kiwoom, acc_no, command_ws, trade_ws, account_ws, today_ws)

        print(f"[{now.strftime('%Y-%m-%d %H:%M:%S')}] 루프 종료, 60초 대기")
        command_ws.clear()
        command_ws.append_row(['[매수]코드', '[매수]명', '[추천도]', '[매도]코드', '[매도]명', '[관망]코드', '[관망]명'])
        time.sleep(60)

if __name__ == "__main__":
    main_trade_loop()
