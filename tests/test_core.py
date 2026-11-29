import pytest
from commands import UserError, cmd_alarm, cmd_degisim, cmd_kesisim, cmd_liste, cmd_rsi, cmd_sil, parse_number, parse_time
from engine import evaluate, run_checks
from indicators import ma_state, pct_change, rsi, sma
from storage import Alert, Store


class FakeData:
    def __init__(self):
        self.prices = {"BTCUSDT": 60000.0, "THYAO.IS": 314.0}
        self.series = {}

    def resolve(self, t):
        t = t.upper()
        if t in ("BTC", "BTCUSDT"): return "crypto", "BTCUSDT"
        if t in ("THYAO", "THYAO.IS"): return "bist", "THYAO.IS"
        raise LookupError(f"'{t}' bulunamadı.")

    def price(self, m, s): return self.prices[s]
    def closes(self, m, s, i, n): return self.series[(s, i)][-n:]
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


def test_check_command(store):
    from commands import cmd_check
    d = FakeData()
    rising = [100.0 + 0.01 * i * i for i in range(400)]  # hızlanan yükseliş
    for i in ("1d", "4h", "1h"):
        d.series[("BTCUSDT", i)] = rising
    d.prices["BTCUSDT"] = rising[-1]
    out = cmd_check(store, d, ["BTC"])
    assert "🔍 BTC" in out and "aşırı alım" in out and "5/5" in out and "yatırım tavsiyesi" in out
    d.series[("THYAO.IS", "1d")] = [300.0] * 30   # kısa veri: çökmemeli
    d.series[("THYAO.IS", "4h")] = d.series[("THYAO.IS", "1h")] = [300.0] * 30
    out = cmd_check(store, d, ["THYAO"])
    assert "veri yetersiz" in out and "gecikmeli" in out
