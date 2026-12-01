"""Giriş zamanı testi (BIST, saatlik veri 2024-01 → 2026-06): aynı sinyal ve çıkış kuralları, farklı giriş anı.
A) sinyal günü kapanışı (eski simülasyon) · B) ertesi gün açılış (gerçekçi) · C) gün içi: saatlik kapanış zirveyi
geçtiği ilk saat (hacim bilinmez) · D) C + o saate kadarki hacim, son 20 günün aynı saate kadarki ortalamasının 1.5 katı."""
import pickle, sys, statistics as st, collections
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import strategy
SPD = pickle.load(open(str(__import__("pathlib").Path(__file__).resolve().parent / "cache") + "/" + "gunluk.pkl", "rb"))
H = pickle.load(open(str(__import__("pathlib").Path(__file__).resolve().parent / "cache") + "/" + "saatlik.pkl", "rb"))
A0, B0 = "2024-02-01", "2026-06-30"
COST = 0.001
KINDS = {"kirilim": dict(level="hh", stop_atr=2.0, trail=2.5, hold=60),
         "kisa": dict(level="hh20", stop_atr=1.5, trail=1.5, hold=10)}

def run_exit(c, P, i, entry, stop0, trail, hold, hourly_after=None):
    """i: giriş günü indeksi. hourly_after: giriş günü, girişten sonraki saatlik mumlar [(l, o)] (gün içi giriş için)."""
    stop, hi = stop0, entry
    if hourly_after is not None:
        for l, o in hourly_after:
            if l <= stop:
                return min(stop, o) / entry - 1 - COST, 0
        hi = max(hi, c["c"][i])
        if P.atr[i]: stop = max(stop, hi - trail * P.atr[i])
    start = i + 1
    for j in range(start, min(i + 1 + hold, len(c["c"]))):
        if c["l"][j] <= stop:
            return min(stop, c["o"][j]) / entry - 1 - COST, j - i
        hi = max(hi, c["c"][j])
        if P.atr[j]: stop = max(stop, hi - trail * P.atr[j])
    j = min(i + hold, len(c["c"]) - 1)
    return c["c"][j] / entry - 1 - COST, j - i

res = collections.defaultdict(list)
for sym, hc in H.items():
    if sym == "XU100.IS" or sym not in SPD: continue
    c = SPD[sym]; P = strategy.Prepared(c)
    pos = {d: k for k, d in enumerate(c["d"])}
    byday = collections.defaultdict(list)
    for k, d in enumerate(hc["d"]):
        byday[d].append(k)
    days = sorted(byday)
    cum_hist = {}  # gün → saat sırasına göre kümülatif hacim
    for d in days:
        ks = byday[d]; s = 0; cum = []
        for k in ks: s += hc["v"][k]; cum.append(s)
        cum_hist[d] = cum
    for kind, cfg in KINDS.items():
        lvl_ser = getattr(P, cfg["level"])
        i_prev_trade_end = -1
        for di, d in enumerate(days):
            if not (A0 <= d <= B0) or d not in pos: continue
            i = pos[d]
            if i < 210 or i + 1 >= len(c["c"]) or not P.atr[i - 1]: continue
            level = lvl_ser[i]
            if not level: continue
            # trend şartı dünkü kapanışa göre (gün içinde bilinen)
            if kind == "kirilim":
                trend_prev = strategy.regime_at(P, i - 1) == "yukselen"
                sig = strategy.breakout_at(P, i)
            else:
                trend_prev = P.ma200[i - 1] and c["c"][i - 1] > P.ma200[i - 1]
                sig = strategy.short_at(P, i)
            # A ve B: kapanış sinyali
            if sig.ok:
                ra = run_exit(c, P, i, c["c"][i], sig.stop, cfg["trail"], cfg["hold"])
                res[(kind, "A kapanış")].append((d, *ra))
                o1 = c["o"][i + 1]
                if o1 > sig.stop:
                    rb = run_exit(c, P, i + 1, o1, sig.stop, cfg["trail"], cfg["hold"],
                                  hourly_after=[])  # açılışta alındı; gün içi stop günlük mumla kontrol
                    # gün içi stop kontrolü (açılıştan sonra): günlük dip
                    if c["l"][i + 1] <= sig.stop:
                        rb = (min(sig.stop, o1) / o1 - 1 - COST, 0)
                    res[(kind, "B ertesi açılış")].append((d, *rb))
                else:
                    res[(kind, "B iptal (açılış stopun altında)")].append((d, 0.0, 0))
            # C ve D: gün içi erken giriş (dün zirvenin altındaydı, bugün saatlik kapanış zirveyi geçti)
            if not trend_prev or c["c"][i - 1] > level: continue
            ks = byday[d]
            # günlük veri temettü/bedelsiz düzeltmeli, saatlik değil: ölçek DÜNKÜ kapanışlardan (gün içinde bilinir)
            pd_ = days[di - 1] if di > 0 else None
            if not pd_ or pd_ not in pos or pos[pd_] != i - 1:
                continue
            sc = c["c"][i - 1] / hc["c"][byday[pd_][-1]]
            prev_days = [x for x in days[max(0, di - 20):di]]
            for n, k in enumerate(ks):
                if hc["c"][k] * sc <= level: continue
                entry = hc["c"][k] * sc
                stop0 = entry - cfg["stop_atr"] * P.atr[i - 1]
                after = [(hc["l"][q] * sc, hc["o"][q] * sc) for q in ks[n + 1:]]
                rc = run_exit(c, P, i, entry, stop0, cfg["trail"], cfg["hold"], hourly_after=after)
                res[(kind, "C gün içi (hacimsiz)")].append((d, *rc))
                avgcum = [cum_hist[x][min(n, len(cum_hist[x]) - 1)] for x in prev_days if cum_hist.get(x)]
                if avgcum and cum_hist[d][n] >= 1.5 * st.mean(avgcum):
                    res[(kind, "D gün içi + hacim")].append((d, *rc))
                break

for kind in KINDS:
    print(f"\n=== {kind.upper()} · BIST {A0} → {B0} · komisyon+kayma %{COST*100:.1f} ===")
    print(f"{'giriş':34} {'işlem':>6} {'kazanma':>8} {'ort. işlem':>10} {'kâr fakt.':>9} {'1. yarı':>8} {'2. yarı':>8}")
    for name in ("A kapanış", "B ertesi açılış", "C gün içi (hacimsiz)", "D gün içi + hacim"):
        r = res[(kind, name)]
        if not r: continue
        x = [t[1] for t in r]; g = sum(v for v in x if v > 0); l = -sum(v for v in x if v < 0)
        h1 = [t[1] for t in r if t[0] < "2025-04-15"]; h2 = [t[1] for t in r if t[0] >= "2025-04-15"]
        print(f"{name:34} {len(x):>6} {'%'+format(sum(v>0 for v in x)/len(x)*100,'.0f'):>8} {'%'+format(st.mean(x)*100,'+.2f'):>10} "
              f"{g/l if l else 0:>9.2f} {'%'+format(st.mean(h1)*100,'+.2f') if h1 else '-':>8} {'%'+format(st.mean(h2)*100,'+.2f') if h2 else '-':>8}")
    nb = len(res[(kind, "B iptal (açılış stopun altında)")])
    print(f"  (B'de açılış stopun altında olduğu için iptal edilen: {nb})")
