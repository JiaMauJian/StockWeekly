import csv
import sqlite3
from datetime import datetime
from collections import defaultdict
import sys

def export_weekly_data():
    csv_update_file = "檔案更新資訊.csv"
    db_path = "stock.db"
    output_csv = "周線.csv"

    # 讀 CSV 取得股號
    stock_ids = []
    with open(csv_update_file, "r", encoding="big5hkscs") as f:
        reader = csv.DictReader(f)
        for row in reader:
            stock_ids.append(row["股號"])

    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    try:
        with open(output_csv, "w", encoding="utf-8", newline="\n") as f:
            writer = csv.writer(f)

            # 第一列：匯出時間
            writer.writerow([datetime.now().strftime("%Y-%m-%d %H:%M:%S")])
            # 第二列：欄位名稱
            writer.writerow(["Date", "Open", "High", "Low", "Close", "Volume"])

            total = len(stock_ids)
            placeholders = ",".join(["?"] * total)

            cursor.execute(f"""
                SELECT stock_id, date, open, max, min, close, trading_volume
                FROM stock_weekly
                WHERE stock_id IN ({placeholders})
                ORDER BY stock_id, date DESC
            """, stock_ids)

            rows = cursor.fetchall()

            data_dict = defaultdict(list)
            for stock_id, date_str, open_, high, low, close, volume in rows:
                data_dict[stock_id].append((date_str, open_, high, low, close, volume))

            for idx, sid in enumerate(stock_ids, 1):
                writer.writerow([f"@{sid}"])

                data_lines = []
                stock_rows = data_dict.get(sid, [])

                for date_str, open_, high, low, close, volume in stock_rows[:146]:
                    date_fmt = datetime.strptime(date_str, "%Y-%m-%d").strftime("%Y%m%d")
                    data_lines.append([
                        date_fmt,
                        f"{open_:.6f}",
                        f"{high:.6f}",
                        f"{low:.6f}",
                        f"{close:.6f}",
                        volume
                    ])

                while len(data_lines) < 146:
                    data_lines.append(["", "", "", "", "", ""])

                writer.writerows(data_lines)

    except PermissionError:
        print(f"錯誤：無法建立或寫入 {output_csv}，請先確認檔案是否已經被打開（例如 Excel）。")
        input("請按 Enter 鍵結束程式...")
