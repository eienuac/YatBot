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
    assert "yeterli geçmiş yok" in backtest.strategy_report("X", make_candles([1.0] * 100))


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
    assert "Alıma uygun" in text and "yatırım tavsiyesi" in text
    # aynı sonuçla ikinci taramada 🆕 olmamalı
    assert "🆕" not in scanner.run_scan(store, data=None, scope="bist")


def test_scanner_new_flag_logic():
    import scanner
    st = strategy.Setup("uygun", 100.0, stop=95.0, target=115.0, rr=3.0)
    text = scanner.format_scan([("bist", "AAA.IS", st)], 0, "bist", previous=set())
    assert "AAA 100.00₺ · stop %-5.3 · ilk direnç %+15.0 · R/R 1:3.0 🆕" in text
    assert "🆕" not in scanner.format_scan([("bist", "AAA.IS", st)], 0, "bist", previous={"AAA.IS"})


def test_zero_volume_does_not_crash():
    c = make_candles(wavy_uptrend(500), vol=0.0)   # işlemi durdurulmuş hisse
    st = strategy.evaluate(c)
    assert st.verdict in strategy.LABELS
    backtest.simulate(c)
