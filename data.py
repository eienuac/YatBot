"""Piyasa verisi: kripto için Binance, BIST için Yahoo Finance (yfinance)."""
import logging
import time

import requests

log = logging.getLogger(__name__)

BINANCE_HOSTS = ["https://api.binance.com", "https://data-api.binance.vision"]
QUOTES = ("USDT", "TRY", "USDC", "FDUSD", "BTC", "ETH")
INTERVALS = ("5m", "15m", "1h", "4h", "1d")
# yfinance'ın her mum aralığı için izin verdiği geçmiş
YAHOO_PERIOD = {"5m": "5d", "15m": "30d", "1h": "60d", "1d": "2y"}


class MarketData:
    def __init__(self):
        self.s = requests.Session()
        self._symbols, self._symbols_at = None, 0.0

    # ---------- Binance ----------
    def _binance(self, path, params=None):
        err = None
        for host in BINANCE_HOSTS:  # biri engelliyse diğerini dene
            try:
                r = self.s.get(host + path, params=params, timeout=10)
                r.raise_for_status()
                return r.json()
            except requests.RequestException as e:
                err = e
        raise err

    def crypto_symbols(self) -> set[str]:
        if self._symbols is None or time.time() - self._symbols_at > 86400:
            self._symbols = {d["symbol"] for d in self._binance("/api/v3/ticker/price")}
            self._symbols_at = time.time()
        return self._symbols

    # ---------- Yahoo ----------
    @staticmethod
    def _yahoo_candles(symbol, interval, period=None):
        import yfinance as yf
        if interval == "4h":  # Yahoo'da 4 saatlik mum yok, 1 saatlikten üret
            df = yf.Ticker(symbol).history(period="180d", interval="1h")
            if not df.empty:
                df = df.resample("4h").agg({"Open": "first", "High": "max", "Low": "min",
                                            "Close": "last", "Volume": "sum"})
        else:
            df = yf.Ticker(symbol).history(period=period or YAHOO_PERIOD[interval], interval=interval)
        if df.empty:
            return empty_candles()
        df = df.dropna(subset=["Close"])
        c = {"t": [ts.timestamp() for ts in df.index], "o": df["Open"].tolist(),
             "h": df["High"].tolist(), "l": df["Low"].tolist(),
             "c": df["Close"].tolist(), "v": df["Volume"].tolist()}
        return adjust_splits(c) if symbol.endswith(".IS") and not symbol.startswith("XU") else c

    # ---------- ortak arayüz ----------
    def resolve(self, text: str) -> tuple[str, str]:
        """'BTC' -> ('crypto','BTCUSDT'), 'THYAO' -> ('bist','THYAO.IS')."""
        t = text.strip().upper()
        if t.endswith(".IS"):
            return "bist", t
        syms = self.crypto_symbols()
        if t in syms and t.endswith(QUOTES):
            return "crypto", t
        if t + "USDT" in syms:
            return "crypto", t + "USDT"
        if self._yahoo_candles(t + ".IS", "1d")["c"]:
            return "bist", t + ".IS"
        raise LookupError(f"'{text}' bulunamadı. Kripto için BTC, BIST için THYAO gibi yaz.")

    def price(self, market, symbol) -> float:
        if market == "crypto":
            return float(self._binance("/api/v3/ticker/price", {"symbol": symbol})["price"])
        import yfinance as yf
        try:
            p = yf.Ticker(symbol).fast_info["last_price"]
            if p:
                return float(p)
        except Exception:
            pass
        # fast_info bazen bozuluyor: son günlük kapanışa düş
        c = self._yahoo_candles(symbol, "1d", period="5d")
        if not c["c"]:
            raise LookupError(f"{symbol} fiyatı alınamadı (Yahoo)")
        return float(c["c"][-1])

    def candles(self, market, symbol, interval, limit) -> dict:
        """{'t','o','h','l','c','v'} listeleri, eskiden yeniye.
        Son mum henüz kapanmamış olabilir."""
        if market == "crypto":
            rows = self._binance("/api/v3/klines",
                                 {"symbol": symbol, "interval": interval, "limit": min(limit, 1000)})
            return {"t": [r[0] / 1000 for r in rows], "o": [float(r[1]) for r in rows],
                    "h": [float(r[2]) for r in rows], "l": [float(r[3]) for r in rows],
                    "c": [float(r[4]) for r in rows], "v": [float(r[5]) for r in rows]}
        period = "5y" if interval == "1d" and limit > 500 else None  # backtest için uzun geçmiş
        return tail(self._yahoo_candles(symbol, interval, period), limit)

    def closes(self, market, symbol, interval, limit) -> list[float]:
        return self.candles(market, symbol, interval, limit)["c"]

    def daily_change(self, market, symbol) -> float | None:
        if market == "crypto":
            d = self._binance("/api/v3/ticker/24hr", {"symbol": symbol})
            return float(d["priceChangePercent"])
        c = self._yahoo_candles(symbol, "1d")["c"]
        return (c[-1] / c[-2] - 1) * 100 if len(c) >= 2 else None


SPLIT_THRESHOLD = 0.25  # BIST'te günlük fiyat limiti var; tek günde bundan büyük değişim = bölünme/bedelsiz


def adjust_splits(c: dict, threshold=SPLIT_THRESHOLD) -> dict:
    """Yahoo'nun düzeltmediği bedelsiz sermaye artırımı / bölünmeleri düzeltir.
    Tek günde |değişim| > threshold ise o günden önceki tüm fiyatlar aynı oranla ölçeklenir
    (hacim ters oranla). Böylece grafikte sahte çöküş/sıçrama ve bozuk göstergeler oluşmaz."""
    cl = c["c"]
    if len(cl) < 2:
        return c
    c = {k: list(v) for k, v in c.items()}
    for i in range(len(cl) - 1, 0, -1):
        prev, cur = c["c"][i - 1], c["c"][i]
        if not prev or not cur:
            continue
        r = cur / prev
        if abs(r - 1) > threshold:
            for j in range(i):
                for k in ("o", "h", "l", "c"):
                    c[k][j] *= r
                c["v"][j] /= r
    return c


def empty_candles():
    return {k: [] for k in "tohlcv"}


def tail(c: dict, n: int) -> dict:
    return {k: v[-n:] for k, v in c.items()}


class CycleCache:
    """Bir kontrol turunda aynı veriyi tekrar tekrar çekmemek için önbellek."""
    def __init__(self, src):
        self.src, self.memo = src, {}

    def _get(self, key, fn):
        if key not in self.memo:
            self.memo[key] = fn()
        return self.memo[key]

    def resolve(self, text):
        return self.src.resolve(text)

    def price(self, m, s):
        return self._get(("p", m, s), lambda: self.src.price(m, s))

    def candles(self, m, s, i, n):
        key = ("c", m, s, i)
        have = self.memo.get(key)
        if have is None or have[1] < n:  # en uzun isteği sakla, kısaltarak döndür
            self.memo[key] = (self.src.candles(m, s, i, n), n)
        return tail(self.memo[key][0], n)

    def closes(self, m, s, i, n):
        return self.candles(m, s, i, n)["c"]

    def daily_change(self, m, s):
        return self._get(("d", m, s), lambda: self.src.daily_change(m, s))


def display(symbol: str) -> str:
    if symbol.endswith(".IS"):
        return symbol[:-3]
    return symbol[:-4] if symbol.endswith("USDT") else symbol


def unit(market, symbol) -> str:
    if market == "bist" or symbol.endswith("TRY"):
        return "₺"
    return "$" if symbol.endswith(("USDT", "USDC", "FDUSD")) else ""


def fmt(v: float) -> str:
    if v is None:
        return "-"
    return f"{v:,.2f}" if abs(v) >= 1 else f"{v:.6g}"
