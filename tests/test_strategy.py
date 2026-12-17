import math

import pytest

import backtest
import strategy
from analysis import parse_conditions


def make_candles(closes, vol=1000.0):
    n = len(closes)
    return {"t": [86400.0 * i for i in range(n)], "o": [closes[0]] + closes[:-1],
            "h": [x * 1.01 for x in closes], "l": [x * 0.99 for x in closes],
            "c": list(closes), "v": [vol] * n}


def wavy_uptrend(n=500, seed=0):
    """Dalgalı yükselen trend: düzenli tepe ve dipler oluşturur."""
    return [100 + 0.15 * i + 8 * math.sin(i / 6 + seed) + 3 * math.sin(i / 2.3) for i in range(n)]


def test_levels_cluster_pivots():
    # 100 ile 120 arasında gidip gelen yatay piyasa: destek ~100, direnç ~120
    closes = [110 + 10 * math.sin(i / 4) for i in range(300)]
    c = make_candles(closes)
    c["c"][-1] = 110.0
    sup, res = strategy.levels(c)
    assert sup and res
    assert abs(sup[0]["price"] - 99) < 3 and sup[0]["touches"] >= 3
    assert abs(res[0]["price"] - 121) < 3 and res[0]["touches"] >= 3


def test_setup_structure_and_verdicts():
    c = make_candles(wavy_uptrend())
    st = strategy.evaluate(c)
    assert st.verdict in strategy.LABELS
    assert len([x for x in st.checks if x.required]) == 5
    assert len([x for x in st.checks if not x.required]) == 4
    text = strategy.format_setup("TEST", "₺", st)
    assert "Ana şartlar" in text and "yatırım tavsiyesi" in text
    # düşüş trendinde asla "uygun" olmamalı
    down = make_candles([400 - 0.5 * i + 5 * math.sin(i / 5) for i in range(500)])
    st = strategy.evaluate(down)
    assert st.verdict in ("yok", "izle")
    assert not st.checks[0].ok                      # fiyat MA200 altında
    assert strategy.evaluate(make_candles([100.0] * 50)).verdict == "veri"


def test_no_lookahead():
    """i. günün kararı, sonraki günler eklense de değişmemeli."""
    c = make_candles(wavy_uptrend(450))
    full = strategy.Prepared(c)
    for i in (220, 260, 300, 350, 400, 440):
        cut = {k: v[:i + 1] for k, v in c.items()}
        a, b = strategy.setup_at(full, i), strategy.setup_at(strategy.Prepared(cut), i)
        assert a.verdict == b.verdict
        assert [x.ok for x in a.checks] == [x.ok for x in b.checks]
        assert a.stop == b.stop and a.target == b.target


def test_backtest_strategy_runs():
    c = make_candles(wavy_uptrend(600))
    trades = backtest.simulate(c)
    for t in trades:
        assert t["j"] > t["i"] and t["reason"] in ("stop", "iz stop", "süre", "açık")
    for a, b in zip(trades, trades[1:]):
        assert b["i"] > a["j"]                      # üst üste binen işlem yok
    text = backtest.strategy_report("TEST", c)
    assert "backtest" in text and "Al-ve-tut" in text or "hiç" in text
    assert "100 günlük geçmiş var" in backtest.strategy_report("X", make_candles([1.0] * 100))


def test_backtest_stop_logic():
    """İlk stop ~-1R kaybettirir; sabit modda hedef kârlıdır."""
    c = make_candles(wavy_uptrend(600))
    for t in backtest.simulate(c, "iz"):
        if t["reason"] == "stop":
            assert t["r"] <= -0.99
    for t in backtest.simulate(c, "sabit"):
        if t["reason"] == "hedef":
            assert t["ret"] > 0


def test_trail_stop_only_moves_up():
    closes = [100, 105, 110, 120, 115, 108, 125, 90]
    c = make_candles([float(x) for x in [100.0] * 20 + closes])
    prev = None
    for upto in range(20, len(c["c"])):
        stop, hi = strategy.trail_stop(c, 20, 95.0, upto)
        assert stop >= 95.0 and (prev is None or stop >= prev)   # asla aşağı inmez
        prev = stop
    assert hi == 125.0


def test_backtest_conditions():
    c = make_candles(wavy_uptrend(500))
    text = backtest.conditions_report("TEST", c, parse_conditions(["rsi<40"]))
    assert "20 gün sonra" in text and "rastgele gün" in text
    text = backtest.conditions_report("TEST", c, parse_conditions(["rsi<1"]))
    assert "hiç oluşmadı" in text


def test_scanner_format_and_new_flag(tmp_path, monkeypatch):
    import scanner
    from storage import Store
    up = make_candles(wavy_uptrend(500))
    down = make_candles([400 - 0.5 * i for i in range(500)])
    fake = {"AAA.IS": up, "BBB.IS": down}
    monkeypatch.setattr(scanner, "BIST_UNIVERSE", ["AAA", "BBB", "CCC"])   # CCC: veri yok
    monkeypatch.setattr(scanner, "bist_batch", lambda syms: {s: fake[s] for s in syms if s in fake})
    store = Store(str(tmp_path / "s.db"))
    text = scanner.run_scan(store, data=None, scope="bist")
    assert "Taranan: 2 BIST + 0 kripto (1 veri alınamadı)" in text
    assert "GERİ ÇEKİLME" in text and "KIRILIM" in text and "yatırım tavsiyesi" in text
    # aynı sonuçla ikinci taramada 🆕 olmamalı
    assert "🆕" not in scanner.run_scan(store, data=None, scope="bist")


def test_scanner_new_flag_logic():
    import scanner
    st = strategy.Setup("uygun", 100.0, stop=95.0, target=115.0, rr=3.0, regime="yukselen")
    bo = strategy.Breakout(True, 100.0, 92.0, [], "yukselen")
    rows = [("bist", "AAA.IS", st, bo)]
    text = scanner.format_scan(rows, 0, "bist", previous=set(), market_state=(False, "aşırı ısınmış"))
    assert "AAA 100.00₺ · stop %-5.3 · ilk direnç %+15.0 · R/R 1:3.0 🆕" in text
    assert "KIRILIM" in text and "AAA 100.00₺ · stop %-8.0" in text and "bekletiliyor" in text
    assert "🆕" not in scanner.format_scan(rows, 0, "bist", previous={"G:AAA.IS", "K:AAA.IS"})


def test_zero_volume_does_not_crash():
    c = make_candles(wavy_uptrend(500), vol=0.0)   # işlemi durdurulmuş hisse
    st = strategy.evaluate(c)
    assert st.verdict in strategy.LABELS
    backtest.simulate(c)


def test_regime_detection():
    up = make_candles([100.0 + i for i in range(300)])
    P = strategy.Prepared(up)
    assert strategy.regime_at(P, 299) == "yukselen"
    down = make_candles([400.0 - i for i in range(300)])
    assert strategy.regime_at(strategy.Prepared(down), 299) == "dusen"
    flat = make_candles([100 + 2 * math.sin(i) for i in range(300)])
    assert strategy.regime_at(strategy.Prepared(flat), 299) == "yatay"
    assert "Düşen trend" in strategy.regime_line("dusen") and "hesaplanamadı" in strategy.regime_line(None)


def test_market_filter():
    c = make_candles(wavy_uptrend(500))
    hot = make_candles([100.0 * 1.004 ** i for i in range(500)])      # endeks hızlı yükselmiş (>%14 / 3 ay)
    calm = make_candles([100 + 1.5 * math.sin(i * 2.1) for i in range(500)])   # yönsüz, gürültülü
    P_hot = strategy.Prepared(c, hot, market_filter=True)
    ok, detail = strategy.market_at(P_hot, 499)
    assert not ok and "aşırı ısınmış" in detail and "yükseliş" in detail
    assert strategy.market_at(strategy.Prepared(c, calm, market_filter=True), 499)[0]
    # filtre kapalıyken "piyasa" kararı hiç çıkmaz; açıkken "uygun" yerine "piyasa" çıkar
    P_off = strategy.Prepared(c, hot)
    for i in range(250, 500):
        a, b = strategy.setup_at(P_off, i), strategy.setup_at(P_hot, i)
        assert a.verdict != "piyasa"
        if a.verdict == "uygun":
            assert b.verdict == "piyasa"


def test_missing_bist_filter_blocks_ready_pullback():
    c = make_candles(wavy_uptrend(500))
    baseline = strategy.Prepared(c)
    filtered = strategy.Prepared(c, market_filter=True)
    ready = [i for i in range(250, 500) if strategy.setup_at(baseline, i).verdict in ("uygun", "teyit")]
    assert ready
    for i in ready:
        st = strategy.setup_at(filtered, i)
        assert st.verdict == "piyasa" and st.market == strategy.MKT_DATA_MISSING


def test_bist_scan_survives_missing_benchmark_and_binance(monkeypatch):
    import scanner

    def offline(_data):
        raise ConnectionError("Binance offline")

    c = make_candles(wavy_uptrend(500))
    monkeypatch.setattr(scanner, "BIST_UNIVERSE", ["THYAO"])
    monkeypatch.setattr(scanner, "bist_batch", lambda _symbols: {"THYAO.IS": c})
    monkeypatch.setattr(scanner, "crypto_universe", offline)
    rows, failed, market, coverage = scanner.scan(None)
    assert failed == 0 and [row[1] for row in rows] == ["THYAO.IS"]
    assert market == strategy.MKT_DATA_MISSING and coverage["closed_days"]["bist"]
    report = scanner.format_scan(rows, failed, "hepsi", market_state=market, coverage=coverage)
    assert "Binance hacim listesi alınamadı" in report
    assert "piyasa filtresi hesaplanamadı" in report


def test_breakout():
    base = [100.0 + 0.3 * i + 3 * math.sin(i / 4) for i in range(300)]
    c = make_candles(base)
    c["c"][-1] = c["o"][-1] = max(c["h"][:-1]) * 1.05            # 55 günlük zirvenin üstü
    c["h"][-1] = c["c"][-1] * 1.01
    c["v"][-1] = 3000.0                                           # hacim 3 kat
    b = strategy.evaluate_breakout(c)
    assert b.ok and b.regime == "yukselen" and b.stop < b.price
    assert "KIRILIM SİNYALİ VAR" in strategy.format_breakout("X", "₺", b)
    c["v"][-1] = 1000.0                                           # hacimsiz: sinyal yok
    assert not strategy.evaluate_breakout(c).ok
    trades = backtest.simulate(make_candles(wavy_uptrend(600)), kind="kirilim")
    assert all(t["reason"] in ("stop", "iz stop", "süre", "açık") for t in trades)


def test_fake_breakout_warning():
    base = [100.0 + 2 * math.sin(i / 3) for i in range(300)]
    c = make_candles(base + [115.0, 98.0])            # zirveyi kırdı, ertesi gün altına döndü
    P = strategy.Prepared(c)
    assert strategy.fake_breakout_at(P, len(c["c"]) - 1) is not None
    assert any("Sahte kırılım" in w for w in strategy.setup_at(P, len(c["c"]) - 1).warn)
    c2 = make_candles(base + [115.0, 117.0])          # kırılım tuttu: uyarı yok
    assert strategy.fake_breakout_at(strategy.Prepared(c2), len(c2["c"]) - 1) is None


def test_weak_close_warning():
    base = [100.0 + 0.3 * i + 3 * math.sin(i / 4) for i in range(300)]
    c = make_candles(base)
    top = max(c["h"][:-1]) * 1.05
    c["c"][-1], c["o"][-1], c["h"][-1], c["l"][-1] = top, top * 0.97, top * 1.08, top * 0.96   # uzun üst gölge
    c["v"][-1] = 3000.0
    b = strategy.evaluate_breakout(c)
    assert b.ok and any("zayıf kapandı" in w for w in b.warn)


def _gapped():
    """Açılışlar önceki kapanıştan %0.3 yukarıda: kapanıştan mı açılıştan mı alındığı ayırt edilsin."""
    c = make_candles(wavy_uptrend(600))
    c["o"] = [c["o"][0]] + [x * 1.003 for x in c["c"][:-1]]
    c["h"] = [max(h, o) for h, o in zip(c["h"], c["o"])]
    return c


def test_backtest_enters_at_next_days_open():
    """Sinyal kapanıştan sonra görülür: giriş sinyal gününün kapanışı değil, ertesi günün açılışı."""
    c = _gapped()
    trades = backtest.simulate(c, "iz")
    assert trades
    for t in trades:
        assert t["entry"] == c["o"][t["i"] + 1] and t["entry"] != c["c"][t["i"]]
        assert t["days"] >= 1


def test_backtest_skips_gap_below_stop():
    c = _gapped()
    base = backtest.simulate(c, "iz")
    assert base
    i = base[0]["i"]
    c["o"][i + 1] = 1.0                                   # ertesi gün stopun çok altında açıldı
    assert all(t["i"] != i for t in backtest.simulate(c, "iz"))


def test_limit_up_warning():
    closes = wavy_uptrend(300)
    closes[-1] = closes[-2] * 1.10                        # tavan
    P = strategy.Prepared(make_candles(closes))
    assert any("tavan" in w for w in strategy.warnings_at(P, len(closes) - 1))
    assert not any("tavan" in w for w in strategy.warnings_at(P, len(closes) - 2))
