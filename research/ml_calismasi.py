"""Makine öğrenimi çalışması: hangi göstergeler / gösterge çiftleri kazanma şansını artırıyor?

    python research/ml_calismasi.py gunluk     # kısa vade (5 gün) + orta vade (20 gün)
    python research/ml_calismasi.py saatlik    # gün içi (4 saat, 8 saat, gün sonu)

Yöntem (her zaman bu sırayla):
  1. Eğitim dönemi ile model kurulur, eşikler seçilir. Test dönemine HİÇ bakılmaz.
  2. Test döneminde sonuç ölçülür. Sadece testte de tutan bulgu "gerçek" sayılır.
  3. Hedef: hissenin o günkü 77 hisse medyanını geçmesi (piyasanın genel yönünü ayıklar).
     Raporda ayrıca mutlak getiri ve kazanma oranı (komisyon sonrası > 0) verilir.
Çıktı: research/out/ml_<mod>.txt ve ekrana özet.
"""
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ozellikler as oz  # noqa: E402
import veri  # noqa: E402

OUT = Path(__file__).resolve().parent / "out"
DAILY = {"train": ("2023-07-01", "2025-06-30"), "test": ("2025-07-01", veri.END),
         "train_long": ("2016-01-01", "2025-06-30")}
HOURLY = {"train": ("2024-01-15", "2025-06-27"), "test": ("2025-07-01", veri.END)}
lines = []


def say(s=""):
    print(s)
    lines.append(s)


GRID = [dict(max_iter=250, learning_rate=0.04, max_leaf_nodes=15, min_samples_leaf=300),
        dict(max_iter=120, learning_rate=0.04, max_depth=3, min_samples_leaf=800),
        dict(max_iter=60, learning_rate=0.05, max_depth=2, min_samples_leaf=1500),
        dict(max_iter=200, learning_rate=0.02, max_depth=4, min_samples_leaf=1000)]
CHOSEN = {}


def model(cfg=None):
    return HistGradientBoostingClassifier(l2_regularization=1.0, random_state=7, **(cfg or GRID[0]))


def tune(tr, feats, ycol, dcol):
    """Eğitim döneminin son %25'i doğrulama: ayar seçimi test dönemine bakmadan yapılır."""
    days = np.sort(np.unique(dcol))
    cut = days[int(len(days) * 0.75)]
    a, b = dcol < cut, dcol >= cut
    best = None
    for k, cfg in enumerate(GRID):
        clf = model(cfg).fit(tr[feats].values[a], tr[ycol].values[a] > 0)
        auc = roc_auc_score(tr[ycol].values[b] > 0, clf.predict_proba(tr[feats].values[b])[:, 1])
        say(f"  ayar {k + 1}: doğrulama AUC {auc:.3f}")
        if best is None or auc > best[0]:
            best = (auc, cfg)
    return best[1]


def pct(x, d=2):
    return "-" if x is None or (isinstance(x, float) and np.isnan(x)) else f"%{x * 100:+.{d}f}"


def deciles(p, fwd, ex, months):
    q = pd.qcut(pd.Series(p).rank(method="first"), 10, labels=False)
    say(f"{'dilim':>6} {'n':>6} {'ort. getiri':>11} {'kazanma':>8} {'aynı gün ortalamasına göre':>26}")
    for k in range(10):
        m = q.values == k
        say(f"{k + 1:>6} {m.sum():>6} {pct(fwd[m].mean()):>11} {'%' + format((fwd[m] > 0).mean() * 100, '.0f'):>8} "
            f"{pct(ex[m].mean()):>26}")
    top = q.values == 9
    mt = pd.DataFrame({"m": months, "top": top, "fwd": fwd})
    g = mt.groupby("m").apply(lambda x: x.loc[x.top, "fwd"].mean() - x.fwd.mean(), include_groups=False)
    say(f"Tümü: ort {pct(fwd.mean())} · kazanma %{(fwd > 0).mean() * 100:.0f}  |  "
        f"En iyi %10 ortalamayı {len(g)} ayın {int((g > 0).sum())}'inde geçti")
    return q


def perm_importance(clf, X, y, feats, reps=3, seed=1):
    rng = np.random.default_rng(seed)
    base = roc_auc_score(y, clf.predict_proba(X)[:, 1])
    out = {}
    for j, f in enumerate(feats):
        drops = []
        for _ in range(reps):
            Xp = X.copy()
            Xp[:, j] = rng.permutation(Xp[:, j])
            drops.append(base - roc_auc_score(y, clf.predict_proba(Xp)[:, 1]))
        out[f] = float(np.mean(drops))
    return base, out


def fmt_edge(f, v):
    if v is None or np.isnan(v):
        return "?"
    if f in ("rsi", "stoch", "adx", "di", "hr", "h_rsi", "d_rsi", "d_adx", "d_di", "x_adx", "streak"):
        return f"{v:.0f}"
    if f in ("v_ratio", "v_trend", "atr_ratio", "h_vr", "d_v_ratio"):
        return f"{v:.2f}x"
    if f.startswith("cs_") or f in ("bb_w_rank", "bb_pos", "rng20", "body", "up_wick", "lo_wick", "clv",
                                    "updown_v", "h_day_pos"):
        return f"{v:.2f}"
    return f"%{v * 100:.1f}"


def binner(tr, feats, q=5):
    edges = {}
    for f in feats:
        try:
            _, e = pd.qcut(tr[f].dropna(), q, retbins=True, duplicates="drop")
        except ValueError:
            continue
        e[0], e[-1] = -np.inf, np.inf
        if len(e) >= 3:
            edges[f] = e
    return edges


def bin_label(f, e, b):
    lo, hi = e[b], e[b + 1]
    if np.isinf(lo):
        return f"{oz.name(f)} < {fmt_edge(f, hi)}"
    if np.isinf(hi):
        return f"{oz.name(f)} > {fmt_edge(f, lo)}"
    return f"{oz.name(f)} {fmt_edge(f, lo)} – {fmt_edge(f, hi)}"


def cell_stats(B, ex, fwd, cols):
    df = B[cols].copy()
    df["ex"], df["fwd"] = ex, fwd
    df["win"] = fwd > 0
    g = df.groupby(cols, observed=True).agg(n=("ex", "size"), ex=("ex", "mean"), sd=("ex", "std"),
                                            fwd=("fwd", "mean"), win=("win", "mean"))
    g["t"] = g.ex / (g.sd / np.sqrt(g.n))
    return g


def pair_study(tr, te, feats, hz, min_n):
    edges = binner(tr, feats)
    feats = [f for f in feats if f in edges]
    Btr = pd.DataFrame({f: np.digitize(tr[f].values, edges[f][1:-1]) for f in feats}, index=tr.index)
    Bte = pd.DataFrame({f: np.digitize(te[f].values, edges[f][1:-1]) for f in feats}, index=te.index)
    for B, D in ((Btr, tr), (Bte, te)):
        for f in feats:
            B.loc[D[f].isna().values, f] = -1
    ex_tr, fwd_tr, ex_te, fwd_te = tr[f"exm{hz}"].values, tr[f"fwd{hz}"].values, te[f"exm{hz}"].values, te[f"fwd{hz}"].values
    base_te = (fwd_te.mean(), (fwd_te > 0).mean())

    # tekli
    singles = []
    for f in feats:
        g = cell_stats(Btr, ex_tr, fwd_tr, [f])
        for b, r in g.iterrows():
            if b == -1 or r.n < min_n:
                continue
            singles.append((r.t, f, b, r))
    singles.sort(key=lambda x: -x[0])
    single_t = {(f, b): r for _, f, b, r in singles}
    gte1 = {f: cell_stats(Bte, ex_te, fwd_te, [f]) for f in feats}

    say(f"\n--- Tek gösterge: eğitimde en iyi 12 aralık → testte ---")
    say(f"{'koşul':58} {'eğitim n':>8} {'eğt fark':>9} | {'test n':>6} {'test fark':>9} {'test getiri':>11} {'kazanma':>7}")
    for t, f, b, r in singles[:12]:
        q = gte1[f].loc[b] if b in gte1[f].index else None
        say(f"{bin_label(f, edges[f], b):58} {int(r.n):>8} {pct(r.ex):>9} | "
            + (f"{int(q.n):>6} {pct(q.ex):>9} {pct(q.fwd):>11} {'%' + format(q.win * 100, '.0f'):>7}" if q is not None else "-"))

    # çiftler
    cand = []
    for i, f1 in enumerate(feats):
        for f2 in feats[i + 1:]:
            g = cell_stats(Btr, ex_tr, fwd_tr, [f1, f2])
            g = g[(g.n >= min_n)]
            for (b1, b2), r in g.iterrows():
                if b1 == -1 or b2 == -1:
                    continue
                s1, s2 = single_t.get((f1, b1)), single_t.get((f2, b2))
                best_single = max(s1.ex if s1 is not None else -1, s2.ex if s2 is not None else -1)
                cand.append((r.t, f1, b1, f2, b2, r, best_single))
    cand.sort(key=lambda x: -x[0])
    n_all = len(cand)
    chosen, used = [], {}
    for c in cand:
        key = tuple(sorted((c[1], c[3])))
        if used.get(key, 0) >= 1 or sum(1 for x in chosen if c[1] in (x[1], x[3]) or c[3] in (x[1], x[3])) >= 3:
            continue
        used[key] = used.get(key, 0) + 1
        chosen.append(c)
        if len(chosen) == 20:
            break
    say(f"\n--- Gösterge ÇİFTLERİ: {n_all} çift-aralık denendi, eğitimde en güçlü 20 (aynı gösterge en fazla 3 kez) → testte ---")
    say(f"Test dönemi ortalaması: getiri {pct(base_te[0])}, kazanma %{base_te[1] * 100:.0f}")
    say(f"{'koşul 1':44} {'koşul 2':44} {'eğt n':>6} {'eğt fark':>8} {'teklerden iyi?':>14} | {'test n':>6} {'test fark':>9} {'getiri':>8} {'kazanma':>7}")
    held = 0
    rows = []
    for t, f1, b1, f2, b2, r, bs in chosen:
        m = (Bte[f1].values == b1) & (Bte[f2].values == b2)
        n = int(m.sum())
        tex, tf, tw = (ex_te[m].mean(), fwd_te[m].mean(), (fwd_te[m] > 0).mean()) if n else (np.nan,) * 3
        ok = n >= 30 and tex > 0
        held += ok
        rows.append(dict(a=bin_label(f1, edges[f1], b1), b=bin_label(f2, edges[f2], b2), n_tr=int(r.n), ex_tr=r.ex,
                         n_te=n, ex_te=tex, fwd_te=tf, win_te=tw))
        say(f"{bin_label(f1, edges[f1], b1):44} {bin_label(f2, edges[f2], b2):44} {int(r.n):>6} {pct(r.ex):>8} "
            f"{'evet' if r.ex > bs else 'hayır':>14} | {n:>6} {pct(tex):>9} {pct(tf):>8} "
            f"{('%' + format(tw * 100, '.0f')) if n else '-':>7}")
    say(f"→ 20 çiftin {held}'i testte de aynı günün ortalamasını geçti (n≥30). Rastgele beklenti ≈ 10/20.")
    return rows


def run(T_tr, T_te, feats, horizons, label, min_n):
    months = T_te.index.get_level_values("d").str.slice(0, 7) if "d" in (T_te.index.names or []) \
        else T_te["d"].str.slice(0, 7)
    res = {}
    for hz in horizons:
        tr = T_tr.dropna(subset=[f"ex{hz}"])
        te = T_te.dropna(subset=[f"ex{hz}"])
        mte = months[T_te[f"ex{hz}"].notna().values]
        Xtr, ytr = tr[feats].values, (tr[f"ex{hz}"] > 0).values
        Xte, yte = te[feats].values, (te[f"ex{hz}"] > 0).values
        say(f"\n{label} · ufuk {hz}: ayar seçimi (eğitimin son %25'i doğrulama)")
        dcol = np.asarray(tr.index.get_level_values("d")) if "d" in (tr.index.names or []) else tr["d"].values
        cfg = tune(tr, feats, f"ex{hz}", dcol)
        CHOSEN[hz] = cfg
        t0 = time.time()
        clf = model(cfg).fit(Xtr, ytr)
        p_tr, p_te = clf.predict_proba(Xtr)[:, 1], clf.predict_proba(Xte)[:, 1]
        say(f"\n{'=' * 30} {label} · ufuk {hz} {'=' * 30}")
        say(f"Eğitim {len(tr)} satır · test {len(te)} satır · {time.time() - t0:.0f} sn")
        say(f"AUC (0.50 = yazı-tura): eğitim {roc_auc_score(ytr, p_tr):.3f} · TEST {roc_auc_score(yte, p_te):.3f}")
        say("\nTest döneminde modelin puanına göre 10 dilim (10 = en yüksek puan):")
        deciles(p_te, te[f"fwd{hz}"].values, te[f"exm{hz}"].values, np.asarray(mte))
        base, imp = perm_importance(clf, Xte, yte, feats)
        say("\nGöstergelerin önemi (testte karıştırılınca AUC ne kadar düşüyor):")
        for f, d in sorted(imp.items(), key=lambda x: -x[1])[:15]:
            say(f"  {oz.name(f):45} {d * 1000:+6.1f}  {'█' * max(0, int(d * 2000))}")
        neg = [oz.name(f) for f, d in imp.items() if d <= 0]
        say(f"  Katkısı sıfır/negatif ({len(neg)}): {', '.join(neg[:25])}")
        rows = pair_study(tr, te, feats, hz, min_n)
        res[hz] = dict(clf=clf, imp=imp, pairs=rows, auc=roc_auc_score(yte, p_te), p_te=p_te, te=te)
    return res


def main(mode):
    OUT.mkdir(exist_ok=True)
    D = veri.load_daily()
    if mode == "gunluk":
        say("Veri hazırlanıyor (günlük)…")
        T = oz.build_daily(D, DAILY["train_long"][0], veri.END)
        d = T.index.get_level_values("d")
        tr = T[(d >= DAILY["train"][0]) & (d <= DAILY["train"][1])]
        te = T[(d >= DAILY["test"][0]) & (d <= DAILY["test"][1])]
        # eğitim etiketleri test dönemine taşmasın: son 20 işlem günü atılır
        last = sorted(set(tr.index.get_level_values("d")))[-21]
        tr = tr[tr.index.get_level_values("d") <= last]
        say(f"EĞİTİM {DAILY['train'][0]} → {last} · TEST {DAILY['test'][0]} → {DAILY['test'][1]} "
            f"(son 5 ay hariç) · {T.index.get_level_values('sym').nunique()} hisse")
        res = run(tr, te, oz.FEATURES, (5, 20), "GÜNLÜK (3 yıl)", min_n=150)
        # ek kontrol: aynı test, 10 yıllık eğitim
        trl = T[(d >= DAILY["train_long"][0]) & (d <= last)]
        say(f"\n\n######## EK KONTROL: eğitim 2016 → {last} (10 yıl), aynı test yılı ########")
        for hz in (5, 20):
            a = trl.dropna(subset=[f"ex{hz}"]); b = te.dropna(subset=[f"ex{hz}"])
            clf = model(CHOSEN[hz]).fit(a[oz.FEATURES].values, (a[f"ex{hz}"] > 0).values)
            p = clf.predict_proba(b[oz.FEATURES].values)[:, 1]
            say(f"\nufuk {hz}: TEST AUC {roc_auc_score((b[f'ex{hz}'] > 0).values, p):.3f} "
                f"(3 yıllık eğitimle {res[hz]['auc']:.3f})")
            deciles(p, b[f"fwd{hz}"].values, b[f"exm{hz}"].values,
                    np.asarray(b.index.get_level_values("d").str.slice(0, 7)))
            res[hz]["clf_long"] = clf
        walk_forward(T, oz.FEATURES)
        pd.to_pickle({"res": {hz: {k: v for k, v in r.items() if k not in ("te",)} for hz, r in res.items()},
                      "features": oz.FEATURES}, OUT / "ml_gunluk.pkl")
    else:
        H = veri.load_hourly()
        say("Veri hazırlanıyor (saatlik)…")
        T = oz.build_hourly(H, D, HOURLY["train"][0], veri.END)
        tr = T[(T.d >= HOURLY["train"][0]) & (T.d <= HOURLY["train"][1])]
        te = T[(T.d >= HOURLY["test"][0]) & (T.d <= HOURLY["test"][1])]
        say(f"EĞİTİM {HOURLY['train'][0]} → {HOURLY['train'][1]} · TEST {HOURLY['test'][0]} → {HOURLY['test'][1]} "
            f"· {T.sym.nunique()} hisse · saatlik mum")
        res = run(tr, te, oz.H_FEATURES, (4, 8, "_eod"), "SAATLİK (gün içi)", min_n=400)
    (OUT / f"ml_{mode}.txt").write_text("\n".join(lines), encoding="utf-8")
    return res



# ---------------------------------------------------------------- yürüyen pencere (walk-forward)
def momentum_score(T):
    """Daha önce bulunan 8 koşullu momentum skoru (karşılaştırma için)."""
    return ((T.ma200_slope > 0).astype(int) + (T.r20 > 0.10) + (T.body > 0) + (T.adx > 25) + (T.di > 0)
            + (T.macd_h > 0) + (T.rs60 > 0) + (T.hi52 >= -0.05))


def walk_forward(T, feats, horizons=(5, 20), years=range(2019, 2026), train_years=3):
    """Her test yılı (Temmuz→Haziran) için önceki 3 yılla eğit; ayar her seferinde eğitim içinden seçilir."""
    d = np.asarray(T.index.get_level_values("d"))
    say(f"\n\n######## YÜRÜYEN PENCERE: her yıl, önceki {train_years} yılla eğit → sonraki 1 yılda test ########")
    agg = {}
    for hz in horizons:
        say(f"\n--- ufuk {hz} gün ---")
        say(f"{'test yılı':>21} | {'ML AUC':>6} {'mom. AUC':>8} | {'ML en iyi %10':>13} {'ML en kötü %10':>14} | "
            f"{'skor≥6':>8} {'skor≤2':>8}")
        imps, rows = [], []
        for y in years:
            te_a, te_b = f"{y}-07-01", (f"{y + 1}-06-30" if y + 1 < 2026 else veri.END)
            tr_a = f"{y - train_years}-07-01"
            days = np.unique(d[(d >= tr_a) & (d < te_a)])
            tr_b = days[-(hz + 1)]                                   # etiket sızıntısı olmasın
            mtr, mte = (d >= tr_a) & (d <= tr_b), (d >= te_a) & (d <= te_b)
            tr, te = T[mtr].dropna(subset=[f"ex{hz}"]), T[mte].dropna(subset=[f"ex{hz}"])
            dtr = np.asarray(tr.index.get_level_values("d"))
            cut = np.unique(dtr)[int(len(np.unique(dtr)) * 0.75)]
            best = None
            for cfg in GRID[1:]:
                c0 = model(cfg).fit(tr[feats].values[dtr < cut], tr[f"ex{hz}"].values[dtr < cut] > 0)
                a = roc_auc_score(tr[f"ex{hz}"].values[dtr >= cut] > 0,
                                  c0.predict_proba(tr[feats].values[dtr >= cut])[:, 1])
                best = max(best or (a, cfg), (a, cfg), key=lambda x: x[0])
            clf = model(best[1]).fit(tr[feats].values, tr[f"ex{hz}"].values > 0)
            y_te = te[f"ex{hz}"].values > 0
            p = clf.predict_proba(te[feats].values)[:, 1]
            ms = momentum_score(te).values
            auc, mauc = roc_auc_score(y_te, p), roc_auc_score(y_te, ms + 1e-6 * np.random.default_rng(0).random(len(ms)))
            r = pd.Series(p).rank(pct=True).values
            exm = te[f"exm{hz}"].values
            top, bot = exm[r > 0.9].mean(), exm[r <= 0.1].mean()
            hi, lo = exm[ms >= 6].mean(), exm[ms <= 2].mean()
            rows.append((auc, mauc, top, bot, hi, lo))
            say(f"{te_a} → {te_b} | {auc:>6.3f} {mauc:>8.3f} | {pct(top):>13} {pct(bot):>14} | {pct(hi):>8} {pct(lo):>8}")
            _, imp = perm_importance(clf, te[feats].values, y_te, feats, reps=2)
            imps.append(imp)
        R = np.array(rows)
        say(f"{'ORTALAMA':>21} | {R[:, 0].mean():>6.3f} {R[:, 1].mean():>8.3f} | {pct(R[:, 2].mean()):>13} "
            f"{pct(R[:, 3].mean()):>14} | {pct(R[:, 4].mean()):>8} {pct(R[:, 5].mean()):>8}")
        say(f"ML en iyi %10 ortalamayı {int((R[:, 2] > 0).sum())}/{len(R)} yılda geçti · "
            f"momentum skoru≥6 {int((R[:, 4] > 0).sum())}/{len(R)} yılda geçti")
        I = pd.DataFrame(imps)
        say("\nGöstergelerin önemi — 7 test yılının ortalaması ve kaç yılda pozitif katkı verdiği:")
        for f in I.mean().sort_values(ascending=False).index[:15]:
            say(f"  {oz.name(f):45} {I[f].mean() * 1000:+6.1f}   {int((I[f] > 0).sum())}/{len(I)} yıl")
        agg[hz] = dict(R=R, I=I)
    return agg


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "gunluk")
