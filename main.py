# pyinstaller main.py --onefile --name weekly-price

# 讀取 token.txt
with open("token.txt", "r", encoding="utf-8") as f:
    line = f.read().strip()
token = line.split("=", 1)[1].strip()

# 這個功能為了要把FinMind資料傳成資料庫，理論上只會用一次，之後這個功能就用不到了
# from fetch_all_stock_weekly_by_stock import fetch_all_stock_weekly
# fetch_all_stock_weekly(token)

from fetch_missing_stock_data import fetch_missing_stock_data
fetch_missing_stock_data(token)

from update_weekly_data_from_last_date import update_weekly_data_from_last_date
update_weekly_data_from_last_date(token)

from stock_weekly_exporter import export_weekly_data
export_weekly_data()

print("結束 🎉")
input("請按 Enter 鍵結束程式...")