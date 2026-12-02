import yfinance as yf, pandas as pd
print("yfinance", yf.__version__)
for t in ["NVDA", "SAP.DE", "SHEL.L"]:
    tk = yf.Ticker(t)
    for name, fn in [("inc", lambda: tk.get_income_stmt(pretty=False)), ("inc_pretty", lambda: tk.income_stmt), ("bal", lambda: tk.get_balance_sheet(pretty=False))]:
        try:
            df = fn()
            print(t, name, df.shape, list(df.columns.astype(str))[:5])
            print("   ", sorted(map(str, df.index))[:120])
            for k in ("DilutedEPS", "BasicEPS", "Diluted EPS", "DilutedAverageShares", "Diluted Average Shares", "OrdinarySharesNumber", "ShareIssued"):
                if k in df.index: print("   ", k, df.loc[k].to_dict())
        except Exception as e:
            print(t, name, "ERR", repr(e)[:200])
