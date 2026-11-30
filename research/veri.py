"""Araştırma verisi: 77 BIST hissesi + XU100, günlük ve saatlik. Önbellek research/cache/ (git'e girmez).

Kullanım:
    python research/veri.py gunluk     # tüm geçmiş, günlük (bedelsiz düzeltmeli)
    python research/veri.py saatlik    # Yahoo'nun verdiği son ~730 gün, saatlik
Diğer scriptler load_daily() / load_hourly() ile okur; önbellek yoksa indirir.
"""
import os
import pickle
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from data import adjust_splits  # noqa: E402
from scanner import BIST_UNIVERSE  # noqa: E402

CACHE = ROOT / "research" / "cache"
INDEX = "XU100.IS"
# Kullanıcı kararı: 2026 Temmuz sonrası siyasi çöküş dönemi aşırı durum → testlere katılmaz.
END = os.environ.get("YATBOT_ARASTIRMA_SON", "2026-06-30")


def symbols():
    return [s if s.endswith(".IS") else s + ".IS" for s in BIST_UNIVERSE] if isinstance(BIST_UNIVERSE, list) \
        else [s + ".IS" for s in BIST_UNIVERSE.split()]


def _frame_to_dict(df, daily=True):
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    df = df[(df["Close"] > 0) & (df["High"] >= df["Low"])]
    idx = df.index
    c = {"t": [x.timestamp() for x in idx], "o": df["Open"].astype(float).tolist(),
         "h": df["High"].astype(float).tolist(), "l": df["Low"].astype(float).tolist(),
         "c": df["Close"].astype(float).tolist(), "v": df["Volume"].fillna(0).astype(float).tolist()}
    if daily:
        c = adjust_splits(c)
    tz = idx.tz_convert("Europe/Istanbul") if idx.tz is not None else idx
    c["d"] = [x.strftime("%Y-%m-%d") for x in tz]
    if not daily:
        c["hm"] = [x.strftime("%H:%M") for x in tz]
    return c


def _download(interval, **kw):
    import yfinance as yf
    out = {}
    for sym in symbols() + [INDEX]:
        for attempt in range(4):
            try:
                df = yf.Ticker(sym).history(interval=interval, auto_adjust=False, **kw)
                if len(df):
                    out[sym] = _frame_to_dict(df, daily=interval == "1d")
                break
            except Exception as e:  # Yahoo bazen 429 döner
                print(f"{sym}: {e} (tekrar {attempt + 1})")
                time.sleep(5 * (attempt + 1))
        time.sleep(0.3)
    return out


def _load(name, interval, **kw):
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{name}.pkl"
    if not f.exists():
        print(f"{name} indiriliyor…")
        pickle.dump(_download(interval, **kw), open(f, "wb"))
    return pickle.load(open(f, "rb"))


def load_daily():
    """{sembol: {'t','o','h','l','c','v','d'}} · 2014'ten bugüne. Tarih kesimi analizde yapılır (END)."""
    return _load("gunluk", "1d", period="max")


def load_hourly():
    """{sembol: {'t','o','h','l','c','v','d','hm'}} · Yahoo saatlik verisi en fazla ~730 gün geriye gider."""
    return _load("saatlik", "1h", period="730d")


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "gunluk"
    d = load_daily() if what == "gunluk" else load_hourly()
    k = d[INDEX]
    print(f"{len(d)} sembol · {INDEX}: {k['d'][0]} → {k['d'][-1]} · {len(k['d'])} mum")
