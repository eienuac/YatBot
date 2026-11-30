"""Momentum skoru: koşulların hesaplanması, raporda gösterim ve uyarı mantığı."""
import strategy


def series(n=320, step=0.004, start=100.0):
    cl = [start * (1 + step) ** k for k in range(n)]
    return {"t": [1_700_000_000 + k * 86400 for k in range(n)], "o": [x * 0.995 for x in cl],
            "h": [x * 1.01 for x in cl], "l": [x * 0.985 for x in cl], "c": cl, "v": [1000.0] * n}


def flat_bench(n=320):
    b = series(n, 0.0, 1000.0)
    return b


def test_strong_uptrend_scores_high():
    c = series(step=0.006)
    P = strategy.Prepared(c, flat_bench())
    m = strategy.momentum_at(P, len(c["c"]) - 1)
    names = {x.name: x.ok for x in m.checks}
    assert len(m.checks) == 8 and m.score == sum(names.values())
    assert names["MA200 yükseliyor"] and names["Son 20 günde %10+ yükseliş"] and names["Gün yeşil kapandı"]
    assert names["Son 3 ayda endeksten güçlü"] and names["52 haftalık zirveye %5'ten yakın"]
    assert m.score >= 6


def test_downtrend_scores_low_and_warns_only_for_bist_signals():
    c = series(step=-0.004)
    P = strategy.Prepared(c, flat_bench())
    m = strategy.momentum_at(P, len(c["c"]) - 1)
    assert m.score <= 3 and not any(x.ok for x in m.checks if "MA200" in x.name or "zirve" in x.name)
    bist = "\n".join(strategy.momentum_lines(m, warn=True))
    assert "Momentum zayıf" in bist and f"{m.score}/8" in bist
    assert "Momentum zayıf" not in "\n".join(strategy.momentum_lines(m, warn=False))      # sinyal yoksa uyarı yok
    crypto = "\n".join(strategy.momentum_lines(m, warn=True, crypto=True))
    assert "Momentum zayıf" not in crypto and "kriptoda" in crypto


def test_reports_include_momentum():
    c = series()
    b = strategy.evaluate_breakout(c, flat_bench())
    assert b.mom is not None
    assert "Momentum skoru" in strategy.format_breakout("TEST", "₺", b)
    s = strategy.evaluate_short(c, flat_bench())
    assert "Momentum skoru" in strategy.format_short("TEST", "₺", s)
    st = strategy.evaluate(c, flat_bench())
    assert "Momentum skoru" in strategy.format_setup("TEST", "₺", st)


def test_no_bench_rs_not_met():
    c = series(step=0.006)
    m = strategy.momentum_at(strategy.Prepared(c), len(c["c"]) - 1)
    rs = next(x for x in m.checks if "endeks" in x.name)
    assert not rs.ok and "yok" in rs.detail
