"""Bağlantı teşhisi: hangi veri kaynağı çalışıyor, hangisi çalışmıyor? (gizli bilgi yazdırmaz)
Çalıştırma: teshis.bat (veya .venv\\Scripts\\python teshis.py)"""
import os
import platform
import sys
import time

ok_all = True


def check(name, fn):
    global ok_all
    t0 = time.time()
    try:
        info = fn()
        print(f"✅ {name}: {info} ({time.time() - t0:.1f} sn)")
    except Exception as e:
        ok_all = False
        print(f"❌ {name}: {type(e).__name__}: {str(e)[:160]}")


print(f"Python {platform.python_version()} · {platform.system()} {platform.release()}")
try:
    import yfinance
    print(f"yfinance sürümü: {yfinance.__version__}")
except Exception as e:
    print(f"❌ yfinance yüklenemedi: {e}")

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass
tok, owner = os.environ.get("TELEGRAM_TOKEN", "").strip(), os.environ.get("TELEGRAM_OWNER_ID", "").strip()
print(f".env: TELEGRAM_TOKEN {'var' if tok else 'YOK'} · TELEGRAM_OWNER_ID "
      f"{'sayı ✅' if owner.isdigit() else ('YOK' if not owner else 'SAYI DEĞİL ❌')}")
print()


def yf_hist(sym):
    import yfinance as yf
    df = yf.Ticker(sym).history(period="5d", interval="1d")
    if df.empty:
        raise LookupError("boş veri (Yahoo engelliyor olabilir)")
    return f"son kapanış {float(df['Close'].iloc[-1]):,.2f}"


def chart(sym):
    from data import yahoo_chart
    c = yahoo_chart(sym, "1d", "5d")
    if not c["c"]:
        raise LookupError("boş veri")
    return f"son kapanış {c['c'][-1]:,.2f}"


def binance():
    from data import MarketData
    return f"BTC {MarketData().price('crypto', 'BTCUSDT'):,.0f}$"


def telegram():
    import requests
    r = requests.get("https://api.telegram.org", timeout=10)
    return f"erişilebilir (HTTP {r.status_code})"


check("yfinance · BIST 100", lambda: yf_hist("XU100.IS"))
check("yfinance · Dolar/TL", lambda: yf_hist("USDTRY=X"))
check("Yahoo doğrudan (yedek yol) · BIST 100", lambda: chart("XU100.IS"))
check("Yahoo doğrudan (yedek yol) · THYAO", lambda: chart("THYAO.IS"))
check("Binance · kripto", binance)
check("Telegram sunucusu", telegram)
check("Botun kendi veri katmanı · BIST 100", lambda: __import__("data").MarketData().price("bist", "XU100.IS"))
print()
print("Hepsi tamam ✅" if ok_all else "Yukarıdaki ❌ satırlarının ekran görüntüsünü Claude'a gönder.")
