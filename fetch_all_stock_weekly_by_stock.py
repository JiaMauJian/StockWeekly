import re
import sqlite3
from FinMind.data import DataLoader
from datetime import datetime, timedelta


def split_dataframe(df, chunk_size=90):
    for start in range(0, len(df), chunk_size):
        yield df.iloc[start:start + chunk_size]


def get_monday(date_obj):
    # date_obj 是 datetime.date 或 datetime.datetime
    # isoweekday() 星期一=1 ~ 星期日=7
    delta_days = date_obj.isoweekday() - 1  # 減掉星期一的偏移
    monday = date_obj - timedelta(days=delta_days)
    return monday

def get_last_monday(date_obj=None):
    """回傳上週一日期（YYYY-MM-DD）"""
    if date_obj is None:
        date_obj = datetime.today()
    this_monday = date_obj - timedelta(days=date_obj.weekday())  # 本週一
    last_monday = this_monday - timedelta(days=7)               # 上週一
    return last_monday.strftime("%Y-%m-%d")

def fetch_all_stock_weekly(token, db_path='stock.db', default_start_date="2020-01-01"):
    # 登入 API
    api = DataLoader()
    api.login_by_token(api_token=token)

    # 資料庫連線
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # 建立資料表（若不存在）
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS stock_weekly (
        date TEXT,
        stock_id TEXT,
        open REAL,
        close REAL,
        max REAL,
        min REAL,
        trading_volume INTEGER,
        source TEXT DEFAULT 'official'
    )
    ''')

    # 設定 SQLite 效能參數
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA temp_store = MEMORY;")
    conn.execute("PRAGMA cache_size = 100000;")

    # 抓取股票清單
    df = api.taiwan_stock_info()
    df = df[df["stock_id"].apply(lambda x: bool(re.fullmatch(r"[1-9]\d{3}", x)))]
    df = df[df["date"] == df["date"].max()]
    df = df.drop_duplicates(subset=["stock_id"])
    df = df[df["type"].isin(["twse", "tpex"])]
    df = df.sort_values(by="stock_id")
    stock_ids = df["stock_id"].tolist()
    stock_ids.append("TAIEX")

    try:
        print("建立索引中...")
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_stock_weekly_stock_id_date ON stock_weekly(stock_id, date);')
        conn.commit()
        print("索引建立完成")

        # 一次查出所有 stock_id 的最新日期
        stock_id_dates = {}
        for stock_id in stock_ids:
            cursor.execute("SELECT MAX(date) FROM stock_weekly WHERE stock_id = ?", (stock_id,))
            result = cursor.fetchone()
            if result and result[0]:
                last_date = result[0]
            else:
                last_date = default_start_date
            stock_id_dates[stock_id] = last_date

        # FinMind周線日期都是周一
        end_date = get_last_monday()

        # 移除索引（避免影響 insert 效能）
        print("索引移除中...")
        cursor.execute('DROP INDEX IF EXISTS idx_stock_weekly_stock_id_date;')
        conn.commit()
        print("索引移除完成")

        # 開始逐檔處理
        for i, stock_id in enumerate(stock_ids):
            last_date = stock_id_dates[stock_id]

            if last_date >= end_date:
                print(f"[{i + 1}/{len(stock_ids)}] {stock_id} 資料已完整，略過")
                continue

            print(f"[{i + 1}/{len(stock_ids)}] 抓取 {stock_id} 資料中（從 {last_date}）...")

            try:
                df_weekly = api.taiwan_stock_weekly(
                    stock_id=stock_id,
                    start_date=last_date,
                    end_date=end_date
                )

                if df_weekly.empty:
                    print(f"  {stock_id} 無資料，略過")
                    continue

                # 取需要的欄位
                df_weekly = df_weekly[["date", "stock_id", "open", "close", "max", "min", "trading_volume"]]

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

                print(f"  已寫入 {len(df_weekly)} 筆")

            except Exception as e:
                print(f"  錯誤發生於 {stock_id}：{e}")
                input("請按 Enter 鍵結束程式...")
                continue

        # 重建索引
        print("建立索引中...")
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_stock_weekly_stock_id_date ON stock_weekly(stock_id, date);')
        conn.commit()
        print("索引建立完成")

        print("所有股票周資料抓取完畢！")
        conn.close()

    except KeyboardInterrupt:
        print("\n手動中斷，程式結束。已抓取的資料保留，可下次接續")
        input("請按 Enter 鍵結束程式...")
        conn.close()

    finally:
        conn.close()

