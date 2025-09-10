import sqlite3

import pandas as pd
import requests
from FinMind.data import DataLoader
from datetime import datetime, timedelta
from fetch_all_stock_weekly_by_stock import split_dataframe


def get_monday(date_obj):
    return date_obj - timedelta(days=date_obj.weekday())

import requests
import pandas as pd
from datetime import datetime


def get_latest_trading_date(token: str, today_str: str) -> str:
    """
    取得最近可用交易日
    - 如果今天是假日 → 回傳上一個交易日
    - 如果今天是交易日但盤中 (<14:00) → 回傳上一個交易日
    - 否則回傳今天

    Args:
        token (str): FinMind API Token
        today_str (str): 今天日期 (YYYY-MM-DD)

    Returns:
        str: 最近有效交易日 (YYYY-MM-DD)
    """
    # 下載交易日表
    url = "https://api.finmindtrade.com/api/v4/data"
    headers = {"Authorization": f"Bearer {token}"}
    parameter = {"dataset": "TaiwanStockTradingDate"}
    resp = requests.get(url, headers=headers, params=parameter)
    data = resp.json()
    df_trade_date = pd.DataFrame(data["data"])

    # 格式化
    df_trade_date["date"] = pd.to_datetime(df_trade_date["date"])
    today_dt = pd.to_datetime(today_str)

    # 找 <= 今天的交易日
    valid_dates = df_trade_date[df_trade_date["date"] <= today_dt]["date"]
    if valid_dates.empty:
        raise ValueError("查無可用交易日")

    # 先取今天或最近的交易日
    target_date = valid_dates.max()

    # 如果今天是交易日，但盤中 (<15:00) → 往前退一天
    now = datetime.now()
    if target_date == today_dt and now.hour < 15:
        prev_dates = valid_dates[valid_dates < today_dt]
        if not prev_dates.empty:
            print(f"今天 {today_str} 是交易日，但現在時間 {now.strftime('%H:%M')} 小於15:00，往前找交易日")
            target_date = prev_dates.max()

    return target_date.strftime("%Y-%m-%d")


def update_weekly_data_from_last_date(token: str, db_path: str = 'stock.db'):
    print("更新資料庫資料")

    # 初始化 API
    api = DataLoader()
    api.login_by_token(api_token=token)

    # 資料庫連線
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # SQLite 效能優化設定
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA temp_store = MEMORY;")
    conn.execute("PRAGMA cache_size = 100000;")

    today = datetime.today()
    today_str = today.strftime("%Y-%m-%d")
    monday_this_week = get_monday(today)
    monday_str = monday_this_week.strftime("%Y-%m-%d")

    try:
        # 查詢 TAIEX 最新官方週線日期
        cursor.execute("SELECT MAX(date) FROM stock_weekly WHERE stock_id='TAIEX' AND source='official'")
        last_date = cursor.fetchone()[0]
        print(f"資料庫最新官方週線日期：{last_date}")

        # 取得 DB 中最後日期的股票清單
        cursor.execute("SELECT DISTINCT stock_id FROM stock_weekly WHERE date=? AND source='official'", (last_date,))
        db_stock_ids = set(row[0] for row in cursor.fetchall())

        print("索引移除中...")
        cursor.execute('DROP INDEX IF EXISTS idx_stock_weekly_stock_id_date;')
        conn.commit()
        print("索引移除完成")

        # 1. 抓官方週線資料
        last_date_dt = datetime.strptime(last_date, "%Y-%m-%d")
        while last_date_dt + timedelta(days=7) <= today:
            next_week_dt = last_date_dt + timedelta(days=7)
            next_week_str = next_week_dt.strftime("%Y-%m-%d")

            # 抓取官方週線資料
            df_weekly = api.taiwan_stock_weekly(start_date=next_week_str)
            if df_weekly.empty:
                print(f"{next_week_str} 官方周線無資料")
                last_date_dt = next_week_dt
                continue

            # 對齊 schema
            df_weekly = df_weekly[["date", "stock_id", "open", "close", "max", "min", "trading_volume"]]
            df_weekly = df_weekly[df_weekly["stock_id"].isin(db_stock_ids)]
            df_weekly["source"] = "official"

            if df_weekly.empty:
                print(f"{next_week_str} 官方周線無資料（過濾後）")
                last_date_dt = next_week_dt
                continue

            # 批次寫入資料
            conn.execute("BEGIN")
            for chunk in split_dataframe(df_weekly, 300):
                chunk.to_sql(
                    'stock_weekly',
                    conn,
                    if_exists='append',
                    index=False,
                    method='multi'
                )
            conn.commit()
            print(f"{next_week_str} 官方週線寫入 {len(df_weekly)} 筆")
            last_date_dt = next_week_dt

        # 2. 臨時計算本週週線（僅在本週尚無官方週線時）
        cursor.execute("SELECT COUNT(*) FROM stock_weekly WHERE date=? AND source='official'", (monday_str,))
        official_count = cursor.fetchone()[0]
        if official_count > 0:
            print(f"本週 ({monday_str}) 已有官方週線，跳過臨時計算")
            cursor.execute("DELETE FROM stock_weekly WHERE source='temp'")
            conn.commit()
        else:
            target_str = get_latest_trading_date(token, today_str)
            choice = input(f"FinMind週線日期是周一但K線是週五資料，本週尚無官方週線，是否要抓取{monday_str}~{target_str}當臨時週線？ (y/n)：").strip().lower()
            if choice == "y":
                print(f"使用 {target_str} 日線計算臨時週線")

                # 計算目標週範圍 (週一到週五)
                target_week_start = monday_str
                target_week_end = target_str

                # 本週日期範圍
                week_dates = pd.date_range(start=target_week_start, end=target_week_end, freq='B')  # B = 工作日
                dfs = []

                # 分天抓取
                for day in week_dates:
                    day_str = day.strftime('%Y-%m-%d')
                    df_daily = api.taiwan_stock_daily(start_date=day_str)
                    if not df_daily.empty:
                        # 過濾只要的股票
                        df_daily = df_daily[df_daily["stock_id"].isin(db_stock_ids)]
                        dfs.append(df_daily)

                if dfs:
                    df_weekly_daily = pd.concat(dfs, ignore_index=True)

                    # 計算臨時週線
                    df_weekly_temp = (
                        df_weekly_daily.groupby("stock_id", as_index=False)
                        .agg(
                            date=("date", "max"),  # 週末日期
                            open=("open", "first"),  # 週首開盤
                            close=("close", "last"),  # 週末收盤
                            max=("max", "max"),  # 週內最高
                            min=("min", "min"),  # 週內最低
                            trading_volume=("Trading_Volume", "sum")  # 週內成交量加總
                        )
                    )
                    df_weekly_temp["source"] = "temp"

                    # 刪掉所有臨時週線
                    cursor.execute("DELETE FROM stock_weekly WHERE source='temp'")
                    conn.commit()

                    # 批次寫入新的臨時週線
                    conn.execute("BEGIN")
                    for chunk in split_dataframe(df_weekly_temp, 300):
                        chunk.to_sql(
                            'stock_weekly',
                            conn,
                            if_exists='append',
                            index=False,
                            method='multi'
                        )
                    conn.commit()
                    print(f"臨時週線寫入 {len(df_weekly_temp)} 筆")
                else:
                    print(f"{target_str} 日線資料為空，無法計算臨時週線")

        # 重建索引提高查詢效能
        print("建立索引中...")
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_stock_weekly_stock_id_date ON stock_weekly(stock_id, date);')
        conn.commit()
        print("索引建立完成")

    except Exception as e:
        print(f"錯誤發生：{e}")
        input("請按 Enter 鍵結束程式...")
    finally:
        conn.close()

