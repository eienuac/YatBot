"""Formasyonlar gerçekten işe yarıyor mu? Olay çalışması (event study).

    python research/formasyon_calismasi.py          # tablo → research/out/formasyon.txt
    python research/formasyon_calismasi.py ornek    # her formasyondan örnek grafikler → research/out/formasyon_*.png

Her formasyonun onay (kırılım) gününden sonra: alış ertesi gün açılış, 5/10/20 gün sonra kapanış.
Ölçü 1 — "fark": aynı gün 77 hissenin ortalamasına göre fazla getiri (piyasanın yönünü ayıklar).
Ölçü 2 — "trend düzeltmeli fark": aynı momentum skoru (0-8) ve aynı MA200 tarafındaki sıradan günlere göre fark.
         Yani "formasyon, zaten bildiğimiz trend/momentumun ötesinde bir şey söylüyor mu?"
t: aylık kümelenmiş t-istatistiği (aynı ayda çok olay varsa şişmesin diye). |t| ≥ 2 ≈ anlamlı.
Dönemler: ANA = 2023-07 → 2026-06 (son 3 yıl, son 5 ay hariç) · ÖNCE = 2015-01 → 2023-06 (bağımsız kontrol)
· TÜMÜ = ikisi birlikte (daha çok olay, daha güçlü test). Bir formasyona "çalışıyor" demek için ANA ve ÖNCE'de aynı yön şart.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import formasyonlar as fm  # noqa: E402
import ml_calismasi as mc  # noqa: E402
import ozellikler as oz  # noqa: E402
import veri  # noqa: E402

OUT = Path(__file__).resolve().parent / "out"
PERIODS = {"ANA (2023-07→2026-06)": ("2023-07-01", veri.END), "ÖNCE (2015→2023-06)": ("2015-01-01", "2023-06-30"),
           "TÜMÜ (2015→2026-06)": ("2015-01-01", veri.END)}
HZ = (5, 10, 20)


def tstat_month(x, months):
    s = pd.Series(x).groupby(np.asarray(months)).mean()
    if len(s) < 4 or s.std() == 0:
        return np.nan
    return s.mean() / (s.std() / np.sqrt(len(s)))


def main():
    OUT.mkdir(exist_ok=True)
    D = veri.load_daily()
    print("Özellikler ve etiketler hazırlanıyor…")
    T = oz.build_daily(D, "2015-01-01", veri.END, horizons=HZ)
    T["ms"] = mc.momentum_score(T).values
    T["above"] = (T.c_ma200 > 0).values
    print("Formasyonlar aranıyor…")
    events = []
    for sym, c in D.items():
        if sym == "XU100.IS":
            continue
        for name, evs in fm.detect_all(c).items():
            for i, info in evs:
                events.append((c["d"][i], sym, name, info))
    E = pd.DataFrame(events, columns=["d", "sym", "name", "info"])
    E = E.join(T, on=["d", "sym"], how="inner")
    lines = []

    def say(s=""):
        print(s)
        lines.append(s)

    say(__doc__.split("\n\n")[1])
    for pname, (a, b) in PERIODS.items():
        dT = T.index.get_level_values("d")
        Tp = T[(dT >= a) & (dT <= b)]
        Ep = E[(E.d >= a) & (E.d <= b)]
        # trend düzeltmesi için hücre ortalamaları (aynı dönem)
        cell = {hz: Tp.groupby(["ms", "above"])[f"exm{hz}"].mean() for hz in HZ}
        base_win = {hz: (Tp[f"fwd{hz}"] > 0).mean() for hz in HZ}
        say(f"\n{'#' * 20} {pname} · rastgele gün kazanma: 5g %{base_win[5] * 100:.0f} · 10g %{base_win[10] * 100:.0f} · "
            f"20g %{base_win[20] * 100:.0f} {'#' * 20}")
        say(f"{'formasyon':32} {'yön':>4} {'olay':>5} | {'5g fark':>8} {'10g fark':>9} {'20g fark':>9} {'t(20g)':>7} | "
            f"{'20g kazanma':>11} | {'trend düzeltmeli 20g':>20} {'t':>5} | sonuç")
        for name in sorted(Ep.name.unique(), key=lambda x: (x not in fm.BULLISH, x)):
            g = Ep[Ep.name == name].dropna(subset=["exm20"])
            if len(g) < 10:
                say(f"{name:32} {'↑' if name in fm.BULLISH else '↓':>4} {len(g):>5} | çok az olay")
                continue
            months = g.d.str.slice(0, 7)
            fx = {hz: g[f"exm{hz}"].mean() for hz in HZ}
            adj = g["exm20"].values - np.array([cell[20].get((m, ab), 0) for m, ab in zip(g.ms, g.above)])
            t20, ta = tstat_month(g["exm20"].values, months), tstat_month(adj, months)
            win = (g["fwd20"] > 0).mean()
            sign = 1 if name in fm.BULLISH else -1
            if sign * adj.mean() > 0 and sign * ta >= 2:
                verdict = "✅ işe yarıyor (trendin ötesinde)"
            elif sign * fx[20] > 0 and sign * t20 >= 2:
                verdict = "➖ yönü doğru ama trendden fazlası yok"
            elif (sign * fx[20] < 0 and sign * t20 <= -2) or sign * ta <= -2:
                verdict = "❌ TERS çalışıyor (beklenenin tersi)"
            else:
                verdict = "➖ anlamsız (şansla ayırt edilemiyor)"
            say(f"{name:32} {'↑' if sign > 0 else '↓':>4} {len(g):>5} | {mc.pct(fx[5]):>8} {mc.pct(fx[10]):>9} "
                f"{mc.pct(fx[20]):>9} {t20:>7.1f} | {'%' + format(win * 100, '.0f'):>6} (%{base_win[20] * 100:.0f}) | "
                f"{mc.pct(adj.mean()):>20} {ta:>5.1f} | {verdict}")
    (OUT / "formasyon.txt").write_text("\n".join(lines), encoding="utf-8")
    E.drop(columns=["info"]).to_pickle(OUT / "formasyon_olaylar.pkl")
    return E


def examples(n_each=3):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    D = veri.load_daily()
    found = {}
    for sym, c in D.items():
        if sym == "XU100.IS":
            continue
        for name, evs in fm.detect_all(c).items():
            for i, info in evs:
                if c["d"][i] >= "2023-07-01" and len(found.setdefault(name, [])) < n_each:
                    found[name].append((sym, i, info))
    OUT.mkdir(exist_ok=True)
    for name, items in found.items():
        fig, axes = plt.subplots(1, len(items), figsize=(6 * len(items), 3.6))
        for ax, (sym, i, info) in zip(np.atleast_1d(axes), items):
            c = D[sym]
            a, b = max(0, i - 130), min(len(c["c"]), i + 25)
            x = range(a, b)
            ax.vlines(x, [c["l"][k] for k in x], [c["h"][k] for k in x], color="#999", lw=0.8)
            ax.plot(x, [c["c"][k] for k in x], color="#5b3fd6", lw=1.2)
            ax.axvline(i, color="green" if name in fm.BULLISH else "red", ls="--", lw=1)
            for key in ("p", "H", "L", "pole", "flag"):
                if key in info and isinstance(info[key], tuple):
                    for k in info[key]:
                        ax.plot(k, c["c"][k], "o", color="orange", ms=4)
            if "neck" in info:
                n1, y1, n2, y2 = info["neck"]
                ax.plot([n1, i], [y1, fm._line(n1, y1, n2, y2, i)], color="orange", lw=1)
            for key in ("L", "b", "R"):
                if key in info and isinstance(info[key], (int, np.integer)):
                    ax.plot(info[key], c["c"][info[key]], "o", color="orange", ms=4)
            ax.set_title(f"{sym.replace('.IS', '')} · onay {c['d'][i]}", fontsize=9)
            ax.tick_params(labelsize=7)
        fig.suptitle(name)
        fig.tight_layout()
        safe = "".join(ch for ch in name if ch.isalnum())[:20]
        fig.savefig(OUT / f"formasyon_{safe}.png", dpi=80)
        plt.close(fig)
    print("Örnekler:", ", ".join(f"{k} ({len(v)})" for k, v in found.items()))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "ornek":
        examples()
    else:
        main()
