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
YAHOO_HOSTS = ["https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com"]
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/124.0 Safari/537.36")
_yahoo_session = requests.Session()
_yahoo_session.headers["User-Agent"] = BROWSER_UA


def yahoo_quote(symbol: str) -> float:
    """Anlık (BIST'te ~15 dk gecikmeli) fiyat, Yahoo grafik servisinden doğrudan."""
    err = None
    for host in YAHOO_HOSTS:
        try:
            r = _yahoo_session.get(f"{host}/v8/finance/chart/{symbol}", params={"range": "1d", "interval": "1d"},
                                   timeout=10)
            r.raise_for_status()
            res = (r.json().get("chart") or {}).get("result") or []
            p = res[0]["meta"].get("regularMarketPrice") if res else None
            if p:
                return float(p)
            raise LookupError("fiyat yok")
        except Exception as e:
            err = e
    raise LookupError(f"{symbol} fiyatı alınamadı: {err}")


def _period_seconds(period: str) -> int:
    n = int("".join(ch for ch in period if ch.isdigit()) or 1)
    unit = period.lstrip("0123456789")
    return n * {"d": 86400, "mo": 31 * 86400, "y": 366 * 86400}.get(unit, 86400)


def yahoo_chart(symbol: str, interval: str = "1d", period: str = "2y") -> dict:
    """Yahoo grafik servisine doğrudan istek (yfinance olmadan). yfinance bozulduğunda yedek yol.
    {'t','o','h','l','c','v'} döner; veri yoksa boş listeler."""
    end = int(time.time())
    params = {"interval": interval, "period1": end - _period_seconds(period), "period2": end,
              "includePrePost": "false", "events": "div,splits"}
    err = None
    for host in YAHOO_HOSTS:
        try:
            r = _yahoo_session.get(f"{host}/v8/finance/chart/{symbol}", params=params, timeout=15)
            r.raise_for_status()
            res = (r.json().get("chart") or {}).get("result") or []
            if not res or not res[0].get("timestamp"):
                return empty_candles()
            q = res[0]["indicators"]["quote"][0]
            c = empty_candles()
            for k, t in enumerate(res[0]["timestamp"]):
                if q["close"][k] is None or q["open"][k] is None:
                    continue
                c["t"].append(float(t))
                for key, src in (("o", "open"), ("h", "high"), ("l", "low"), ("c", "close")):
                    c[key].append(float(q[src][k]))
                c["v"].append(float(q["volume"][k] or 0))
            return c
        except Exception as e:  # diğer sunucuyu dene
            err = e
    raise ConnectionError(f"Yahoo'ya ulaşılamadı ({symbol}): {err}")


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
        """Önce Yahoo grafik servisine doğrudan istek (hızlı, çerez onayı istemez);
        olmazsa yfinance. (Türkiye'den yfinance çerez onayına takılıp boş dönebiliyor.)"""
        c = None
        try:
            if interval == "4h":  # Yahoo'da 4 saatlik mum yok, 1 saatlikten üret
                c = _to_4h(yahoo_chart(symbol, "1h", "180d"))
            else:
                c = yahoo_chart(symbol, interval, period or YAHOO_PERIOD[interval])
        except Exception as e:
            log.info("Doğrudan Yahoo %s başarısız (%s), yfinance deneniyor", symbol, e)
        if not c or not c["c"]:
            c = None
            try:
                import yfinance as yf
                if interval == "4h":
                    df = yf.Ticker(symbol).history(period="180d", interval="1h")
                    if not df.empty:
                        df = df.resample("4h").agg({"Open": "first", "High": "max", "Low": "min",
                                                    "Close": "last", "Volume": "sum"})
                else:
                    df = yf.Ticker(symbol).history(period=period or YAHOO_PERIOD[interval], interval=interval)
                df = df.dropna(subset=["Close"]) if not df.empty else df
                if not df.empty:
                    c = {"t": [ts.timestamp() for ts in df.index], "o": df["Open"].tolist(),
                         "h": df["High"].tolist(), "l": df["Low"].tolist(),
                         "c": df["Close"].tolist(), "v": df["Volume"].tolist()}
            except Exception as e:
                log.info("yfinance %s başarısız: %s", symbol, e)
        if not c:
            return empty_candles()
        return adjust_splits(c) if symbol.endswith(".IS") and not symbol.startswith("XU") else c

    # ---------- ortak arayüz ----------
    def resolve(self, text: str) -> tuple[str, str]:
        """'BTC' -> ('crypto','BTCUSDT'), 'THYAO' -> ('bist','THYAO.IS')."""
        t = text.strip().upper()
        if t.endswith(".IS"):
            return "bist", t
        crypto_error = None
        try:
            syms = self.crypto_symbols()
        except (requests.RequestException, ConnectionError, TimeoutError) as exc:
            crypto_error = exc
        else:
            if t in syms and t.endswith(QUOTES):
                return "crypto", t
            if t + "USDT" in syms:
                return "crypto", t + "USDT"
        if self._yahoo_candles(t + ".IS", "1d")["c"]:
            return "bist", t + ".IS"
        if crypto_error is not None:
            raise LookupError(f"'{text}' BIST'te bulunamadı; Binance'e erişilemedi.") from crypto_error
        raise LookupError(f"'{text}' bulunamadı. Kripto için BTC, BIST için THYAO gibi yaz.")

    def price(self, market, symbol) -> float:
        if market == "crypto":
            return float(self._binance("/api/v3/ticker/price", {"symbol": symbol})["price"])
        try:
            return yahoo_quote(symbol)
        except Exception:
            pass
        try:
            import yfinance as yf
            p = yf.Ticker(symbol).fast_info["last_price"]
            if p:
                return float(p)
        except Exception:
            pass
        # son çare: son günlük kapanış
        c = self._yahoo_candles(symbol, "1d", period="5d")
        if not c["c"]:
            raise LookupError(f"{symbol} fiyatı alınamadı (Yahoo)")
        return float(c["c"][-1])

    def candles(self, market, symbol, interval, limit) -> dict:
        """{'t','o','h','l','c','v'} listeleri, eskiden yeniye.
        Son mum henüz kapanmamış olabilir."""
        if market == "crypto":
            rows = self._crypto_candles(symbol, interval, limit if interval == "1h" else min(limit, 1000))
            return {"t": [r[0] / 1000 for r in rows], "o": [float(r[1]) for r in rows],
                    "h": [float(r[2]) for r in rows], "l": [float(r[3]) for r in rows],
                    "c": [float(r[4]) for r in rows], "v": [float(r[5]) for r in rows]}
        period = None
        if interval == "1d" and limit > 500:
            period = "5y"    # backtest için uzun geçmiş
        elif interval == "1h" and limit > 1000:
            period = "730d"  # web grafiği: Yahoo'nun saatlikte izin verdiği en uzun geçmiş
        return tail(self._yahoo_candles(symbol, interval, period), limit)

    def _crypto_candles(self, symbol, interval, limit):
        rows, end = [], None
        while len(rows) < limit:
            size = min(limit - len(rows), 1000)
            params = {"symbol": symbol, "interval": interval, "limit": size}
            if end is not None:
                params["endTime"] = end
            page = self._binance("/api/v3/klines", params)
            if not page or (end is not None and page[-1][0] > end):
                break
            rows[:0] = page
            if len(page) < size:
                break
            end = page[0][0] - 1
        return rows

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


def _to_4h(c: dict, offset: int = 0) -> dict:
    """1 saatlikten 4 saatlik mum. offset: mumların başladığı saat (UTC saniye), ör. BIST seansı için 07:00."""
    out = empty_candles()
    for k, t in enumerate(c["t"]):
        b = t - (t - offset) % (4 * 3600)
        if out["t"] and out["t"][-1] == b:
            out["h"][-1] = max(out["h"][-1], c["h"][k]); out["l"][-1] = min(out["l"][-1], c["l"][k])
            out["c"][-1] = c["c"][k]; out["v"][-1] += c["v"][k]
        else:
            for key in "tohlcv":
                out[key].append(b if key == "t" else c[key][k])
    return out


def to_weekly(c: dict) -> dict:
    """Günlük mumlardan haftalık (Pazartesi başlangıçlı, İstanbul saatine göre) mum üretir."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/Istanbul")
    out = empty_candles()
    for k, t in enumerate(c["t"]):
        try:
            d = datetime.fromtimestamp(t, tz)
            b = (d - timedelta(days=d.weekday())).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        except (OSError, OverflowError, ValueError):  # Windows 1970 öncesi (test verisi)
            b = t - (t + 3 * 86400) % (7 * 86400)
        if out["t"] and out["t"][-1] == b:
            out["h"][-1] = max(out["h"][-1], c["h"][k]); out["l"][-1] = min(out["l"][-1], c["l"][k])
            out["c"][-1] = c["c"][k]; out["v"][-1] += c["v"][k]
        else:
            for key in "tohlcv":
                out[key].append(b if key == "t" else c[key][k])
    return out


def closed_only(market: str, c: dict, now: float | None = None) -> dict:
    """Sadece kapanmış günlük mumlar. Sinyal kararları (backtest ve simülasyon gibi) kapanmış güne göre verilir:
    kriptoda Binance'in son mumu her zaman açık gündür (03:00'te kapanır); BIST'te gün 18:30'dan önce kapanmamıştır
    (18:00 kapanış + ~15 dk veri gecikmesi). Açık mumun hacmi eksik olduğu için hacim şartları yanlış sonuç verirdi."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    if not c.get("t"):
        return c
    now = time.time() if now is None else now
    last = c["t"][-1]
    if market == "crypto":
        open_ = last + 86400 > now
    else:
        tz = ZoneInfo("Europe/Istanbul")
        d, t = datetime.fromtimestamp(last, tz), datetime.fromtimestamp(now, tz)
        open_ = d.date() == t.date() and (t.hour, t.minute) < (18, 30)
    return {k: v[:-1] for k, v in c.items()} if open_ else c


def closed_day(market: str, c: dict, now: float | None = None) -> str | None:
    """Kararın dayandığı kapanmış günün tarihi (gg.aa)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    cc = closed_only(market, c, now)
    return datetime.fromtimestamp(cc["t"][-1], ZoneInfo("Europe/Istanbul")).strftime("%d.%m") if cc["t"] else None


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
