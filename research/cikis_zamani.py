"""Çıkış testi: iz süren stop ne zaman yükseltilmeli? (aynı girişler, saatlik veriyle)
1) gün kapanışı (şu anki) · 2) her saatin kapanışı · 3) gün içi en yüksek fiyat (anlık)
Girişler: sinyal sonrası (BIST ertesi açılış, kripto 03:00). ATR = bir önceki kapanmış günün ATR'si.
BIST: research/cache/gunluk.pkl + saatlik.pkl (2024-02→2026-06) · kripto: research/cache/kripto_saatlik.pkl."""
import collections
import pickle
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import strategy  # noqa: E402

R = Path(__file__).resolve().parent / "cache"
A0, B0, MID = "2024-02-01", "2026-06-30", "2025-04-15"
KINDS = {"kirilim": dict(trail=2.5, hold=60), "kisa": dict(trail=1.5, hold=10)}
MODES = ("gün kapanışı (şu an)", "saatlik kapanış", "gün içi en yüksek")


def simulate(c, P, hc, byday, days_idx, i, entry, stop0, trail, hold, mode, scale):
    """Giriş i. günün açılışında. Saatlik mumlarla gün gün ilerler."""
    stop, hi = stop0, entry
    for j in range(i, min(i + hold, len(c["c"]))):
        d = c["d"][j]
        atr = P.atr[j - 1]
        bars = byday.get(d)
        sc = scale.get(d, 1.0)
        if not bars:                       # saatlik yoksa günlük mumla
            if c["l"][j] <= stop:
                return (stop if j == i else min(stop, c["o"][j])) / entry - 1
        else:
            for k in bars:
                lo, hh, cl = hc["l"][k] * sc, hc["h"][k] * sc, hc["c"][k] * sc
                if lo <= stop:
                    return stop / entry - 1
                if mode == 1 and atr:
                    hi = max(hi, cl); stop = max(stop, hi - trail * atr)
                elif mode == 2 and atr:
                    hi = max(hi, hh); stop = max(stop, hi - trail * atr)
        if mode == 0 and P.atr[j]:
            hi = max(hi, c["c"][j]); stop = max(stop, hi - trail * P.atr[j])
    j = min(i + hold - 1, len(c["c"]) - 1)
    return c["c"][j] / entry - 1


def run(D, H, market, cost):
    res = collections.defaultdict(list)
    for sym, c in D.items():
        if sym not in H or sym == "XU100.IS":
            continue
        hc = H[sym]
        P = strategy.Prepared(c)
        byday = collections.defaultdict(list)
        for k, d in enumerate(hc["d"]):
            byday[d].append(k)
        pos = {d: k for k, d in enumerate(c["d"])}
        scale = {}
        if market == "bist":   # günlük veri temettü düzeltmeli, saatlik değil: her günü dünkü kapanışa ölçekle
            days = sorted(byday)
            for a, b in zip(days, days[1:]):
                if a in pos:
                    scale[b] = c["c"][pos[a]] / hc["c"][byday[a][-1]]
        for kind, cfg in KINDS.items():
            i = 210
            while i < len(c["c"]) - 2:
                d = c["d"][i]
                sig = (strategy.breakout_at if kind == "kirilim" else strategy.short_at)(strategy.Prepared(c) if False else P, i)
                if not (A0 <= d <= B0) or not sig.ok or c["o"][i + 1] <= sig.stop:
                    i += 1
                    continue
                e = c["o"][i + 1]
                for m in range(3):
                    r = simulate(c, P, hc, byday, pos, i + 1, e, sig.stop, cfg["trail"], cfg["hold"], m, scale)
                    res[(kind, m)].append((d, r - cost))
                i += 1
    print(f"\n######## {market.upper()} · {A0} → {B0} ########")
    for kind in KINDS:
        print(f"--- {kind} ---")
        print(f"{'stop ne zaman yükselir':26} {'işlem':>6} {'kazanma':>8} {'ort. işlem':>10} {'kâr fakt.':>9} {'1. yarı':>8} {'2. yarı':>8}")
        for m, name in enumerate(MODES):
            r = res[(kind, m)]
            x = [v for _, v in r]
            g, l = sum(v for v in x if v > 0), -sum(v for v in x if v < 0)
            h1, h2 = [v for d, v in r if d < MID], [v for d, v in r if d >= MID]
            print(f"{name:26} {len(x):>6} {'%' + format(sum(v > 0 for v in x) / len(x) * 100, '.0f'):>8} "
                  f"{'%' + format(st.mean(x) * 100, '+.2f'):>10} {g / l:>9.2f} {'%' + format(st.mean(h1) * 100, '+.2f'):>8} "
                  f"{'%' + format(st.mean(h2) * 100, '+.2f'):>8}")


if __name__ == "__main__":
    D = pickle.load(open(R / "gunluk.pkl", "rb")); H = pickle.load(open(R / "saatlik.pkl", "rb"))
    run(D, H, "bist", 0.001)
    D, H = pickle.load(open(R / "kripto_saatlik.pkl", "rb"))
    run(D, H, "kripto", 0.002)
