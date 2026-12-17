import pytest
from commands import UserError, cmd_alarm, cmd_degisim, cmd_kesisim, cmd_liste, cmd_rsi, cmd_sil, parse_number, parse_time
from engine import describe, evaluate, run_checks
from indicators import ma_state, pct_change, rsi, sma
from storage import Alert, Store


class FakeData:
    def __init__(self):
        self.prices = {"BTCUSDT": 60000.0, "THYAO.IS": 314.0}
        self.series = {}
        self.volume = {}

    def resolve(self, t):
        t = t.upper()
        if t in ("BTC", "BTCUSDT"): return "crypto", "BTCUSDT"
        if t in ("THYAO", "THYAO.IS"): return "bist", "THYAO.IS"
        raise LookupError(f"'{t}' bulunamadı.")

    def price(self, m, s): return self.prices[s]
    def closes(self, m, s, i, n): return self.series[(s, i)][-n:]

    def candles(self, m, s, i, n):
        c = self.closes(m, s, i, n)
        vol = self.volume.get((s, i), [1000.0] * len(c))[-n:]
        return {"t": [86400.0 * k for k in range(len(c))], "o": [c[0]] + c[:-1],
                "h": [x * 1.01 for x in c], "l": [x * 0.99 for x in c], "c": c, "v": vol}
    def daily_change(self, m, s): return 1.5


@pytest.fixture
def store(tmp_path): return Store(str(tmp_path / "t.db"))


# --- göstergeler ---
def test_indicators():
    assert sma([1, 2, 3, 4], 2) == 3.5
    assert sma([1], 2) is None
    assert rsi(list(range(1, 40))) == 100.0                    # hep yükseliş
    assert rsi(list(range(40, 1, -1))) == pytest.approx(0)     # hep düşüş
    assert 40 < rsi([10, 11] * 20) < 60                        # dengeli
    assert pct_change([100, 105, 110], 2) == pytest.approx(10)
    assert ma_state([1] * 5 + [10] * 2, 2, 5) == "up"


# --- ayrıştırma ---
def test_parse():
    assert parse_number("100000") == 100000
    assert parse_number("0,5") == 0.5
    assert parse_number("1.250,75") == 1250.75
    assert parse_number("%-5") == -5
    assert parse_time("9:05") == (9, 5)
    with pytest.raises(UserError): parse_number("abc")
    with pytest.raises(UserError): parse_time("25:00")


# --- komutlar ---
def test_alarm_commands(store):
    d = FakeData()
    assert "#1" in cmd_alarm(store, d, ["BTC", ">", "100000"])
    assert "altına" in cmd_alarm(store, d, ["THYAO", "300"])   # yön otomatik: fiyat 314 > 300
    assert "%5 düşünce" in cmd_degisim(store, d, ["BTC", "-5", "1h"])
    assert "RSI" in cmd_rsi(store, d, ["BTC", "<", "30", "4h"])
    assert "MA50/MA200" in cmd_kesisim(store, d, ["BTC", "50", "200"])
    assert cmd_liste(store, d, []).count("#") == 5
    assert "silindi" in cmd_sil(store, d, ["2"])
    with pytest.raises(UserError): cmd_sil(store, d, ["99"])
    with pytest.raises(UserError): cmd_alarm(store, d, ["XYZ", "5"])
    with pytest.raises(UserError): cmd_rsi(store, d, ["BTC", "<", "150"])
    with pytest.raises(UserError): cmd_kesisim(store, d, ["BTC", "200", "50"])
    with pytest.raises(UserError): cmd_degisim(store, d, ["BTC", "5", "2h"])


# --- motor ---
def test_price_alert_edge_and_rearm(store):
    d = FakeData()
    a = Alert(1, "price", "crypto", "BTCUSDT", {"op": ">", "value": 61000})
    assert evaluate(a, d, 0) is None
    d.prices["BTCUSDT"] = 61500
    assert "61,500.00$" in evaluate(a, d, 10)
    assert evaluate(a, d, 20) is None            # tekrar bildirmez
    d.prices["BTCUSDT"] = 60000
    evaluate(a, d, 30)                           # koşul bozuldu -> yeniden kuruldu
    d.prices["BTCUSDT"] = 62000
    assert evaluate(a, d, 40) is None            # ama cooldown (1 saat) dolmadı
    assert evaluate(a, d, 4000) is not None


def test_change_alert():
    d = FakeData()
    d.series[("BTCUSDT", "5m")] = [100.0] * 12 + [94.0]  # 1 saatte %-6
    a = Alert(1, "change", "crypto", "BTCUSDT", {"pct": -5, "window": "1h"})
    assert "%-6.00" in evaluate(a, d, 0)
    up = Alert(2, "change", "crypto", "BTCUSDT", {"pct": 5, "window": "1h"})
    assert evaluate(up, d, 0) is None


def test_rsi_alert():
    d = FakeData()
    d.series[("BTCUSDT", "4h")] = [float(x) for x in range(200, 100, -1)]
    a = Alert(1, "rsi", "crypto", "BTCUSDT", {"op": "<", "value": 30, "interval": "4h"})
    assert "RSI şu an" in evaluate(a, d, 0)


def test_cross_alert():
    d = FakeData()
    a = Alert(1, "cross", "crypto", "BTCUSDT", {"fast": 2, "slow": 4, "interval": "1d"})
    d.series[("BTCUSDT", "1d")] = [10, 10, 10, 10, 1, 1, 0]    # son mum (0) kapanmamış, yok sayılır
    assert evaluate(a, d, 0) is None and a.state == "down"     # ilk gözlem: sadece durum kaydı
    d.series[("BTCUSDT", "1d")] = [10, 1, 1, 9, 12, 0]
    assert "golden cross" in evaluate(a, d, 1)
    assert evaluate(a, d, 2) is None


def test_run_checks_persists_and_survives_errors(store):
    d = FakeData()
    store.add_alert(Alert(None, "price", "crypto", "BTCUSDT", {"op": ">", "value": 50000}))
    store.add_alert(Alert(None, "price", "crypto", "YOK", {"op": ">", "value": 1}))  # hata verir
    msgs = run_checks(store, d, 0)
    assert len(msgs) == 1 and "(alarm #1)" in msgs[0]
    assert run_checks(store, d, 10) == []        # durum veritabanına kaydedildi


def test_macd_and_last_cross():
    from indicators import last_cross, macd
    assert macd([float(x) for x in range(100)])[2] is not None
    assert macd([1.0] * 10) is None
    closes = [10.0] * 10 + [1.0] * 5 + [20.0] * 3
    state, ago = last_cross(closes, 2, 4)
    assert state == "up" and ago is not None
    assert last_cross([5.0, 6.0, 7.0, 8.0, 9.0], 2, 4) == ("up", None)   # hiç kesişim yok


def test_check_report_and_chart(store):
    from commands import check_report
    d = FakeData()
    rising = [100.0 + 0.01 * i * i for i in range(400)]  # hızlanan yükseliş
    for i in ("1d", "4h", "1h"):
        d.series[("BTCUSDT", i)] = rising
    d.prices["BTCUSDT"] = rising[-1]
    text, png, name = check_report(d, "BTC")
    assert name == "BTC" and "aşırı alım" in text and "6/6 yükseliş" in text and "ADX" in text
    assert "Stochastic" in text and "Bollinger" in text and "yatırım tavsiyesi" in text
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    for i in ("1d", "4h", "1h"):                    # kısa veri: çökmemeli, grafik yok
        d.series[("THYAO.IS", i)] = [300.0] * 25
    text, png, _ = check_report(d, "THYAO")
    assert "veri yetersiz" in text and "gecikmeli" in text and png is None


def test_new_indicators():
    from indicators import adx, bollinger, stochastic, volume_ratio
    up = [100.0 + i for i in range(60)]
    h, l = [x + 1 for x in up], [x - 1 for x in up]
    a = adx(h, l, up)
    assert a[0] > 25 and a[1] > a[2]                 # güçlü yükseliş trendi
    k, dd = stochastic(h, l, up)
    assert k > 80
    b = bollinger([10.0] * 19 + [20.0])
    assert b["pct_b"] > 1                             # sıçrama üst bandın üstünde
    assert volume_ratio([100.0] * 21 + [300.0, 5.0]) == 3.0  # açık mumun (5) hacmi yok sayılır
    assert stochastic([1.0], [1.0], [1.0]) is None and adx([1.0], [1.0], [1.0]) is None


def test_parse_conditions():
    from analysis import ConditionError, parse_conditions
    cs = parse_conditions(["rsi", "<", "30@4h", "ve", "fiyat>ma200", "hacim>=1,5", "price<ema21@1h"])
    assert cs[0] == {"l": "rsi", "op": "<", "r": 30.0, "i": "4h"}
    assert cs[1] == {"l": "fiyat", "op": ">", "r": "ma200", "i": "1d"}
    assert cs[2]["r"] == 1.5 and cs[3]["l"] == "fiyat" and cs[3]["r"] == "ema21"
    for bad in (["rsi"], ["foo<3"], ["ma1000>3"], ["rsi<rsi"], [], ["rsi<30@2h"]):
        with pytest.raises(ConditionError):
            parse_conditions(bad)


def test_combo_alert(store):
    from commands import cmd_kosul
    d = FakeData()
    falling = [float(x) for x in range(400, 100, -1)]
    d.series[("BTCUSDT", "1d")] = falling
    out = cmd_kosul(store, d, ["BTC", "rsi<30", "fiyat<ma50"])
    assert "Alarm #1" in out and out.count("✅") == 3  # kurulum + 2 koşul
    alerts = store.alerts()
    assert "VE" in describe(alerts[0])
    msgs = run_checks(store, d, 0)
    assert len(msgs) == 1 and "tüm koşullar sağlandı" in msgs[0]
    assert run_checks(store, d, 10) == []             # tekrar bildirmez
    out = cmd_kosul(store, d, ["BTC", "rsi>70", "fiyat<ma50"])
    assert "❌" in out
    assert run_checks(store, d, 20) == []             # 2. alarm: koşullardan biri sağlanmıyor
    with pytest.raises(UserError):
        cmd_kosul(store, d, ["BTC", "rsi<"])
    d.series[("BTCUSDT", "4h")] = [1.0] * 5
    with pytest.raises(UserError):                    # veri yetersiz
        cmd_kosul(store, d, ["BTC", "rsi<30@4h"])


def test_alim_tara_backtest_commands(store):
    import math
    from commands import alim_report, cmd_backtest, cmd_tara
    d = FakeData()
    wave = [100 + 0.15 * i + 8 * math.sin(i / 6) + 3 * math.sin(i / 2.3) for i in range(500)]
    d.series[("BTCUSDT", "1d")] = wave
    d.prices["BTCUSDT"] = wave[-1]
    text, png, name = alim_report(d, "BTC")
    assert "Ana şartlar" in text and "Seviyeler" in text and png[:4] == b"\x89PNG"
    d.series[("THYAO.IS", "1d")] = [300.0] * 50
    out = cmd_tara(store, d, ["BTC", "THYAO"])
    assert "BTC" in out and "THYAO" in out and "❔ THYAO" in out
    with pytest.raises(UserError):
        cmd_tara(store, d, [])                    # takip listesi boş
    out = cmd_backtest(store, d, ["BTC"])
    assert "strateji backtest" in out and "Geri çekilme" in out and "Günlük hacimli kırılım" in out
    assert "koşul backtest" in cmd_backtest(store, d, ["BTC", "rsi<40"])
    with pytest.raises(UserError):
        cmd_backtest(store, d, ["BTC", "rsi<30@4h"])


def test_adjust_splits():
    from data import adjust_splits
    c = {"t": [1, 2, 3, 4], "o": [100.0, 102, 10.4, 10.6], "h": [101.0, 103, 10.5, 10.8],
         "l": [99.0, 101, 10.2, 10.4], "c": [100.0, 102, 10.4, 10.7], "v": [10.0, 10, 100, 100]}
    a = adjust_splits(c)                       # 102 -> 10.4: 1'e ~10 bölünme
    assert abs(a["c"][1] - 10.4) < 0.01 and abs(a["c"][0] - 100 * 10.4 / 102) < 0.01
    assert a["c"][2:] == [10.4, 10.7] and abs(a["v"][0] - 10 * 102 / 10.4) < 0.01
    assert c["c"][0] == 100.0                  # orijinal veri değişmez
    normal = {"t": [1, 2], "o": [10.0, 10.5], "h": [10.0, 11.0], "l": [10.0, 10.0], "c": [10.0, 10.9], "v": [1.0, 1.0]}
    assert adjust_splits(normal)["c"] == [10.0, 10.9]


def test_closed_only_drops_open_candle():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from data import closed_day, closed_only
    tz = ZoneInfo("Europe/Istanbul")
    day = lambda d, h=9, m=30: datetime(2026, 12, d, h, m, tzinfo=tz).timestamp()
    bist = {"t": [day(1), day(2)], "o": [1, 2], "h": [1, 2], "l": [1, 2], "c": [1, 2], "v": [1, 2]}
    assert len(closed_only("bist", bist, now=day(2, 14))["c"]) == 1          # seans içi: bugünkü mum açık
    assert len(closed_only("bist", bist, now=day(2, 18, 31))["c"]) == 2      # 18:30'dan sonra kapanmış
    assert len(closed_only("bist", bist, now=day(3, 10))["c"]) == 2          # ertesi gün
    assert closed_day("bist", bist, now=day(2, 14)) == "01.12"
    utc0 = datetime(2026, 12, 2, 0, 0, tzinfo=ZoneInfo("UTC")).timestamp()
    cr = {"t": [utc0 - 86400, utc0], "o": [1, 2], "h": [1, 2], "l": [1, 2], "c": [1, 2], "v": [1, 2]}
    assert len(closed_only("crypto", cr, now=utc0 + 3600)["c"]) == 1         # Binance son mumu açık gün
    assert len(closed_only("crypto", cr, now=utc0 + 86400 + 1)["c"]) == 2


def test_resolve_bist_during_binance_outage(monkeypatch):
    from requests import ConnectionError
    from data import MarketData

    def offline():
        raise ConnectionError("Binance offline")

    src = MarketData()
    monkeypatch.setattr(src, "crypto_symbols", offline)
    monkeypatch.setattr(src, "_yahoo_candles",
                        lambda symbol, interval: {"c": [300] if symbol == "THYAO.IS" else []})
    assert src.resolve("THYAO") == ("bist", "THYAO.IS")
    with pytest.raises(LookupError, match="Binance"):
        src.resolve("BTC")
    monkeypatch.setattr(src, "crypto_symbols", lambda: {"BTCUSDT"})
    assert src.resolve("BTC") == ("crypto", "BTCUSDT")


def test_binance_hourly_history_pages_without_overlap(monkeypatch):
    from data import MarketData
    src = MarketData()
    calls = []

    def load(path, params):
        assert path.endswith("/klines")
        calls.append(params)
        count = params["limit"]
        end = params.get("endTime", 1800 * 3600000) // 3600000
        return [[i * 3600000, "1", "2", "1", "2", "10"] for i in range(end - count + 1, end + 1)]

    monkeypatch.setattr(src, "_binance", load)
    bars = src.candles("crypto", "BTCUSDT", "1h", 1600)
    assert len(bars["t"]) == 1600 and len(set(bars["t"])) == 1600
    assert bars["t"] == sorted(bars["t"])
    assert [(p["limit"], "endTime" in p) for p in calls] == [(1000, False), (600, True)]


def test_is_crypto_excludes_tokenized_stocks_gold_and_stables():
    from scanner import is_crypto
    for b in ("BTC", "ETH", "BNB", "ARB", "SHIB", "QNT", "NEAR"):
        assert is_crypto(b), b
    for b in ("NVDAB", "TSLAB", "QQQB", "SOXLB", "GOOGLB", "XAUT", "PAXG", "USDC", "RWUSD", "BTCUP"):
        assert not is_crypto(b), b
