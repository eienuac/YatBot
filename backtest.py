"""Geçmiş veride test.

1) Strateji testi: /alim kurallarının 'uygun' dediği her günde alım yapılmış gibi
   işlem simüle edilir: giriş = ERTESİ GÜNÜN AÇILIŞI, çıkış = iz süren stop veya süre dolumu.
2) Koşul testi: /kosul koşulları her oluştuğunda fiyatın 5/10/20 gün sonra ne yaptığı (ertesi gün açılışından).

İleriye bakma yok: i. günün kararı sadece i. güne kadarki veriyle verilir. Sinyal ancak gün kapandıktan
sonra görülebildiği için (BIST verisi ayrıca ~15 dk gecikmeli) o günün kapanışından almak mümkün değildir;
en erken ertesi günün açılışında alınır. Açılış stopun altındaysa işleme girilmez."""
import re
from datetime import datetime

import analysis
from data import fmt
import strategy
from strategy import WARMUP, Prepared, setup_at

COMMISSION = 0.002     # alış + satış toplam (%0.2)
HORIZONS = (5, 10, 20)


def _date(ts):
    return datetime.fromtimestamp(ts).strftime("%d.%m.%Y")


def simulate(c, exit_mode="iz", bench=None, max_hold=None, kind="geri", market_filter=False):
    trail = strategy.SHORT_TRAIL_ATR if kind == "kisa" else strategy.TRAIL_ATR
    if kind == "kisa":
        max_hold = max_hold or strategy.SHORT_MAX_HOLD
    """Strateji işlemleri listesi.
    kind 'geri': /alim geri çekilme kurulumu · 'kirilim': yükselen trendde 55 günlük zirve kırılımı.
    exit_mode 'iz': iz süren stop (en yüksek kapanış - TRAIL_ATR*ATR), hedef yok.
    exit_mode 'sabit': stop veya ilk direnç (hedef), en fazla 40 gün (sadece geri çekilme)."""
    P = Prepared(c, bench, market_filter)
    o, h, l, cl = c["o"], c["h"], c["l"], c["c"]
    max_hold = max_hold or (strategy.MAX_HOLD if exit_mode == "iz" else 40)
    trades, i, n = [], WARMUP, len(cl)
    while i < n - 1:
        if kind in ("kirilim", "kisa"):
            st = strategy.breakout_at(P, i) if kind == "kirilim" else strategy.short_at(P, i)
            ok, stop0, tgt0 = st.ok, st.stop, None
        else:
            st = setup_at(P, i)
            ok, stop0, tgt0 = st.verdict == "uygun", st.stop, st.target
        if not ok or not stop0 or stop0 >= cl[i]:
            i += 1
            continue
        e = i + 1                      # giriş günü: sinyalden sonraki gün, açılıştan
        entry = o[e]
        if entry <= stop0:             # açılış stopun altında (aşağı boşluk): alınmaz
            i += 1
            continue
        stop, hi_close = stop0, entry
        target = tgt0 or entry + 2 * (entry - stop0)  # sabit modda üstte direnç yoksa 2R
        exit_price, reason, j = None, None, e
        for j in range(e, min(e + max_hold, n)):
            if l[j] <= stop:  # aynı mumda ikisi de olursa temkinli olup stop sayılır
                # giriş günü açılıştan alındı (açılış > stop), stopa sonra değdi → stop fiyatı
                exit_price = stop if j == e else min(stop, o[j])
                reason = "stop" if stop <= stop0 else "iz stop"
                break
            if exit_mode == "sabit" and h[j] >= target:
                exit_price, reason = (target if j == e else max(target, o[j])), "hedef"
                break
            if exit_mode == "iz" and P.atr[j] is not None:  # gün sonu güncelleme, ertesi gün geçerli
                hi_close = max(hi_close, cl[j])
                stop = max(stop, hi_close - trail * P.atr[j])
        if exit_price is None:
            exit_price = cl[j]
            reason = "açık" if j == n - 1 and j - e + 1 < max_hold else "süre"
        ret = exit_price / entry - 1 - (COMMISSION if reason != "açık" else 0)
        trades.append({"i": i, "j": j, "entry": entry, "exit": exit_price, "reason": reason,
                       "ret": ret, "r": (exit_price - entry) / (entry - stop0),
                       "date": _date(c["t"][i]), "days": j - e + 1, "stop": stop})
        i = j + 1  # pozisyon kapanmadan yeni işleme girme
    return trades


def _summary(trades):
    closed = [t for t in trades if t["reason"] != "açık"]
    if not closed:
        return None
    total = 1.0
    for t in closed:
        total *= 1 + t["ret"]
    return {"n": len(closed), "win": sum(t["ret"] > 0 for t in closed) / len(closed),
            "avg": sum(t["ret"] for t in closed) / len(closed), "total": total - 1,
            "days": sum(t["days"] for t in closed) / len(closed), "closed": closed}


def _section(title, trades, bh=None, compare=None):
    s = _summary(trades)
    out = [title]
    if not s:
        return out + ["Bu dönemde hiç sinyal oluşmadı."], 0
    closed = s["closed"]
    best = max(closed, key=lambda t: t["ret"])
    worst = min(closed, key=lambda t: t["ret"])
    by = {k: sum(t["reason"] == k for t in closed) for k in ("stop", "iz stop", "süre")}
    out += [f"İşlem: {s['n']} (ilk stop {by['stop']} · iz stop {by['iz stop']} · süre {by['süre']}) · "
            f"kazanma %{s['win'] * 100:.0f}",
            f"Ortalama işlem: %{s['avg'] * 100:+.2f} · art arda toplam: %{s['total'] * 100:+.1f} · "
            f"ort. süre {s['days']:.0f} gün",
            f"En iyi: %{best['ret'] * 100:+.1f} ({best['date']}) · en kötü: %{worst['ret'] * 100:+.1f} ({worst['date']})"]
    if compare:
        out.append(compare)
    out.append("Son işlemler:")
    for t in closed[-4:]:
        icon = "🟢" if t["ret"] > 0 else "🔴"
        out.append(f"{icon} {t['date']} · {fmt(t['entry'])} → {fmt(t['exit'])} "
                   f"(%{t['ret'] * 100:+.1f}, {t['reason']}, {t['days']}g)")
    open_t = [t for t in trades if t["reason"] == "açık"]
    if open_t:
        t = open_t[0]
        out.append(f"⏳ Açık işlem: {t['date']} girişli, şu an %{t['ret'] * 100:+.1f}, güncel stop {fmt(t['stop'])}")
    return out, s["n"]


def strategy_report(name, c, bench=None, market_filter=False) -> str:
    cl = c["c"]
    if len(cl) <= WARMUP + 20:
        return short_history_msg(name, len(cl), WARMUP + 21)
    start, end = WARMUP, len(cl) - 1
    bh = (cl[end] / cl[start] - 1) * 100
    out = [f"🧪 {name} · strateji backtest",
           f"Dönem: {_date(c['t'][start])} – {_date(c['t'][end])} ({end - start} mum) · al-ve-tut %{bh:+.1f}",
           f"Giriş sinyalden sonraki gün açılışta · çıkış iz süren stop ({strategy.TRAIL_ATR:g} ATR), en fazla {strategy.MAX_HOLD} gün · "
           f"komisyon %{COMMISSION * 100:g}", ""]
    pull = simulate(c, "iz", bench, kind="geri", market_filter=market_filter)
    compare = None
    if market_filter:
        nof = _summary(simulate(c, "iz", bench, kind="geri"))
        if nof:
            compare = (f"Karşılaştırma, piyasa filtresi olmadan: {nof['n']} işlem · kazanma %{nof['win'] * 100:.0f} · "
                       f"ort %{nof['avg'] * 100:+.2f} · toplam %{nof['total'] * 100:+.1f}")
    sec, n1 = _section("📉 Geri çekilme (/alim" + (" + piyasa filtresi)" if market_filter else ")"), pull,
                       compare=compare)
    out += sec + [""]
    sec, n2 = _section("🚀 Günlük hacimli kırılım (/kirilim, sadece yükselen trend)", simulate(c, "iz", bench, kind="kirilim"))
    out += sec + [""]
    sec, n3 = _section(f"⚡ Kısa vade (/kisa: 20g zirve + hacim, {strategy.SHORT_TRAIL_ATR:g} ATR stop, "
                       f"en fazla {strategy.SHORT_MAX_HOLD} gün)", simulate(c, "iz", bench, kind="kisa"))
    out += sec
    n2 += n3
    out += _caveats(n1 + n2)
    return "\n".join(out)


def cond_warmup(conds) -> int:
    """Koşulların ihtiyaç duyduğu ısınma süresi: en uzun ortalama (ör. ma200 → 200) veya en az 60 gün
    (RSI, MACD, ADX, Bollinger, stokastik için yeterli)."""
    n = 60
    for x in conds:
        for side in (x["l"], x["r"]):
            m = re.fullmatch(r"e?ma(\d+)", str(side))
            if m:
                n = max(n, int(m[1]) + 10)
    return n


def short_history_msg(name, n_have, n_need, conds_ok=True):
    out = (f"⚠️ {name} için {n_have} günlük geçmiş var, bu test için en az {n_need} gün gerekiyor "
           f"(~{n_need - n_have} işlem günü sonra yapılabilir).")
    if conds_ok:
        out += ("\nStratejiler (geri çekilme, kırılım, kısa vade) 200 günlük ortalamaya baktığı için uzun geçmiş ister; "
                "yeni halka arz olan hisselerde bunun yerine koşul testi yapabilirsin, ör. rsi<30 veya fiyat>ma50.")
    return out


def conditions_report(name, c, conds) -> str:
    cl = c["c"]
    warm = cond_warmup(conds)
    if len(cl) <= warm + 20:
        return short_history_msg(name, len(cl), warm + 21, conds_ok=False)
    signals, prev = [], False
    for i in range(warm, len(cl)):
        sub = {k: v[max(0, i - analysis.LOOKBACK + 1):i + 1] for k, v in c.items()}
        met = analysis.conditions_met(sub, conds)
        if met and not prev:
            signals.append(i)
        prev = bool(met)
    txt = " VE ".join(analysis.cond_text(x) for x in conds)
    out = [f"🧪 {name} · koşul backtest", f"Koşul: {txt}",
           f"Dönem: {_date(c['t'][warm])} – {_date(c['t'][-1])}",
           f"Koşulun yeni oluştuğu gün sayısı: {len(signals)}", ""]
    if not signals:
        out.append("Bu dönemde koşul hiç oluşmadı.")
        return "\n".join(out + _caveats(0))
    out.append("Sinyalden sonra fiyat ne yaptı? (ertesi gün açılışından alınsaydı; rastgele bir günle karşılaştırmalı)")
    op = c["o"]
    for hz in HORIZONS:   # giriş i+1 açılışı, çıkış i+hz kapanışı (sinyal günü kapanışından alınamaz)
        rets = [cl[i + hz] / op[i + 1] - 1 for i in signals if i + hz < len(cl) and op[i + 1]]
        base = [cl[i + hz] / op[i + 1] - 1 for i in range(warm, len(cl) - hz) if op[i + 1]]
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
        after = (f"20g sonra %{(cl[i + hz] / op[i + 1] - 1) * 100:+.1f}" if i + hz < len(cl) and op[i + 1]
                 else "20 gün dolmadı")
        out.append(f"• {_date(c['t'][i])} · {fmt(cl[i])} → {after}")
    out += _caveats(len(signals))
    return "\n".join(out)


def _caveats(n):
    out = [""]
    if n < 10:
        out.append(f"⚠️ Sadece {n} örnek var: istatistiksel olarak anlamlı sonuç için çok az.")
    out.append("ℹ️ Kayma ve vergi dahil değildir. Geçmiş performans geleceği garanti etmez.")
    return out
