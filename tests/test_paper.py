from datetime import datetime

import pytest

import paper
from positions import TZ
from storage import Store

DAY = 86400


class Fake:
    """Sembol başına günlük mumları ve anlık fiyatları elle kontrol edilen veri."""
    def __init__(self, start=datetime(2026, 1, 5, 10, tzinfo=TZ).timestamp()):
        self.c, self.px, self.t0, self.hourly = {}, {}, start, {}

    def series(self, sym, closes):
        t = [self.t0 + k * DAY for k in range(len(closes))]
        self.c[sym] = {"t": t, "o": list(closes), "h": [x * 1.01 for x in closes],
                       "l": [x * 0.99 for x in closes], "c": list(closes), "v": [1.0] * len(closes)}
        self.px[sym] = closes[-1]

    def candles(self, m, s, i, n):
        src = self.hourly[s] if i == "1h" and s in self.hourly else self.c[s]
        return {k: v[-n:] for k, v in src.items()}

    def hours(self, sym, rows):
        """rows: [(gün indeksi, saat, o, h, l, c)] → saatlik mumlar (günlük mumun aynı günü)."""
        H = {k: [] for k in "tohlcv"}
        for j, hr, o, h, l, c in rows:
            day = datetime.fromtimestamp(self.c[sym]["t"][j], TZ).replace(hour=hr, minute=0)
            for k, v in zip("tohlcv", (day.timestamp(), o, h, l, c, 1.0)):
                H[k].append(v)
        self.hourly[sym] = H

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


def next_day(d, syms=("XU100.IS", "AAA.IS"), open_=None):
    """Bir işlem günü daha ekler (değerler önceki kapanış; open_ verilirse AAA o fiyattan açılır)."""
    for s in syms:
        c = d.c[s]
        v = open_ if (open_ is not None and s != "XU100.IS") else c["c"][-1]
        c["t"].append(c["t"][-1] + DAY)
        for k, x in (("o", v), ("h", v * 1.01), ("l", v * 0.99), ("c", v), ("v", 1.0)):
            c[k].append(x)
        d.px[s] = v


def fill(store, d, open_=None):
    """BIST emri verildikten sonra: ertesi işlem günü 10:20'de (açılış verisi gelmiş, bot açık) tur."""
    next_day(d, open_=open_)
    for s in paper.load_all(store):
        s["last_heavy"] = 0
        paper.save(store, s)
    now = d.c["XU100.IS"]["t"][-1] + 1200
    return now, paper.tick(store, d, now=now, scan_fn=lambda *a: [])


def test_buy_then_stop(setup):
    store, d = setup
    paper.start(store, d, 50000, "uzun", "bist", now=0)
    msgs = paper.tick(store, d, now=now_after(d), scan_fn=cand())
    s = paper.load(store)
    # 18:30'da borsa kapalı: kapanıştan alınmaz, ertesi gün açılışı için emir verilir
    assert len(msgs) == 1 and "SİM EMİR" in msgs[0] and not s["positions"] and s["orders"][0]["symbol"] == "AAA.IS"
    now, msgs = fill(store, d)
    s = paper.load(store)
    assert len(msgs) == 1 and "SİM AL" in msgs[0] and "AAA.IS" in s["positions"] and not s["orders"]
    p = s["positions"]["AAA.IS"]
    assert p["opened_str"].endswith("10:00") and not p["late"]       # açılışta, bot açıkken
    assert abs(p["qty"] * 100 - 10000) < 1                       # min(bakiye/5, %1 risk / %5 stop)
    assert abs(paper.equity(s) - (50000 - 10000 * paper.fee("bist"))) < 1   # sadece alış maliyeti
    assert paper.tick(store, d, now=now + 60, scan_fn=cand()) == []   # aynı gün tekrar taramaz
    d.px["AAA.IS"] = 94.0
    msgs = paper.tick(store, d, now=now + 120, scan_fn=cand())
    s = paper.load(store)
    assert "SİM SAT" in msgs[0] and not s["positions"] and len(s["trades"]) == 1
    assert -0.065 < s["trades"][0]["ret"] < -0.059
    assert "Kapanan işlem: 1" in paper.status_text(store, d) and "AAA" in paper.history_text(store)


def test_bist_order_fills_at_next_open_not_signal_close(setup):
    """Sinyal kapanışı 100, ertesi gün 103'ten açıldı → giriş 103 (kapanıştan almak mümkün değil)."""
    store, d = setup
    paper.start(store, d, 50000, "uzun", "bist", now=0)
    paper.tick(store, d, now=now_after(d), scan_fn=cand())
    assert "Bekleyen alım emirleri" in paper.status_text(store, d)
    fill(store, d, open_=103.0)
    p = paper.load(store)["positions"]["AAA.IS"]
    assert p["entry"] == 103.0 and p["stop"] == 95.0


def test_bist_order_skipped_when_open_gaps_below_stop(setup):
    store, d = setup
    paper.start(store, d, 50000, "uzun", "bist", now=0)
    paper.tick(store, d, now=now_after(d), scan_fn=cand())
    _, msgs = fill(store, d, open_=94.0)                               # stop 95'in altında açıldı
    s = paper.load(store)
    assert not s["positions"] and not s["orders"] and "alınmadı" in msgs[0]
    assert s["cash"] == 50000


def test_trailing_and_hold_expiry(setup):
    store, d = setup
    paper.start(store, d, 50000, "kisa", "bist", now=0)
    paper.tick(store, d, now=now_after(d), scan_fn=cand(kind="kisa"))
    fill(store, d)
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
        cmd_sim(store, d, ["baslat", "50000", "kisa", "bist", "çok uzun ad!!"])   # geçersiz ad
    assert "durduruldu" in cmd_sim(store, d, ["durdur"])
    assert paper.tick(store, d, now=now_after(d), scan_fn=cand()) == []   # durdurulmuşken işlem yok
    assert "silindi" in cmd_sim(store, d, ["sifirla"]) and paper.load(store) is None


def test_catch_up_after_downtime_sells_at_stop(setup):
    """Bot günlerce kapalı kaldı: stop arada tetiklendi, fiyat sonra daha da düştü.
    Açılınca bugünkü fiyattan değil, stopun tetiklendiği günün fiyatından satılmalı."""
    store, d = setup
    paper.start(store, d, 50000, "uzun", "bist", now=0)
    paper.tick(store, d, now=now_after(d), scan_fn=cand())
    assert paper.load(store)["orders"]                                 # emir verildi, bot sonra kapandı
    d.series("AAA.IS", [100.0] * 30 + [99.0, 98.0, 97.0, 85.0, 80.0])
    d.c["AAA.IS"]["o"][-3] = 97.5; d.c["AAA.IS"]["l"][-3] = 94.0    # 3. gün gün içinde 95 stopu deldi
    d.series("XU100.IS", [1000.0] * 35)
    msgs = paper.tick(store, d, now=now_after(d), scan_fn=lambda *a: [])
    s = paper.load(store)
    t = s["trades"][-1]
    assert not s["positions"] and t["reason"] in ("stop", "iz stop")
    assert t["entry"] == 99.0                                           # emir ertesi gün açılışında doldu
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


def test_replay_buys_missed_signal_at_next_days_open(setup):
    """Bot 5 gün kapalı: 3. gün kapanışında sinyal çıktı → ertesi günün açılış fiyatından, o tarihle alınır
    (bot açık olsaydı da ancak o zaman alınabilirdi), sonraki günlerde de bot açıkmış gibi takip edilir."""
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
    assert p["entry"] == 112.0 and p["late"]               # ertesi gün açılışı; ne sinyal kapanışı 110 ne bugünkü 115
    assert p["opened_str"] == datetime.fromtimestamp(d.c["AAA.IS"]["t"][33], TZ).strftime("%d.%m 10:00")
    assert p["days"] == 2 and p["last"] == 115.0                           # alış günü + sonraki gün işlendi
    assert len(msgs) == 1 and msgs[0].startswith("⏪") and "SİM AL" in msgs[0]


def test_live_events_are_not_marked_late(setup):
    store, d = setup
    paper.start(store, d, 50000, "uzun", "bist", now=0)
    paper.tick(store, d, now=now_after(d), scan_fn=cand())
    now, _ = fill(store, d)
    d.px["AAA.IS"] = 94.0
    msgs = paper.tick(store, d, now=now + 120, scan_fn=cand())
    assert msgs and not msgs[0].startswith("⏪") and "SİM SAT" in msgs[0]
    assert not paper.load(store)["trades"][-1]["late"]


def _held_then(setup, closes, o=None, l=None):
    """AAA alınmış, sonra kapalıyken yeni günler: son günün günlük değerleri ayarlanabilir."""
    store, d = setup
    paper.start(store, d, 50000, "uzun", "bist", now=0)
    paper.tick(store, d, now=now_after(d), scan_fn=cand())             # emir
    fill(store, d)                                                     # 30. gün açılışında 95 stopla alındı
    d.series("AAA.IS", [100.0] * 30 + closes)
    if o is not None:
        d.c["AAA.IS"]["o"][-1] = o
    if l is not None:
        d.c["AAA.IS"]["l"][-1] = l
    d.series("XU100.IS", [1000.0] * (30 + len(closes)))
    return store, d


def test_stop_found_in_hourly_with_exact_time(setup):
    store, d = _held_then(setup, [99.0, 97.0], o=99.0, l=93.0)
    j = 31
    d.hours("AAA.IS", [(j, 10, 99, 99.5, 98, 98.5), (j, 14, 97, 97.2, 93, 96), (j, 17, 96, 97, 96, 97)]
            + [(k, 10, 100, 101, 99, 100) for k in range(25, 31)])
    msgs = paper.tick(store, d, now=now_after(d), scan_fn=lambda *a: [])
    t = paper.load(store)["trades"][-1]
    assert t["closed"].endswith("14:00") and t["reason"] in ("stop", "iz stop") and "saat" not in t["reason"]
    assert abs(t["exit"] - paper.load(store)["trades"][-1]["exit"]) < 1e-9 and t["exit"] >= 94.9


def test_stop_in_closing_auction_not_in_hourly(setup):
    """Saatlik mumlarda dip yok ama gün stopun altında kapandı → kapanış seansında, kapanış fiyatından."""
    store, d = _held_then(setup, [99.0, 94.0], o=99.0, l=94.0)
    j = 31
    d.hours("AAA.IS", [(j, 10, 99, 99.5, 97, 98), (j, 17, 97, 97.5, 96.5, 96.8)]
            + [(k, 10, 100, 101, 99, 100) for k in range(25, 31)])
    paper.tick(store, d, now=now_after(d), scan_fn=lambda *a: [])
    t = paper.load(store)["trades"][-1]
    assert "kapanış seansında" in t["reason"] and t["exit"] == 94.0 and t["closed"].endswith("18:00")


def test_daily_low_not_in_hourly_still_sells(setup):
    """Günlük dip stopu deldi ama saatlikte görünmüyor ve kapanış stopun üstünde → yine satılır (kaçırılmaz)."""
    store, d = _held_then(setup, [99.0, 98.0], o=99.0, l=93.0)
    j = 31
    d.hours("AAA.IS", [(j, 10, 99, 99.5, 97, 98), (j, 17, 97, 98.5, 96.5, 98)]
            + [(k, 10, 100, 101, 99, 100) for k in range(25, 31)])
    paper.tick(store, d, now=now_after(d), scan_fn=lambda *a: [])
    s = paper.load(store)
    assert not s["positions"] and "saat bilinmiyor" in s["trades"][-1]["reason"]


def test_hourly_split_scale_mismatch_is_aligned(setup):
    """Yahoo saatlik veriyi bedelsize göre düzeltmemiş (1.3 kat yüksek): ölçeklenince stop doğru bulunur,
    ölçeklenmeseydi stop hiç görülmezdi."""
    store, d = _held_then(setup, [99.0, 97.0], o=99.0, l=93.0)
    j, k = 31, 1.3
    d.hours("AAA.IS", [(j, 10, 99 * k, 99.5 * k, 98 * k, 98.5 * k), (j, 15, 97 * k, 97.2 * k, 93 * k, 97 * k)]
            + [(x, 10, 100 * k, 101 * k, 99 * k, 100 * k) for x in range(25, 31)])
    paper.tick(store, d, now=now_after(d), scan_fn=lambda *a: [])
    t = paper.load(store)["trades"][-1]
    assert t["closed"].endswith("15:00") and "saat" not in t["reason"]


def test_two_simulations_run_side_by_side(setup):
    """Uzun ve kısa vade aynı anda: ayrı bakiye, ayrı pozisyon; veri bir kez indirilir; mesajlar adla etiketli."""
    from commands import UserError, cmd_sim
    store, d = setup
    assert "[uzun-bist]" in cmd_sim(store, d, ["baslat", "50000", "uzun", "bist"])
    assert "[kisa-bist]" in cmd_sim(store, d, ["baslat", "20000", "kisa", "bist"])
    assert paper.ids(store) == ["uzun-bist", "kisa-bist"]
    calls = []

    def scan(data, m, mode, at, store_):
        calls.append(mode)
        kind = "kisa" if mode == "kisa" else "kirilim"
        return [{"market": "bist", "symbol": "AAA.IS", "kind": kind, "stop": 95.0, "risk": 0.05, "day": ""}]
    msgs = paper.tick(store, d, now=now_after(d), scan_fn=scan)
    assert sorted(calls) == ["kisa", "uzun"]
    assert any(m.startswith("[uzun-bist]") for m in msgs) and any(m.startswith("[kisa-bist]") for m in msgs)
    now, _ = fill(store, d)
    u, k = paper.load(store, "uzun-bist"), paper.load(store, "kisa-bist")
    assert "AAA.IS" in u["positions"] and "AAA.IS" in k["positions"]
    assert u["start_cash"] == 50000 and k["start_cash"] == 20000 and u["cash"] != k["cash"]
    # komutlar: ad gerekli, sıra no ve kısaltma çalışır, biri silinince diğeri kalır
    with pytest.raises(UserError):
        cmd_sim(store, d, ["durdur"])
    assert "[kisa-bist] durduruldu" in cmd_sim(store, d, ["durdur", "2"])
    assert "Simülasyonlar (2/4)" in cmd_sim(store, d, [])
    d.px["AAA.IS"] = 94.0
    msgs = paper.tick(store, d, now=now + 120, scan_fn=scan)
    assert len(msgs) == 1 and msgs[0].startswith("[uzun-bist]") and "SİM SAT" in msgs[0]   # durdurulan işlem yapmaz
    assert "silindi" in cmd_sim(store, d, ["sifirla", "uzun"])
    assert paper.ids(store) == ["kisa-bist"] and paper.load(store)["id"] == "kisa-bist"


def test_same_mode_twice_gets_unique_id_and_limit(setup):
    store, d = setup
    ids = [paper.start(store, d, 10000, "uzun", "hepsi")["id"] for _ in range(4)]
    assert ids == ["uzun", "uzun-2", "uzun-3", "uzun-4"]
    with pytest.raises(ValueError):
        paper.start(store, d, 10000, "kisa", "hepsi")


def test_old_single_simulation_is_migrated(setup):
    import json
    store, d = setup
    old = {"active": True, "mode": "kisa", "market": "hepsi", "start_cash": 50000, "cash": 50000, "started": 0,
           "started_str": "-", "last_scan": {}, "last_heavy": 0, "positions": {}, "trades": [], "bench_start": {}}
    store.set("sim", json.dumps(old))
    assert paper.ids(store) == ["kisa"] and paper.load(store)["id"] == "kisa"
    assert store.get("sim") is None


def test_deleted_during_tick_is_not_resurrected(setup):
    store, d = setup
    s = paper.start(store, d, 50000, "uzun", "bist", now=0)
    paper.delete(store, s["id"])
    paper.save(store, s, must_exist=True)
    assert paper.ids(store) == [] and paper.load(store, s["id"]) is None


def test_resume_after_pause_skips_paused_signals_but_keeps_stops(setup):
    from commands import cmd_sim
    store, d = setup
    paper.start(store, d, 50000, "uzun", "bist", now=0)
    paper.tick(store, d, now=now_after(d), scan_fn=cand())             # AAA emri
    fill(store, d)                                                     # AAA 95 stopla alındı
    cmd_sim(store, d, ["durdur"])
    d.series("AAA.IS", [100.0] * 30 + [99.0, 98.0, 92.0])               # duraklatılmışken stop delindi
    d.series("BBB.IS", [50.0] * 33)
    d.series("XU100.IS", [1000.0] * 33)
    cmd_sim(store, d, ["devam"])
    s = paper.load(store); s["resume_at"] = now_after(d) - 60; paper.save(store, s)
    paper.tick(store, d, now=now_after(d), scan_fn=cand("BBB.IS", 45.0))
    s = paper.load(store)
    assert "AAA.IS" not in s["positions"] and s["trades"][-1]["symbol"] == "AAA"   # stop işlendi
    assert "BBB.IS" not in s["positions"]                                # duraklatılan günlerin sinyali alınmadı


def _watch_setup(setup):
    """Uzun/BIST simülasyon, AAA izleme listesinde: zirve 101, ATR 2."""
    store, d = setup
    paper.start(store, d, 50000, "uzun", "bist", now=0)
    paper.tick(store, d, now=now_after(d), scan_fn=lambda *a: [])
    s = paper.load(store)
    after = datetime.fromtimestamp(d.c["AAA.IS"]["t"][-1], TZ).strftime("%Y-%m-%d")
    s["watch"] = [{"market": "bist", "symbol": "AAA.IS", "kind": "kirilim", "after": after, "level": 101.0,
                   "atr": 2.0, "close": 100.0}]
    paper.save(store, s)
    return store, d


def test_intraday_breakout_replayed_from_hourly(setup):
    """Bot kapalıyken ertesi gün 13:00-14:00 saatinde fiyat zirveyi (101) geçti: o saatin kapanışından,
    o saatle alınır; stop = giriş − 2 ATR."""
    store, d = _watch_setup(setup)
    next_day(d, open_=100.0)
    j = len(d.c["AAA.IS"]["t"]) - 1
    d.hours("AAA.IS", [(j - 1, 17, 100, 100.5, 99.5, 100.0),
                       (j, 10, 100, 100.6, 99.8, 100.4), (j, 13, 100.4, 102.5, 100.3, 102.0), (j, 15, 102, 103, 101.5, 102.5)])
    s = paper.load(store); s["last_heavy"] = 0; paper.save(store, s)
    msgs = paper.tick(store, d, now=d.c["AAA.IS"]["t"][-1] + 2 * DAY, scan_fn=lambda *a: [])
    p = paper.load(store)["positions"]["AAA.IS"]
    assert p["entry"] == 102.0 and p["opened_str"].endswith("14:00") and p["late"]
    assert p["trigger"] == "intraday"
    assert abs(p["stop0"] - (102.0 - 2 * 2.0)) < 1e-9 and p["qty"] == int(p["qty"])     # tam lot
    assert any("gün içi zirve kırılımı" in m for m in msgs) and not paper.load(store)["watch"]


def test_intraday_breakout_live_price(setup):
    """Bot açık, seans içinde anlık fiyat zirvenin üstüne çıktı: o an, o fiyattan alınır."""
    store, d = _watch_setup(setup)
    next_day(d, open_=100.0)
    t = datetime.fromtimestamp(d.c["AAA.IS"]["t"][-1], TZ)
    while t.weekday() >= 5:                         # seans günü olsun
        next_day(d, open_=100.0)
        t = datetime.fromtimestamp(d.c["AAA.IS"]["t"][-1], TZ)
    now = t.replace(hour=11, minute=30).timestamp()
    d.hourly["AAA.IS"] = {k: [] for k in "tohlcv"}
    s = paper.load(store); s["last_heavy"] = now - 60; paper.save(store, s)   # ağır tur değil: anlık kontrol
    d.px["AAA.IS"] = 101.5
    msgs = paper.tick(store, d, now=now, scan_fn=lambda *a: [])
    p = paper.load(store)["positions"]["AAA.IS"]
    assert p["entry"] == 101.5 and not p["late"] and "SİM AL" in msgs[0]


def test_rescan_after_universe_fix_buys_missed_signal_once(setup):
    """Kripto evreni düzeltmesi: eski listeyle taranmış günler bir kez yeniden taranır; kaçan sinyal (QNT) ilk sinyal
    günü fiyatından alınır, açık/işlem görmüş semboller (NEAR, EUL) tekrar alınmaz; ikinci turda tekrar taranmaz."""
    store, d = setup
    for sym in ("QNTUSDT", "NEARUSDT", "EULUSDT"):
        d.series(sym, [100.0] * 30)
    t = d.c["BTCUSDT"]["t"]
    started = t[-5]
    s = paper.start(store, d, 100000, "uzun", "kripto", now=started)
    days = [datetime.fromtimestamp(x, TZ).strftime("%Y-%m-%d") for x in t]
    s["last_scan"] = {"crypto": days[-2]}
    s["positions"]["NEARUSDT"] = {"market": "crypto", "kind": "geri", "entry": 100.0, "qty": 10.0, "cost": 1000.0,
                                  "stop": 90.0, "stop0": 90.0, "hi": 100.0, "last": 100.0, "days": 0,
                                  "last_day": days[-2], "opened": started, "opened_str": "-", "late": False}
    s["trades"].append({"symbol": "EUL", "market": "crypto", "pnl": -1, "ret": -0.01})
    s.pop("universe_v", None)
    paper.save(store, s)
    sig_day = days[-3]
    calls = []

    def scan(data, m, mode, at, store_):
        day = datetime.fromtimestamp(at - 4 * 3600, TZ).strftime("%Y-%m-%d")
        calls.append(day)
        return [{"market": "crypto", "symbol": x, "kind": "geri", "stop": 90.0, "risk": 0.1, "day": day, "price": 100.0}
                for x in ("NEARUSDT", "EULUSDT", "QNTUSDT")] if day == sig_day else []
    msgs = paper.tick(store, d, now=t[-1] + DAY + 600, scan_fn=scan)
    s = paper.load(store)
    assert "QNTUSDT" in s["positions"] and s["positions"]["QNTUSDT"]["late"]
    assert "EULUSDT" not in s["positions"] and s["positions"]["NEARUSDT"]["qty"] == 10.0
    assert sig_day in calls and s["universe_v"] == paper.UNIVERSE_VERSION
    n = len(calls)
    s["last_heavy"] = 0; paper.save(store, s)
    paper.tick(store, d, now=t[-1] + DAY + 1800, scan_fn=scan)
    assert len(calls) == n                       # ikinci kez yeniden tarama yok


def test_exit_plan_lock_levels(setup):
    store, d = setup
    s = paper.start(store, d, 50000, "kisa", "bist", now=0)
    p = {"market": "bist", "kind": "kisa", "entry": 100.0, "qty": 10, "cost": 1000, "stop": 95.0, "stop0": 95.0,
         "hi": 100.0, "last": 101.0, "days": 3, "last_day": "x", "opened": 0, "opened_str": "-", "late": False}
    e = paper.exit_plan(s, "AAA.IS", p, d)
    assert e["max_days"] == 10 and e["days_left"] == 7 and e["lock"] > 100 and not e["lock_hit"]
    assert "kâr kilitlenir" in paper.exit_line(s, "AAA.IS", p, d)
    p["stop"] = 103.0
    assert abs(paper.exit_plan(s, "AAA.IS", p, d)["locked"] - 3.0) < 1e-9


def test_bist_short_trailing_stop_updates_hourly(setup):
    """BIST kısa vade: stop saat kapanışlarına göre yükselir; aynı gün geri düşüşte yükselmiş stoptan satılır.
    (Gün kapanışı yönteminde stop o gün yükselmez, satış çok daha aşağıdan olurdu.)"""
    store, d = setup
    paper.start(store, d, 50000, "kisa", "bist", now=0)
    s = paper.load(store)
    after = datetime.fromtimestamp(d.c["AAA.IS"]["t"][-1], TZ).strftime("%Y-%m-%d")
    s["positions"]["AAA.IS"] = {"market": "bist", "kind": "kisa", "entry": 100.0, "qty": 10.0, "cost": 1000.0,
                                "stop": 95.0, "stop0": 95.0, "hi": 100.0, "last": 100.0, "days": 0, "last_day": after,
                                "opened": d.c["AAA.IS"]["t"][-1] + 9 * 3600, "opened_str": "-", "late": False}
    s["last_scan"] = {"bist": "2099-01-01"}
    paper.save(store, s)
    next_day(d, open_=100.0)
    j = len(d.c["AAA.IS"]["t"]) - 1
    d.c["AAA.IS"]["h"][-1], d.c["AAA.IS"]["l"][-1], d.c["AAA.IS"]["c"][-1] = 112.0, 99.0, 103.0
    # ATR ~2 (fake ±%1 mumlar): 11:00'de 110 kapanış → stop 110 − 1.5×ATR ≈ 107; 14:00'te 103'e düşüş → ~107'den satış
    d.hours("AAA.IS", [(j - 1, 17, 100, 100.5, 99.5, 100.0), (j, 10, 100, 106, 99.8, 105.0), (j, 11, 105, 111, 104.5, 110.0),
                       (j, 14, 110, 110.2, 102.5, 103.0)])
    s = paper.load(store); s["last_heavy"] = 0; paper.save(store, s)
    paper.tick(store, d, now=d.c["AAA.IS"]["t"][-1] + DAY, scan_fn=lambda *a: [])
    t = paper.load(store)["trades"][-1]
    assert "saatlik" in t["reason"] and t["exit"] > 105.0 and t["closed"].endswith("14:00")


def test_downtime_stop_inside_open_day_sells_at_stop(setup):
    """Bot kapalıyken stop, henüz kapanmamış günün içinde delindi ve fiyat daha da düştü:
    açılınca o anki fiyattan değil, delindiği saatte stop fiyatından satılır."""
    store, d = setup
    paper.start(store, d, 50000, "uzun", "bist", now=0)
    s = paper.load(store)
    after = datetime.fromtimestamp(d.c["AAA.IS"]["t"][-1], TZ).strftime("%Y-%m-%d")
    s["positions"]["AAA.IS"] = {"market": "bist", "kind": "geri", "entry": 100.0, "qty": 10.0, "cost": 1000.0,
                                "stop": 95.0, "stop0": 95.0, "hi": 100.0, "last": 100.0, "days": 0, "last_day": after,
                                "opened": d.c["AAA.IS"]["t"][-1], "opened_str": "-", "late": False}
    s["last_scan"] = {"bist": "2099-01-01"}
    paper.save(store, s)
    next_day(d, open_=99.0)                       # bugünün (açık) mumu
    j = len(d.c["AAA.IS"]["t"]) - 1
    d.hours("AAA.IS", [(j, 10, 99, 99.5, 97, 98), (j, 12, 98, 98, 94, 94.5), (j, 14, 94.5, 95, 80, 81)])
    d.px["AAA.IS"] = 80.0
    s = paper.load(store); s["last_heavy"] = 0; paper.save(store, s)
    now = datetime.fromtimestamp(d.c["AAA.IS"]["t"][-1], TZ).replace(hour=16, minute=30).timestamp()
    paper.tick(store, d, now=now, scan_fn=lambda *a: [])
    t = paper.load(store)["trades"][-1]
    assert t["exit"] == 95.0 and t["closed"].endswith("12:00") and t["late"]


@pytest.mark.parametrize("sell_first", [False, True])
def test_replay_orders_stops_and_breakouts_share_portfolio_capacity(setup, sell_first):
    store, d = setup
    d.series("BBB.IS", [100.0] * 30)
    d.series("ZZZ.IS", [100.0] * 30)
    s = paper.start(store, d, 100000, "uzun", "bist", now=0)
    day = paper.pz.day_of(d.c["AAA.IS"]["t"][-2])
    j = len(d.c["AAA.IS"]["t"]) - 1
    opening = d.c["AAA.IS"]["t"][j]
    opened = opening - DAY
    for sym in ("ZZZ.IS", "HOLD1.IS", "HOLD2.IS", "HOLD3.IS", "HOLD4.IS"):
        paper._buy(s, {"market": "bist", "symbol": sym, "kind": "geri", "stop": 95, "day": day},
                   100, opened, [])
    s["orders"] = [{"market": "bist", "symbol": "AAA.IS", "kind": "geri",
                    "stop": 95, "day": day, "placed": opened + 9 * 3600}]
    s["watch"] = [{"symbol": "BBB.IS", "after": day, "close": 100, "level": 101, "atr": 2}]
    d.hours("BBB.IS", [(j - 1, 17, 100, 100, 99, 100), (j, 13, 100, 103, 100, 102)])
    hour = 10 if sell_first else 12
    d.hours("ZZZ.IS", [(j - 1, 17, 100, 101, 99, 100), (j, hour, 100, 100, 92, 93)])
    d.c["ZZZ.IS"]["l"][j] = 92
    out = []
    now = opening + 9 * 3600
    paper._process_window(s, paper._Memo(d), [], now, out, historical=True)
    assert "ZZZ.IS" not in s["positions"]
    assert ("AAA.IS" in s["positions"]) is sell_first
    assert ("BBB.IS" in s["positions"]) is not sell_first
    assert len(s["positions"]) == paper.SLOTS
    trades = [msg for _, msg in out if "SİM SAT" in msg or "SİM AL" in msg]
    assert "SİM SAT" in trades[0] and "SİM AL" in trades[1]


def test_replay_uses_historical_fx_for_both_sides(setup):
    store, _ = setup
    d = Fake(start=datetime(2026, 4, 6, 3, tzinfo=TZ).timestamp())
    d.series("BTCUSDT", [100, 100, 90, 90])
    d.series("USDTTRY", [30.0, 40.0, 50.0, 60.0])
    d.px["USDTRY=X"] = 90.0
    t = d.c["BTCUSDT"]["t"]
    s = paper.start(store, d, 100000, "uzun", "hepsi", now=t[0])
    memo = paper._Memo(d)

    def signal(*args):
        return [{"market": "crypto", "symbol": "BTCUSDT", "kind": "kirilim", "stop": 95,
                 "price": 100, "day": paper.pz.day_of(t[0])}]

    paper._process_window(s, memo, [(t[1], "crypto", paper.pz.day_of(t[0]))], t[-1], [],
                          scan_fn=signal, historical=True)
    trade = s["trades"][0]
    assert trade["entry_fx"] == 40 and trade["exit_fx"] == 50
    assert trade["exit"] == 90 and trade["closed_ts"] == t[2]
    entry_cost = trade["qty"] * 100 * 40 * (1 + paper.fee("crypto"))
    exit_value = trade["qty"] * 90 * 50 * (1 - paper.fee("crypto"))
    assert s["cash"] == pytest.approx(100000 - entry_cost + exit_value)


def test_missing_historical_fx_keeps_sale_out_of_spendable_cash():
    d = Fake()
    d.px["USDTRY=X"] = 90.0
    s = {"market": "hepsi", "cash": 100000, "positions": {}, "trades": [], "fx": 90.0}
    cand = {"symbol": "ETHUSDT", "market": "crypto", "kind": "kisa", "stop": 95, "day": "2026-01-05"}
    paper._buy(s, cand, 100, d.t0, [], fx=40.0)
    cash = s["cash"]
    paper._sell(s, "ETHUSDT", 95, "stop", d.t0 + DAY, [], fx=0.0)
    assert s["cash"] == cash and not s["positions"] and not s["trades"]
    assert len(s["pending_fx"]) == 1 and s["pending_fx"][0]["net_quote"] > 0
