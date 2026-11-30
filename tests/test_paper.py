from datetime import datetime

import pytest

import paper
from positions import TZ
from storage import Store

DAY = 86400


class Fake:
    """Sembol başına günlük mumları ve anlık fiyatları elle kontrol edilen veri."""
    def __init__(self, start=datetime(2026, 1, 5, 10, tzinfo=TZ).timestamp()):
        self.c, self.px, self.t0 = {}, {}, start

    def series(self, sym, closes):
        t = [self.t0 + k * DAY for k in range(len(closes))]
        self.c[sym] = {"t": t, "o": list(closes), "h": [x * 1.01 for x in closes],
                       "l": [x * 0.99 for x in closes], "c": list(closes), "v": [1.0] * len(closes)}
        self.px[sym] = closes[-1]

    def candles(self, m, s, i, n):
        return {k: v[-n:] for k, v in self.c[s].items()}

    def price(self, m, s):
        return self.px[s]


@pytest.fixture
def setup(tmp_path):
    store, d = Store(str(tmp_path / "s.db")), Fake()
    d.series("XU100.IS", [1000.0] * 30)
    d.series("BTCUSDT", [50000.0] * 30)
    d.series("AAA.IS", [100.0] * 30)
    d.px["USDTRY=X"] = 40.0
    return store, d


def now_after(d, sym="XU100.IS", days=1):
    return d.c[sym]["t"][-1] + days * DAY


def cand(sym="AAA.IS", stop=95.0, market="bist", kind="kirilim"):
    return lambda data, m, mode, now, store: [{"market": market, "symbol": sym, "kind": kind, "stop": stop,
                                               "risk": 0.05, "day": ""}] if m == market else []


def test_buy_then_stop(setup):
    store, d = setup
    paper.start(store, d, 50000, "uzun", "bist", now=0)
    msgs = paper.tick(store, d, now=now_after(d), scan_fn=cand())
    s = paper.load(store)
    assert len(msgs) == 1 and "SİM AL" in msgs[0] and "AAA.IS" in s["positions"]
    p = s["positions"]["AAA.IS"]
    assert abs(p["qty"] * 100 - 10000) < 1                       # min(bakiye/5, %1 risk / %5 stop)
    assert abs(paper.equity(s) - (50000 - 10000 * 0.001)) < 1      # sadece alış komisyonu
    assert paper.tick(store, d, now=now_after(d) + 60, scan_fn=cand()) == []   # aynı gün tekrar taramaz
    d.px["AAA.IS"] = 94.0
    msgs = paper.tick(store, d, now=now_after(d) + 120, scan_fn=cand())
    s = paper.load(store)
    assert "SİM SAT" in msgs[0] and not s["positions"] and len(s["trades"]) == 1
    assert -0.065 < s["trades"][0]["ret"] < -0.059
    assert "Kapanan işlem: 1" in paper.status_text(store, d) and "AAA" in paper.history_text(store)


def test_trailing_and_hold_expiry(setup):
    store, d = setup
    paper.start(store, d, 50000, "kisa", "bist", now=0)
    paper.tick(store, d, now=now_after(d), scan_fn=cand(kind="kisa"))
    s = paper.load(store); s["positions"]["AAA.IS"]["last_day"] = "2026-02-03"; paper.save(store, s)
    closes = [100.0] * 30 + [100 + 2 * k for k in range(1, 13)]          # 12 yeni yükselen gün
    d.series("AAA.IS", closes)
    d.series("XU100.IS", [1000.0] * 42)
    s = paper.load(store); s["last_heavy"] = 0; paper.save(store, s)
    msgs = paper.tick(store, d, now=now_after(d), scan_fn=lambda *a: [])
    s = paper.load(store)
    t = s["trades"][-1]
    assert "10 gün doldu" in t["reason"] and t["ret"] > 0.15 and not s["positions"]
    assert any("SİM SAT" in m for m in msgs)


def test_crypto_in_tl_account_uses_fx(setup):
    store, d = setup
    d.series("BTCUSDT", [50000.0] * 30)
    paper.start(store, d, 100000, "uzun", "hepsi", now=0)
    msgs = paper.tick(store, d, now=now_after(d), scan_fn=cand("ETHUSDT", 1900.0, "crypto"))
    assert msgs == []                                                  # ETH fiyatı yok → alınmaz
    d.px["ETHUSDT"] = 2000.0
    s = paper.load(store); s["last_scan"] = {}; s["last_heavy"] = 0; paper.save(store, s)
    paper.tick(store, d, now=now_after(d), scan_fn=cand("ETHUSDT", 1900.0, "crypto"))
    s = paper.load(store)
    p = s["positions"]["ETHUSDT"]
    assert abs(p["qty"] * 2000 * 40 - 20000) < 5                       # TL tutar = adet × $ × kur
    assert abs(paper.equity(s) - 100000) < 30


def test_validation_and_commands(setup):
    from commands import UserError, cmd_sim
    store, d = setup
    with pytest.raises(ValueError):
        paper.start(store, d, 50000, "gunluk", "bist")
    assert "Simülasyon yok" in cmd_sim(store, d, ["durum"])
    assert "başladı" in cmd_sim(store, d, ["baslat", "50000", "kisa", "bist"])
    with pytest.raises(UserError):
        cmd_sim(store, d, ["baslat", "1000"])                          # zaten çalışıyor
    assert "durduruldu" in cmd_sim(store, d, ["durdur"])
    assert paper.tick(store, d, now=now_after(d), scan_fn=cand()) == []   # durdurulmuşken işlem yok
    assert "silindi" in cmd_sim(store, d, ["sifirla"]) and paper.load(store) is None


def test_catch_up_after_downtime_sells_at_stop(setup):
    """Bot günlerce kapalı kaldı: stop arada tetiklendi, fiyat sonra daha da düştü.
    Açılınca bugünkü fiyattan değil, stopun tetiklendiği günün fiyatından satılmalı."""
    store, d = setup
    paper.start(store, d, 50000, "uzun", "bist", now=0)
    paper.tick(store, d, now=now_after(d), scan_fn=cand())
    assert "AAA.IS" in paper.load(store)["positions"]
    d.series("AAA.IS", [100.0] * 30 + [99.0, 98.0, 97.0, 85.0, 80.0])
    d.c["AAA.IS"]["o"][-3] = 97.5; d.c["AAA.IS"]["l"][-3] = 94.0    # 3. gün gün içinde 95 stopu deldi
    d.series("XU100.IS", [1000.0] * 35)
    msgs = paper.tick(store, d, now=now_after(d), scan_fn=lambda *a: [])
    s = paper.load(store)
    t = s["trades"][-1]
    assert not s["positions"] and t["reason"] in ("stop", "iz stop")
    assert -0.055 < t["ret"] < -0.04                                    # ~95'ten satıldı, 80'den değil
    hit_day = datetime.fromtimestamp(d.c["AAA.IS"]["t"][-3]).strftime("%d.%m")
    assert t["closed"].startswith(hit_day) and t["late"]               # stopun değdiği günün saatiyle
    assert s["last_tick"] == now_after(d)
    assert len(msgs) == 1 and msgs[0].startswith("⏪") and "SİM SAT" in msgs[0]   # tek özet mesajı


def test_fx_falls_back_to_binance_and_no_crypto_buy_without_fx(setup):
    store, d = setup
    del d.px["USDTRY=X"]                                               # Yahoo kuru yok
    d.px["USDTTRY"] = 41.0
    paper.start(store, d, 100000, "uzun", "hepsi", now=0)
    assert paper.load(store)["fx"] == 41.0                             # Binance USDT/TRY'den alındı
    del d.px["USDTTRY"]
    s = paper.load(store); s.pop("fx"); s["fx_ts"] = 0; paper.save(store, s)
    d.px["ETHUSDT"] = 2000.0
    paper.tick(store, d, now=now_after(d), scan_fn=cand("ETHUSDT", 1900.0, "crypto"))
    assert "ETHUSDT" not in paper.load(store)["positions"]             # kur yokken kripto alınmaz


def test_replay_buys_missed_signal_at_that_days_close(setup):
    """Bot 5 gün kapalı: 3. gün kapanışında sinyal çıktı → o günün kapanış fiyatından, o tarihle alınır,
    sonraki günlerde de bot açıkmış gibi takip edilir."""
    store, d = setup
    paper.start(store, d, 50000, "uzun", "bist", now=0)
    paper.tick(store, d, now=now_after(d), scan_fn=lambda *a: [])        # ilk tarama, sinyal yok
    first_day = paper.load(store)["last_scan"]["bist"]
    closes = [100.0] * 30 + [101.0, 102.0, 110.0, 112.0, 115.0]
    d.series("AAA.IS", closes)
    d.series("XU100.IS", [1000.0] * 35)
    sig_day = datetime.fromtimestamp(d.c["AAA.IS"]["t"][32], TZ).strftime("%Y-%m-%d")

    def scan(data, m, mode, at, store_):
        day = datetime.fromtimestamp(at, TZ).strftime("%Y-%m-%d")
        return [{"market": "bist", "symbol": "AAA.IS", "kind": "kirilim", "stop": 104.0, "risk": 0.05,
                 "day": day}] if day == sig_day else []
    s = paper.load(store); s["last_heavy"] = 0; paper.save(store, s)
    msgs = paper.tick(store, d, now=now_after(d), scan_fn=scan)
    s = paper.load(store)
    p = s["positions"]["AAA.IS"]
    assert first_day < sig_day and s["last_scan"]["bist"] > sig_day
    assert p["entry"] == 110.0 and p["late"]                              # sinyal günü kapanışı, bugünkü 115 değil
    assert p["opened_str"].startswith(datetime.fromtimestamp(d.c["AAA.IS"]["t"][32], TZ).strftime("%d.%m"))
    assert p["days"] == 2 and p["last"] == 115.0                           # sonraki 2 gün işlendi
    assert len(msgs) == 1 and msgs[0].startswith("⏪") and "SİM AL" in msgs[0]


def test_live_events_are_not_marked_late(setup):
    store, d = setup
    paper.start(store, d, 50000, "uzun", "bist", now=0)
    paper.tick(store, d, now=now_after(d), scan_fn=cand())
    d.px["AAA.IS"] = 94.0
    msgs = paper.tick(store, d, now=now_after(d) + 120, scan_fn=cand())
    assert msgs and not msgs[0].startswith("⏪") and "SİM SAT" in msgs[0]
    assert not paper.load(store)["trades"][-1]["late"]
