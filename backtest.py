"""Geçmiş veride test.

1) Strateji testi: /alim kurallarının 'uygun' dediği her günde alım yapılmış gibi
   işlem simüle edilir: giriş = o günün kapanışı, çıkış = stop, hedef veya süre dolumu.
2) Koşul testi: /kosul koşulları her oluştuğunda fiyatın 5/10/20 gün sonra ne yaptığı.

İleriye bakma yok: i. günün kararı sadece i. güne kadarki veriyle verilir."""
from datetime import datetime

import analysis
from data import fmt
from strategy import WARMUP, Prepared, setup_at

MAX_HOLD = 40          # en fazla kaç gün pozisyonda kalınır
HORIZONS = (5, 10, 20)


def _date(ts):
    return datetime.fromtimestamp(ts).strftime("%d.%m.%Y")


def simulate(c, max_hold=MAX_HOLD):
    """Strateji işlemleri listesi."""
    P = Prepared(c)
    o, h, l, cl = c["o"], c["h"], c["l"], c["c"]
    trades, i, n = [], WARMUP, len(cl)
    while i < n - 1:
        st = setup_at(P, i)
        if st.verdict != "uygun" or not st.stop or st.stop >= cl[i]:
            i += 1
            continue
        entry, stop = cl[i], st.stop
        target = st.target or entry + 2 * (entry - stop)  # üstte direnç yoksa 2R
        exit_price, reason, j = None, None, i
        for j in range(i + 1, min(i + 1 + max_hold, n)):
            if l[j] <= stop:  # aynı mumda ikisi de olursa temkinli olup stop sayılır
                exit_price, reason = min(stop, o[j]), "stop"
                break
            if h[j] >= target:
                exit_price, reason = max(target, o[j]), "hedef"
                break
        if exit_price is None:
            exit_price = cl[j]
            reason = "açık" if j == n - 1 and j - i < max_hold else "süre"
        trades.append({"i": i, "j": j, "entry": entry, "exit": exit_price, "reason": reason,
                       "ret": exit_price / entry - 1, "r": (exit_price - entry) / (entry - stop),
                       "date": _date(c["t"][i]), "days": j - i})
        i = j + 1  # pozisyon kapanmadan yeni işleme girme
    return trades


def strategy_report(name, c) -> str:
    cl = c["c"]
    if len(cl) <= WARMUP + 20:
        return f"⚠️ {name} için yeterli geçmiş yok (en az ~220 gün gerekir)."
    trades = simulate(c)
    start, end = WARMUP, len(cl) - 1
    bh = (cl[end] / cl[start] - 1) * 100
    out = [f"🧪 {name} · /alim stratejisi backtest",
           f"Dönem: {_date(c['t'][start])} – {_date(c['t'][end])} ({end - start} mum)",
           f"Kurallar: giriş kapanışta, stop desteğin altı, hedef ilk direnç, en fazla {MAX_HOLD} gün", ""]
    closed = [t for t in trades if t["reason"] != "açık"]
    if not closed:
        out.append("Bu dönemde strateji hiç 'alıma uygun' sinyali üretmedi.")
    else:
        wins = [t for t in closed if t["ret"] > 0]
        total = 1.0
        for t in closed:
            total *= 1 + t["ret"]
        avg = sum(t["ret"] for t in closed) / len(closed) * 100
        avg_r = sum(t["r"] for t in closed) / len(closed)
        best = max(closed, key=lambda t: t["ret"])
        worst = min(closed, key=lambda t: t["ret"])
        by = {k: sum(t["reason"] == k for t in closed) for k in ("hedef", "stop", "süre")}
        out += [f"İşlem sayısı: {len(closed)} (hedef {by['hedef']} · stop {by['stop']} · süre doldu {by['süre']})",
                f"Kazanma oranı: %{len(wins) / len(closed) * 100:.0f}",
                f"Ortalama işlem: %{avg:+.2f} · ortalama {avg_r:+.2f}R",
                f"Toplam (işlemler art arda): %{(total - 1) * 100:+.1f}",
                f"Al-ve-tut aynı dönemde: %{bh:+.1f}",
                f"En iyi: %{best['ret'] * 100:+.1f} ({best['date']}) · en kötü: %{worst['ret'] * 100:+.1f} ({worst['date']})",
                f"Ortalama süre: {sum(t['days'] for t in closed) / len(closed):.0f} gün",
                "", "Son işlemler:"]
        for t in closed[-6:]:
            icon = "🟢" if t["ret"] > 0 else "🔴"
            out.append(f"{icon} {t['date']} · {fmt(t['entry'])} → {fmt(t['exit'])} "
                       f"(%{t['ret'] * 100:+.1f}, {t['reason']}, {t['days']}g)")
    open_t = [t for t in trades if t["reason"] == "açık"]
    if open_t:
        t = open_t[0]
        out.append(f"\n⏳ Açık işlem: {t['date']} girişli, şu an %{t['ret'] * 100:+.1f}")
    out += _caveats(len(closed))
    return "\n".join(out)


def conditions_report(name, c, conds) -> str:
    cl = c["c"]
    if len(cl) <= WARMUP + 20:
        return f"⚠️ {name} için yeterli geçmiş yok."
    signals, prev = [], False
    for i in range(WARMUP, len(cl)):
        sub = {k: v[max(0, i - analysis.LOOKBACK + 1):i + 1] for k, v in c.items()}
        met = analysis.conditions_met(sub, conds)
        if met and not prev:
            signals.append(i)
        prev = bool(met)
    txt = " VE ".join(analysis.cond_text(x) for x in conds)
    out = [f"🧪 {name} · koşul backtest", f"Koşul: {txt}",
           f"Dönem: {_date(c['t'][WARMUP])} – {_date(c['t'][-1])}",
           f"Koşulun yeni oluştuğu gün sayısı: {len(signals)}", ""]
    if not signals:
        out.append("Bu dönemde koşul hiç oluşmadı.")
        return "\n".join(out + _caveats(0))
    out.append("Sinyalden sonra fiyat ne yaptı? (rastgele bir günle karşılaştırmalı)")
    for hz in HORIZONS:
        rets = [cl[i + hz] / cl[i] - 1 for i in signals if i + hz < len(cl)]
        base = [cl[i + hz] / cl[i] - 1 for i in range(WARMUP, len(cl) - hz)]
        if not rets:
            continue
        up = sum(r > 0 for r in rets) / len(rets) * 100
        b_avg = sum(base) / len(base) * 100
        b_up = sum(r > 0 for r in base) / len(base) * 100
        out.append(f"{hz} gün sonra: ort. %{sum(rets) / len(rets) * 100:+.2f}, yükselme oranı %{up:.0f} "
                   f"(n={len(rets)}) · rastgele gün: %{b_avg:+.2f}, %{b_up:.0f}")
    out += ["", "Son sinyaller:"]
    for i in signals[-6:]:
        hz = 20
        after = f"20g sonra %{(cl[i + hz] / cl[i] - 1) * 100:+.1f}" if i + hz < len(cl) else "20 gün dolmadı"
        out.append(f"• {_date(c['t'][i])} · {fmt(cl[i])} → {after}")
    out += _caveats(len(signals))
    return "\n".join(out)


def _caveats(n):
    out = [""]
    if n < 10:
        out.append(f"⚠️ Sadece {n} örnek var: istatistiksel olarak anlamlı sonuç için çok az.")
    out.append("ℹ️ Komisyon, kayma ve vergi dahil değildir. Geçmiş performans geleceği garanti etmez.")
    return out
