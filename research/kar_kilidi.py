"""Kâr kilidi testi: gün içinde sert yükselişte stopu hemen yukarı çekmek işe yarar mı?
Temel: iz süren stop gün kapanışında (BIST kısa vadede saatlik, botta olduğu gibi). Ek kural: fiyat gün içinde
giriş + T×ATR'ye değerse stop hemen giriş + L×ATR'ye çekilir (bir sonraki saatten itibaren geçerli).
ATR = girişten önceki kapanmış günün ATR'si. Veri: research/cache (BIST ve kripto saatlik, 2024-02→2026-06)."""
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
RULES = [("yok (şu an)", None, None), ("+2 ATR → başa baş", 2, 0), ("+3 ATR → başa baş", 3, 0),
         ("+3 ATR → giriş+1 ATR", 3, 1), ("+4 ATR → başa baş", 4, 0), ("+4 ATR → giriş+2 ATR", 4, 2)]


def simulate(c, P, hc, byday, i, entry, stop0, trail, hold, hourly_trail, scale, rule):
    T, L = rule
    stop, hi = stop0, entry
    a0 = P.atr[i - 1]
    armed = T is not None and a0
    for j in range(i, min(i + hold, len(c["c"]))):
        d = c["d"][j]
        atr = P.atr[j - 1]
        bars = byday.get(d)
        sc = scale.get(d, 1.0)
        if not bars:
            if c["l"][j] <= stop:
                return (stop if j == i else min(stop, c["o"][j])) / entry - 1
            if armed and c["h"][j] >= entry + T * a0:
                stop = max(stop, entry + L * a0); armed = False
        else:
            for k in bars:
                lo, hh, cl = hc["l"][k] * sc, hc["h"][k] * sc, hc["c"][k] * sc
                if lo <= stop:
                    return stop / entry - 1
                if armed and hh >= entry + T * a0:          # bu saatte tetiklendi: bir sonraki saatten geçerli
                    stop = max(stop, entry + L * a0); armed = False
                if hourly_trail and atr:
                    hi = max(hi, cl); stop = max(stop, hi - trail * atr)
        if not hourly_trail and P.atr[j]:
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
        if market == "bist":
            days = sorted(byday)
            for a, b in zip(days, days[1:]):
                if a in pos:
                    scale[b] = c["c"][pos[a]] / hc["c"][byday[a][-1]]
        for kind, cfg in KINDS.items():
            hourly = market == "bist" and kind == "kisa"
            for i in range(210, len(c["c"]) - 2):
                d = c["d"][i]
                if not (A0 <= d <= B0):
                    continue
                sig = (strategy.breakout_at if kind == "kirilim" else strategy.short_at)(P, i)
                if not sig.ok or c["o"][i + 1] <= sig.stop:
                    continue
                e = c["o"][i + 1]
                for n, (_, T, L) in enumerate(RULES):
                    r = simulate(c, P, hc, byday, i + 1, e, sig.stop, cfg["trail"], cfg["hold"], hourly, scale, (T, L))
                    res[(kind, n)].append((d, r - cost))
    print(f"\n######## {market.upper()} · {A0} → {B0} ########")
    for kind in KINDS:
        print(f"--- {kind}{' (stop saatlik)' if market == 'bist' and kind == 'kisa' else ''} ---")
        print(f"{'gün içi kâr kilidi':24} {'işlem':>6} {'kazanma':>8} {'ort. işlem':>10} {'kâr fakt.':>9} {'1. yarı':>8} {'2. yarı':>8}")
        for n, (name, _, _) in enumerate(RULES):
            r = res[(kind, n)]
            x = [v for _, v in r]
            g, l = sum(v for v in x if v > 0), -sum(v for v in x if v < 0)
            h1, h2 = [v for d, v in r if d < MID], [v for d, v in r if d >= MID]
            print(f"{name:24} {len(x):>6} {'%' + format(sum(v > 0 for v in x) / len(x) * 100, '.0f'):>8} "
                  f"{'%' + format(st.mean(x) * 100, '+.2f'):>10} {g / l:>9.2f} {'%' + format(st.mean(h1) * 100, '+.2f'):>8} "
                  f"{'%' + format(st.mean(h2) * 100, '+.2f'):>8}")


if __name__ == "__main__":
    D = pickle.load(open(R / "gunluk.pkl", "rb")); H = pickle.load(open(R / "saatlik.pkl", "rb"))
    run(D, H, "bist", 0.001)
    D, H = pickle.load(open(R / "kripto_saatlik.pkl", "rb"))
    run(D, H, "kripto", 0.002)
