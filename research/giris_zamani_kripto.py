"""Giriş zamanı testi — kripto (Binance, 30 coin, saatlik veri 2024-02 → 2026-06, son 5 ay hariç).
A) günlük kapanış onayıyla (03:00 TR, 7/24 piyasada = yeni günün açılışı; simülasyonun şu anki yöntemi)
C) gün içi: saatlik kapanış zirveyi geçtiği ilk saat (dünkü trend şartıyla) · D) C + o saate kadarki hacim
Çıkış kuralları aynı. Maliyet %0.2 gidiş-dönüş (Binance %0.1 + %0.1).
Veri: python research/giris_zamani_kripto.py indir (scratch önbelleğe), sonra çalıştır."""
import collections
import pickle
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import strategy  # noqa: E402

CACHE = Path(__file__).resolve().parent / "cache" / "kripto_saatlik.pkl"
A0, B0, MID = "2024-02-01", "2026-06-30", "2025-04-15"
COST = 0.002
KINDS = {"kirilim": dict(level="hh", stop_atr=2.0, trail=2.5, hold=60),
         "kisa": dict(level="hh20", stop_atr=1.5, trail=1.5, hold=10)}


def run_exit(c, P, i, entry, stop0, trail, hold, after=None):
    stop, hi = stop0, entry
    if after is not None:                       # gün içi giriş: aynı günün kalan saatleri
        for l, o in after:
            if l <= stop:
                return min(stop, o) / entry - 1 - COST
        hi = max(hi, c["c"][i])
        if P.atr[i]:
            stop = max(stop, hi - trail * P.atr[i])
    for j in range(i + 1, min(i + 1 + hold, len(c["c"]))):
        if c["l"][j] <= stop:
            return min(stop, c["o"][j]) / entry - 1 - COST
        hi = max(hi, c["c"][j])
        if P.atr[j]:
            stop = max(stop, hi - trail * P.atr[j])
    return c["c"][min(i + hold, len(c["c"]) - 1)] / entry - 1 - COST


def main():
    D, H = pickle.load(open(CACHE, "rb"))
    res = collections.defaultdict(list)
    for sym, c in D.items():
        hc = H[sym]
        P = strategy.Prepared(c)
        pos = {d: k for k, d in enumerate(c["d"])}
        byday = collections.defaultdict(list)
        for k, d in enumerate(hc["d"]):
            byday[d].append(k)
        days = sorted(byday)
        cum = {d: [sum(hc["v"][q] for q in byday[d][:n + 1]) for n in range(len(byday[d]))] for d in days}
        for kind, cfg in KINDS.items():
            lv = getattr(P, cfg["level"])
            for di, d in enumerate(days):
                if not (A0 <= d <= B0) or d not in pos:
                    continue
                i = pos[d]
                if i < 210 or i + 1 >= len(c["c"]) or not P.atr[i - 1] or not lv[i]:
                    continue
                if kind == "kirilim":
                    trend_prev, sig = strategy.regime_at(P, i - 1) == "yukselen", strategy.breakout_at(P, i)
                else:
                    trend_prev = P.ma200[i - 1] and c["c"][i - 1] > P.ma200[i - 1]
                    sig = strategy.short_at(P, i)
                if sig.ok:   # A: gün kapanınca (03:00) = ertesi günün açılışı
                    e = c["o"][i + 1]
                    if e > sig.stop:
                        res[(kind, "A günlük kapanış onayı (03:00)")].append((d, run_exit(c, P, i + 1, e, sig.stop, cfg["trail"], cfg["hold"], after=[])
                                                                               if c["l"][i + 1] > sig.stop else sig.stop / e - 1 - COST))
                if not trend_prev or c["c"][i - 1] > lv[i]:
                    continue
                ks = byday[d]
                prev = days[max(0, di - 20):di]
                for n, k in enumerate(ks):
                    if hc["c"][k] <= lv[i]:
                        continue
                    entry = hc["c"][k]
                    after = [(hc["l"][q], hc["o"][q]) for q in ks[n + 1:]]
                    r = run_exit(c, P, i, entry, entry - cfg["stop_atr"] * P.atr[i - 1], cfg["trail"], cfg["hold"], after)
                    res[(kind, "C gün içi (zirve geçildiği saat)")].append((d, r))
                    avg = [cum[x][min(n, len(cum[x]) - 1)] for x in prev if cum.get(x)]
                    if avg and cum[d][n] >= 1.5 * st.mean(avg):
                        res[(kind, "D gün içi + hacim")].append((d, r))
                    break
    for kind in KINDS:
        print(f"\n=== {kind.upper()} · kripto {len(D)} coin · {A0} → {B0} · maliyet %{COST * 100:.1f} ===")
        print(f"{'giriş':34} {'işlem':>6} {'kazanma':>8} {'ort. işlem':>10} {'kâr fakt.':>9} {'1. yarı':>8} {'2. yarı':>8}")
        for name in ("A günlük kapanış onayı (03:00)", "C gün içi (zirve geçildiği saat)", "D gün içi + hacim"):
            r = res[(kind, name)]
            x = [v for _, v in r]
            g, l = sum(v for v in x if v > 0), -sum(v for v in x if v < 0)
            h1, h2 = [v for d, v in r if d < MID], [v for d, v in r if d >= MID]
            print(f"{name:34} {len(x):>6} {'%' + format(sum(v > 0 for v in x) / len(x) * 100, '.0f'):>8} "
                  f"{'%' + format(st.mean(x) * 100, '+.2f'):>10} {g / l:>9.2f} {'%' + format(st.mean(h1) * 100, '+.2f'):>8} "
                  f"{'%' + format(st.mean(h2) * 100, '+.2f'):>8}")


if __name__ == "__main__":
    main()
