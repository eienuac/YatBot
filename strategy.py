"""Destek/direnç tespiti ve 'trendde desteğe geri çekilme' alım kurulumu.

Tüm hesaplar i. muma kadar olan veriyi kullanır (ileriye bakmaz), böylece
canlı /alim ve /backtest birebir aynı kuralları çalıştırır."""
from dataclasses import dataclass, field
from datetime import datetime

from data import fmt
from indicators import (adx_series, atr_series, macd_series, pivots, prev_max_series, rsi_series,
                        sma_series, stoch_series)

PIVOT_K = 5          # tepe/dip için iki yanda bakılan mum sayısı
SR_LOOKBACK = 250    # destek/direnç için geriye bakılan mum (~1 yıl)
WARMUP = 200         # MA200 için gereken minimum mum

# ---- kurallar (değiştirmek istersen burası) ----
MAX_SUPPORT_DIST_ATR = 1.5   # fiyat desteğe en fazla 1.5 ATR uzaklıkta olmalı
MAX_RSI = 55                 # RSI bu değerin altında olmalı (aşırı ısınmamış)
MIN_RR = 2.0                 # risk/getiri en az 1:2
STOP_BUFFER_ATR = 0.5        # stop = destek - 0.5 ATR
MIN_TOUCHES = 1              # alım şartında kullanılacak desteğin en az temas sayısı
TRAIL_ATR = 2.5              # çıkış: iz süren stop = en yüksek kapanış - 2.5 ATR (sadece yukarı gider)
MAX_HOLD = 60                # en fazla kaç gün pozisyonda kalınır (backtest)
RS_DAYS = 63                 # göreceli güç: son ~3 ay

# ---- piyasa filtresi (sadece BIST, endeks = BIST 100) ----
# 4 yıllık testte bu iki durumda geri çekilme sinyalleri tutarlı şekilde kötü sonuç verdi.
MKT_MAX_MOM = 0.144          # BIST 100 son 3 ayda en fazla %14.4 yükselmiş olmalı
MKT_DATA_MISSING = (None, "BIST 100 verisi eksik; piyasa filtresi hesaplanamadı.")
MKT_MAX_ADX = 29.1           # BIST 100 ADX(14) en fazla 29.1 (aşırı tek yönlü piyasa değil)

# ---- kırılım stratejisi (sadece yükselen trendde) ----
BO_LOOKBACK = 55             # son 55 günün en yüksek fiyatı aşılmalı
BO_VOL = 1.5                 # hacim, 20 günlük ortalamanın en az 1.5 katı
BO_STOP_ATR = 2.0            # başlangıç stopu = kapanış - 2 ATR

PARTIAL_R = 1.5              # kısmi kâr: fiyat giriş + 1.5 x risk'e gelince yarısını sat

# ---- kısa vade modu: 20 günlük zirve + hacim, sıkı iz süren stop, en fazla 10 gün ----
# 3 yıllık testte (BIST 77 hisse + 22 coin) iki piyasada ve iki dönemde de kârlı çıkan tek kısa vade yöntemi.
SHORT_LOOKBACK = 20
SHORT_VOL = 1.5
SHORT_TRAIL_ATR = 1.5        # başlangıç stopu ve iz süren stop: 1.5 ATR
SHORT_MAX_HOLD = 10

REGIMES = {
    "yukselen": ("📈 Yükselen trend", "Testlerde işe yarayan: geri çekilme ve kırılım."),
    "yatay": ("↔️ Yatay piyasa", "Testlerde hiçbir alım stratejisi bu grafikte belirgin avantaj sağlamadı."),
    "karisik": ("🔀 Karışık", "Trend zayıf veya yön değiştiriyor; sinyaller daha az güvenilir."),
    "dusen": ("📉 Düşen trend", "Testlerde hiçbir alım stratejisi güvenilir çıkmadı; beklemek daha iyi."),
}


def _day(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


class Prepared:
    """Göstergeleri tüm seri için bir kez hesaplar (hepsi nedenseldir: i. değer sadece <=i kullanır).
    bench: karşılaştırma için endeks mumları (BIST için XU100, kripto için BTC)."""
    def __init__(self, c, bench=None, market_filter=False):
        self.c = c
        self.bench = None
        if bench and bench.get("c"):
            days = [_day(t) for t in bench["t"]]
            b_adx = adx_series(bench["h"], bench["l"], bench["c"])[0] if bench.get("h") else None
            self.bench = (days, bench["c"], {d: k for k, d in enumerate(days)}, b_adx)
        self.market_filter = market_filter
        h, l, cl, v = c["h"], c["l"], c["c"], c["v"]
        self.adx, self.pdi, self.mdi = adx_series(h, l, cl)
        self.hh = prev_max_series(h, BO_LOOKBACK)
        self.hh20 = prev_max_series(h, SHORT_LOOKBACK)
        self.ma50, self.ma200 = sma_series(cl, 50), sma_series(cl, 200)
        self.rsi = rsi_series(cl)
        self.atr = atr_series(h, l, cl)
        self.k, self.d = stoch_series(h, l, cl)
        self.hist = macd_series(cl)[2]
        self.vavg = sma_series(v, 20)
        self.piv = pivots(h, l, PIVOT_K)


def levels_at(P: Prepared, i: int):
    """i. mumdaki (destekler, dirençler) listeleri; en yakın önce.
    Her seviye: {'price', 'touches'}. Yakın tepe/dipler tek seviyede birleştirilir."""
    atr, price = P.atr[i], P.c["c"][i]
    if atr is None:
        return [], []
    pts = sorted(p for j, _, p in P.piv if i - SR_LOOKBACK <= j and j + PIVOT_K <= i)
    tol = max(0.6 * atr, price * 0.005)
    clusters = []
    for p in pts:  # sıralı noktalar; kümenin ortalamasına yakınsa aynı seviye (zincirleme yayılmayı önler)
        if clusters and p - sum(clusters[-1]) / len(clusters[-1]) <= tol:
            clusters[-1].append(p)
        else:
            clusters.append([p])
    levels = [{"price": sum(g) / len(g), "touches": len(g)} for g in clusters]
    sup = sorted((x for x in levels if x["price"] < price), key=lambda x: -x["price"])
    res = sorted((x for x in levels if x["price"] >= price), key=lambda x: x["price"])
    return sup, res


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    required: bool
    info: bool = False   # sadece bilgi: karara etki etmez


def rel_strength(P: Prepared, i: int):
    """(hisse getirisi, endeks getirisi) son RS_DAYS mumda, hesaplanamazsa None."""
    if P.bench is None or i < RS_DAYS:
        return None
    days, bc, pos, _ = P.bench
    k = pos.get(_day(P.c["t"][i]))
    if k is None or k < RS_DAYS:
        return None
    cl = P.c["c"]
    return cl[i] / cl[i - RS_DAYS] - 1, bc[k] / bc[k - RS_DAYS] - 1


@dataclass
class Setup:
    verdict: str                     # uygun | teyit | izle | yok | veri
    price: float = 0.0
    checks: list = field(default_factory=list)
    supports: list = field(default_factory=list)
    resistances: list = field(default_factory=list)
    stop: float | None = None
    target: float | None = None
    rr: float | None = None
    regime: str | None = None
    market: tuple | None = None   # (True: uygun, False: bekle, None: veri eksik; açıklama)
    short: object = None          # kısa vade sinyali (Breakout), taramada doldurulur
    warn: list = field(default_factory=list)   # bilgi uyarıları (karara etki etmez)
    mom: object = None            # Momentum skoru (bilgi; sıralama ve uyarı için)


LABELS = {
    "uygun": "✅ ALIMA UYGUN (kurallara göre)",
    "teyit": "🟡 KURULUM HAZIR · dönüş teyidi bekleniyor",
    "izle": "🟠 İZLEMEDE · 1 ana şart eksik",
    "piyasa": "🟡 KURALLAR TAMAM · piyasa filtresi 'bekle' diyor",
    "yok": "❌ ALIMA UYGUN DEĞİL",
    "veri": "❔ Yeterli veri yok (en az ~210 günlük geçmiş gerekir)",
}


def regime_at(P: Prepared, i: int):
    """Grafik türü: yukselen / dusen / yatay / karisik (veya None)."""
    cl = P.c["c"]
    ma50, ma200, adx = P.ma50[i], P.ma200[i], P.adx[i]
    if None in (ma50, ma200, adx):
        return None
    if cl[i] > ma200 and ma50 > ma200 and adx >= 20 and P.pdi[i] > P.mdi[i]:
        return "yukselen"
    if cl[i] < ma200 and ma50 < ma200 and adx >= 20 and P.mdi[i] > P.pdi[i]:
        return "dusen"
    return "yatay" if adx < 20 else "karisik"


def market_at(P: Prepared, i: int):
    """Piyasa filtresi: (uygun mu, açıklama) veya hesaplanamazsa None."""
    if P.bench is None:
        return None
    days, bc, pos, badx = P.bench
    k = pos.get(_day(P.c["t"][i]))
    if k is None or k < RS_DAYS or badx is None or badx[k] is None:
        return None
    mom, adx = bc[k] / bc[k - RS_DAYS] - 1, badx[k]
    problems = []
    if mom > MKT_MAX_MOM:
        problems.append(f"BIST 100 son 3 ayda %{mom * 100:+.1f} yükselmiş (sınır %{MKT_MAX_MOM * 100:.0f}) → aşırı ısınmış")
    if adx > MKT_MAX_ADX:
        yon = "düşüş" if mom < 0 else "yükseliş"
        problems.append(f"BIST 100 sert bir {yon} trendinde (ADX {adx:.1f}, sınır {MKT_MAX_ADX:g}; son 3 ay %{mom * 100:+.1f})")
    if problems:
        return False, " · ".join(problems)
    return True, f"BIST 100 son 3 ay %{mom * 100:+.1f}, ADX {adx:.1f} · normal"


def setup_at(P: Prepared, i: int) -> Setup:
    c = P.c
    price = c["c"][i]
    ma50, ma200, r, atr = P.ma50[i], P.ma200[i], P.rsi[i], P.atr[i]
    if i < WARMUP or None in (ma50, ma200, r, atr) or i < 1:
        return Setup("veri", price)
    sup, res = levels_at(P, i)
    key = next((x for x in sup if x["touches"] >= MIN_TOUCHES), None)
    s = key["price"] if key else None
    stop = s - STOP_BUFFER_ATR * atr if s is not None else None
    target = next((x["price"] for x in res if x["price"] > price + 0.5 * atr), None)
    checks = []

    def add(name, ok, detail, required):
        checks.append(Check(name, bool(ok), detail, required))

    # ---------- ana şartlar ----------
    add("Uzun vadeli trend yukarı", price > ma200,
        f"Fiyat {fmt(price)} {'>' if price > ma200 else '<'} MA200 {fmt(ma200)}", True)
    add("Orta vadeli trend sağlam", ma50 > ma200,
        f"MA50 {fmt(ma50)} {'>' if ma50 > ma200 else '<'} MA200 {fmt(ma200)}", True)
    if s is None:
        add("Fiyat desteğe yakın", False, "Altta tespit edilen destek yok", True)
    else:
        dist = (price - s) / atr
        add("Fiyat desteğe yakın", dist <= MAX_SUPPORT_DIST_ATR,
            f"Destek {fmt(s)} ({key['touches']} temas) · %{(price / s - 1) * 100:.1f} yukarıda "
            f"({dist:.1f} ATR, sınır {MAX_SUPPORT_DIST_ATR})", True)
    add("Aşırı ısınmamış (geri çekilmiş)", r <= MAX_RSI, f"RSI {r:.1f} (sınır ≤{MAX_RSI})", True)
    rr = None
    if stop is None or stop >= price:
        add(f"Risk/getiri ≥ 1:{MIN_RR:g}", False, "Stop seviyesi hesaplanamadı", True)
    elif target is None:
        add(f"Risk/getiri ≥ 1:{MIN_RR:g}", True, "Üstte direnç yok (zirve bölgesi), hedef açık", True)
    else:
        rr = (target - price) / (price - stop)
        add(f"Risk/getiri ≥ 1:{MIN_RR:g}", rr >= MIN_RR,
            f"Hedef (ilk direnç) {fmt(target)}, stop {fmt(stop)} → 1:{rr:.1f}", True)

    # ---------- teyit şartları ----------
    k, d = P.k[i], P.d[i]
    add("Stochastic dipten dönüyor", k is not None and d is not None and k > d and k < 50,
        "-" if k is None or d is None else f"%K {k:.0f} {'>' if k > d else '<'} %D {d:.0f}", False)
    h0, h1 = P.hist[i], P.hist[i - 1]
    add("MACD histogramı yükseliyor", h0 is not None and h1 is not None and h0 > h1,
        "-" if h0 is None or h1 is None else f"{h1:+.3g} → {h0:+.3g}", False)
    bounce = s is not None and c["l"][i] <= s + 0.3 * atr and c["c"][i] > c["o"][i]
    add("Destekten tepki mumu", bounce,
        "Mum desteğe değip yeşil kapattı" if bounce else "Yok", False)
    va = P.vavg[i - 1]
    if not va:  # hacim verisi yok veya işlem durdurulmuş (ortalama 0)
        va = None
    green_vol = va is not None and c["c"][i] > c["o"][i] and c["v"][i] >= va
    add("Hacimli yeşil mum", green_vol,
        "-" if va is None else f"Hacim ortalamanın {c['v'][i] / va:.1f} katı, mum {'yeşil' if c['c'][i] > c['o'][i] else 'kırmızı'}",
        False)

    # ---------- bilgi (karara etki etmez) ----------
    rs = rel_strength(P, i)
    if rs is not None:
        checks.append(Check("Endeksten güçlü (son 3 ay)", rs[0] > rs[1],
                            f"Hisse %{rs[0] * 100:+.1f} · endeks %{rs[1] * 100:+.1f}", False, info=True))

    req = [x for x in checks if x.required]
    conf = [x for x in checks if not x.required and not x.info]
    n_req = sum(x.ok for x in req)
    if n_req == len(req):
        verdict = "uygun" if any(x.ok for x in conf) else "teyit"
    elif n_req == len(req) - 1:
        verdict = "izle"
    else:
        verdict = "yok"
    market = (market_at(P, i) or MKT_DATA_MISSING) if P.market_filter else None
    if verdict in ("uygun", "teyit") and market is not None and market[0] is not True:
        verdict = "piyasa"
    return Setup(verdict, price, checks, sup, res, stop, target, rr, regime_at(P, i), market,
                 warn=warnings_at(P, i), mom=momentum_at(P, i))


@dataclass
class Breakout:
    ok: bool
    price: float
    stop: float | None
    checks: list
    regime: str | None
    warn: list = field(default_factory=list)
    mom: object = None


# ---------------------------------------------------------------- momentum skoru
MOM_MIN = 4   # BIST'te bu skorun altındaki sinyallere "momentum zayıf" uyarısı
MOM_RS_DAYS = 63


@dataclass
class Momentum:
    score: int
    checks: list


def momentum_at(P: Prepared, i: int) -> Momentum:
    """8 koşullu momentum skoru (0-8). research/ çalışmalarında:
    - 77 BIST hissesi, 2016-2026: skor arttıkça sonraki 2 hafta / 1 ay getirisi düzenli artıyor.
    - Yürüyen pencere (7 ayrı test yılı): skor≥6 hisseler ortalamayı 5 günde 7/7, 20 günde 6/7 yılda geçti;
      makine öğrenimi modeli (gradient boosting) bunu geçemedi.
    - Portföy testi: mevcut sinyaller + skor≥4 filtresi iki dönemde de en büyük düşüşü azalttı."""
    c, cl = P.c, P.c["c"]
    price = cl[i]
    ma200, ma200_20 = P.ma200[i], P.ma200[i - 20] if i >= 20 else None
    hi250 = max(cl[max(0, i - 250):i + 1])
    rs = None
    if P.bench is not None and i >= MOM_RS_DAYS:
        days, bc, pos, _ = P.bench
        k, k0 = pos.get(_day(c["t"][i])), pos.get(_day(c["t"][i - MOM_RS_DAYS]))
        if k is not None and k0 is not None:
            rs = (cl[i] / cl[i - MOM_RS_DAYS] - 1, bc[k] / bc[k0] - 1)
    r20 = cl[i] / cl[i - 20] - 1 if i >= 20 else None
    adx, pdi, mdi, hist = P.adx[i], P.pdi[i], P.mdi[i], P.hist[i]
    checks = [
        Check("MA200 yükseliyor", ma200 is not None and ma200_20 is not None and ma200 > ma200_20,
              "uzun vadeli trend yukarı" if ma200 and ma200_20 and ma200 > ma200_20 else "uzun vadeli trend yukarı değil", False),
        Check("Son 20 günde %10+ yükseliş", r20 is not None and r20 > 0.10,
              f"20 günlük getiri %{r20 * 100:+.1f}" if r20 is not None else "-", False),
        Check("Gün yeşil kapandı", price > c["o"][i], "kapanış açılışın üstünde" if price > c["o"][i] else "kırmızı mum", False),
        Check("ADX > 25 (güçlü trend)", adx is not None and adx > 25, f"ADX {adx:.0f}" if adx is not None else "-", False),
        Check("+DI > −DI (alıcılar baskın)", pdi is not None and mdi is not None and pdi > mdi,
              f"+DI {pdi:.0f} · −DI {mdi:.0f}" if pdi is not None and mdi is not None else "-", False),
        Check("MACD histogram pozitif", hist is not None and hist > 0, "momentum artıda" if hist and hist > 0 else "momentum ekside", False),
        Check("Son 3 ayda endeksten güçlü", rs is not None and rs[0] > rs[1],
              f"hisse %{rs[0] * 100:+.0f} · endeks %{rs[1] * 100:+.0f}" if rs else "endeks verisi yok", False),
        Check("52 haftalık zirveye %5'ten yakın", price >= 0.95 * hi250, f"zirve {fmt(hi250)} (%{(price / hi250 - 1) * 100:+.1f})", False),
    ]
    return Momentum(sum(x.ok for x in checks), checks)


MOM_TABLE = "Testte (BIST, 2022-2026) 2 hafta sonra ort.: skor 0 → %+0.9 · 4 → %+2.1 · 6 → %+3.1 · 8 → %+4.5 (sıradan gün %+2.3)"


def momentum_lines(m, warn=True, crypto=False) -> list:
    """Rapor satırları. warn: sinyal varsa ve skor MOM_MIN altındaysa uyarı ekle.
    crypto: kriptoda kanıt zayıf → uyarı yok, sadece bilgi."""
    if m is None:
        return []
    bar = "🟩" * m.score + "⬜" * (8 - m.score)
    out = [f"📈 Momentum skoru: {m.score}/8 {bar}"]
    out += [f"   {'✅' if x.ok else '▫️'} {x.name} · {x.detail}" for x in m.checks]
    if warn and not crypto and m.score < MOM_MIN:
        out.append(f"⚠️ Momentum zayıf ({m.score}/8): portföy testinde skor {MOM_MIN}'ün altındaki sinyaller "
                   "elendiğinde kazanma oranı arttı, düşüşler azaldı. Ya geç ya da küçük pozisyon.")
    out.append("   " + MOM_TABLE + (" · kriptoda kanıt zayıf, sadece bilgi" if crypto else ""))
    return out


def fake_breakout_at(P: Prepared, i: int, days: int = 3):
    """Son 1-3 günde kırılan bir seviyenin (en yakın direnç, 20 veya 55 günlük zirve) altına dönüldüyse
    o seviyeyi döner, yoksa None. 9.5 yıllık BIST testinde sonrası ortalamadan kötü (t=-5.4), kriptoda da."""
    c = P.c["c"]
    for j in range(max(i - days, WARMUP + 1), i):
        lvls = [x for x in (P.hh[j], P.hh20[j]) if x]
        res_prev = levels_at(P, j - 1)[1]
        if res_prev:
            lvls.append(res_prev[0]["price"])
        for r in lvls:
            if c[j] > r >= c[j - 1] and c[i] < r:
                return r
    return None


LIMIT_UP = 0.095   # BIST günlük fiyat sınırı ~%10: bu kadar yükselişle kapanan gün "tavan" sayılır


def warnings_at(P: Prepared, i: int) -> list:
    out = []
    cl = P.c["c"]
    if i > 0 and cl[i - 1] and cl[i] / cl[i - 1] - 1 >= LIMIT_UP:
        out.append(f"⚠️ Gün %{(cl[i] / cl[i - 1] - 1) * 100:+.1f} ile kapandı (BIST'te tavan olabilir): sinyal kapanıştan "
                   "sonra görülür, en erken ertesi gün açılışında alınır. Tavandan kapanan hisse genelde yukarı boşlukla "
                   "açılır veya hiç alınamaz; giriş fiyatı yükselir, stopa göre risk büyür. Testlerde giriş ertesi gün açılışıdır.")
    r = fake_breakout_at(P, i)
    if r is not None:
        out.append(f"⚠️ Sahte kırılım: son 3 günde {fmt(r)} seviyesi kırıldı ama fiyat tekrar altına döndü "
                   "(testte sonrası ortalamadan kötü gitti)")
    return out


def _close_strength_warn(P: Prepared, i: int) -> list:
    c = P.c
    rng = c["h"][i] - c["l"][i]
    if rng > 0 and c["c"][i] - c["l"][i] < 0.75 * rng:
        return ["⚠️ Kırılım mumu zayıf kapandı (mumun üst çeyreğinde değil); testte hacimli ve güçlü "
                "kapanışlı kırılımlar daha iyi sonuç verdi"]
    return []


def breakout_at(P: Prepared, i: int) -> Breakout:
    """Kırılım: yükselen trendde, son 55 günün zirvesi yüksek hacimle aşıldı."""
    c, price = P.c, P.c["c"][i]
    reg, hh, va, atr = regime_at(P, i), P.hh[i], P.vavg[i - 1] if i > 0 else None, P.atr[i]
    if None in (hh, atr) or not va:
        return Breakout(False, price, None, [], reg)
    checks = [
        Check("Grafik yükselen trendde", reg == "yukselen", REGIMES.get(reg, ("-",))[0], True),
        Check(f"Son {BO_LOOKBACK} günün zirvesi aşıldı", price > hh,
              f"Zirve {fmt(hh)} · kapanış {fmt(price)} (%{(price / hh - 1) * 100:+.1f})", True),
        Check(f"Hacim ortalamanın ≥{BO_VOL:g} katı", c["v"][i] >= BO_VOL * va,
              f"Hacim ortalamanın {c['v'][i] / va:.1f} katı", True),
    ]
    ok = all(x.ok for x in checks)
    warn = warnings_at(P, i) + (_close_strength_warn(P, i) if ok else [])
    return Breakout(ok, price, price - BO_STOP_ATR * atr, checks, reg, warn, momentum_at(P, i))


def short_at(P: Prepared, i: int) -> Breakout:
    """Kısa vade: fiyat MA200 üstünde, son 20 günün zirvesi yüksek hacimle aşıldı."""
    c, price = P.c, P.c["c"][i]
    ma200, hh, va, atr = P.ma200[i], P.hh20[i], P.vavg[i - 1] if i > 0 else None, P.atr[i]
    if None in (ma200, hh, atr) or not va:
        return Breakout(False, price, None, [], regime_at(P, i))
    checks = [
        Check("Uzun vadeli trend yukarı", price > ma200, f"Fiyat {fmt(price)} · MA200 {fmt(ma200)}", True),
        Check(f"Son {SHORT_LOOKBACK} günün zirvesi aşıldı", price > hh,
              f"Zirve {fmt(hh)} · kapanış {fmt(price)} (%{(price / hh - 1) * 100:+.1f})", True),
        Check(f"Hacim ortalamanın ≥{SHORT_VOL:g} katı", c["v"][i] >= SHORT_VOL * va,
              f"Hacim ortalamanın {c['v'][i] / va:.1f} katı", True),
    ]
    ok = all(x.ok for x in checks)
    warn = warnings_at(P, i) + (_close_strength_warn(P, i) if ok else [])
    return Breakout(ok, price, price - SHORT_TRAIL_ATR * atr, checks, regime_at(P, i), warn, momentum_at(P, i))


def evaluate_short(c, bench=None) -> Breakout:
    if len(c["c"]) <= WARMUP:
        return Breakout(False, c["c"][-1] if c["c"] else 0.0, None, [], None)
    return short_at(Prepared(c, bench), len(c["c"]) - 1)


def format_short(name, u, b: Breakout, live_price=None, mom_warn=True) -> str:
    out = [f"⚡ {name} · kısa vade analizi (günlük, birkaç gün - 2 hafta)", "", regime_line(b.regime), ""]
    if not b.checks:
        return "\n".join(out + ["❔ Yeterli veri yok."])
    out.append("✅ KISA VADE SİNYALİ VAR (kurallara göre)" if b.ok else "❌ Kısa vade sinyali yok")
    out += [""] + [f"{'✅' if x.ok else '❌'} {x.name}\n     {x.detail}" for x in b.checks]
    if b.warn:
        out += [""] + b.warn
    out += [""] + momentum_lines(b.mom, b.ok, crypto=not mom_warn)
    if b.ok and b.stop:
        out += ["", "📐 Kurallara göre plan",
                f"Başlangıç stopu: {fmt(b.stop)}{u} (%{(b.stop / b.price - 1) * 100:+.1f}, kapanış − {SHORT_TRAIL_ATR:g} ATR)",
                f"Çıkış: iz süren stop {SHORT_TRAIL_ATR:g} ATR · en fazla {SHORT_MAX_HOLD} işlem günü",
                f"Aldıysan /pozisyon {name.split()[0]} FİYAT kisa ile ekle: {SHORT_TRAIL_ATR:g} ATR iz stop ve {SHORT_MAX_HOLD} gün kuralı uygulanır."]
    out += ["", f"➡️ Fiyat: {fmt(live_price or b.price)}{u}",
            "ℹ️ 3 yıllık testte (BIST + kripto) kazanma ~%40, kazançlar kayıplardan büyük. "
            "Kazanma oranı düşük: arka arkaya stoplar normal.",
            "⚠️ Kural tabanlı bir kontrol listesidir, yatırım tavsiyesi değildir."]
    return "\n".join(out)


def evaluate_breakout(c, bench=None) -> Breakout:
    if len(c["c"]) <= WARMUP:
        return Breakout(False, c["c"][-1] if c["c"] else 0.0, None, [], None)
    return breakout_at(Prepared(c, bench), len(c["c"]) - 1)


def regime_line(reg):
    if reg not in REGIMES:
        return "Grafik türü: hesaplanamadı (veri yetersiz)"
    label, note = REGIMES[reg]
    return f"Grafik türü: {label}\n   {note}"


def format_breakout(name, u, b: Breakout, live_price=None, mom_warn=True) -> str:
    out = [f"🚀 {name} · kırılım analizi (günlük)", "", regime_line(b.regime), ""]
    if not b.checks:
        return "\n".join(out + ["❔ Yeterli veri yok."])
    out.append("✅ KIRILIM SİNYALİ VAR (kurallara göre)" if b.ok else "❌ Kırılım sinyali yok")
    out += [""] + [f"{'✅' if x.ok else '❌'} {x.name}\n     {x.detail}" for x in b.checks]
    if b.warn:
        out += [""] + b.warn
    out += [""] + momentum_lines(b.mom, b.ok, crypto=not mom_warn)
    if b.ok and b.stop:
        out += ["", "📐 Kurallara göre plan",
                f"Başlangıç stopu: {fmt(b.stop)}{u} (%{(b.stop / b.price - 1) * 100:+.1f}, kapanış − {BO_STOP_ATR:g} ATR)",
                f"Çıkış: iz süren stop · en yüksek kapanışın {TRAIL_ATR:g} ATR altı",
                f"Aldıysan /pozisyon {name.split()[0]} FİYAT kirilim ile ekle."]
    out += ["", f"➡️ Fiyat: {fmt(live_price or b.price)}{u}",
            "ℹ️ Kırılım sadece yükselen trendde test edildi (4 yılda kazanma ~%43). "
            "Yatay/karışık grafiklerde zarar ettirdi.",
            "⚠️ Kural tabanlı bir kontrol listesidir, yatırım tavsiyesi değildir."]
    return "\n".join(out)


def evaluate(c, bench=None, market_filter=False) -> Setup:
    """Son mum için kurulum. market_filter: BIST için piyasa filtresini uygula."""
    if len(c["c"]) <= WARMUP:
        return Setup("veri", c["c"][-1] if c["c"] else 0.0)
    return setup_at(Prepared(c, bench, market_filter), len(c["c"]) - 1)


def trail_stop(c, entry_idx, initial_stop, upto=None):
    """entry_idx'te açılan pozisyonun upto (dahil) kapanışına göre iz süren stopu.
    Kural: stop = max(önceki stop, en yüksek kapanış - TRAIL_ATR * ATR), sadece yukarı gider."""
    from indicators import atr_series
    atr = atr_series(c["h"], c["l"], c["c"])
    upto = len(c["c"]) - 1 if upto is None else upto
    stop, hi = initial_stop, c["c"][entry_idx]
    for j in range(entry_idx + 1, upto + 1):
        hi = max(hi, c["c"][j])
        if atr[j] is not None:
            stop = max(stop, hi - TRAIL_ATR * atr[j])
    return stop, hi


def levels(c, n=3):
    """Son mum için en yakın n destek ve direnç."""
    if len(c["c"]) < 30:
        return [], []
    sup, res = levels_at(Prepared(c), len(c["c"]) - 1)
    return sup[:n], res[:n]


def format_setup(name, u, st: Setup, live_price=None, mom_warn=True) -> str:
    out = [f"🎯 {name} · geri çekilme analizi (günlük)", "", regime_line(st.regime), "", LABELS[st.verdict]]
    if st.verdict == "veri":
        return "\n".join(out)
    if st.market is not None:
        ok, detail = st.market
        out.append(f"{'✅' if ok else '⚠️'} Piyasa filtresi: {detail}")
        if ok is None:
            out.append("   BIST geri çekilme sinyalleri veri gelene kadar bekletiliyor.")
        elif not ok:
            out.append("   Piyasa bu kadar sert tek yönlü hareket ederken geri çekilme sinyalleri 4 yıllık testte "
                       "sık başarısız oldu; beklemek daha iyi.")
    req = [x for x in st.checks if x.required]
    conf = [x for x in st.checks if not x.required and not x.info]
    info = [x for x in st.checks if x.info]
    out += ["", f"Ana şartlar ({sum(x.ok for x in req)}/{len(req)}, hepsi gerekli)"]
    out += [f"{'✅' if x.ok else '❌'} {x.name}\n     {x.detail}" for x in req]
    out += ["", f"Teyit ({sum(x.ok for x in conf)}/{len(conf)}, en az 1 gerekli)"]
    out += [f"{'✅' if x.ok else '▫️'} {x.name} · {x.detail}" for x in conf]
    if st.warn:
        out += [""] + st.warn
    out += [""] + momentum_lines(st.mom, st.verdict in ("uygun", "teyit", "piyasa"), crypto=not mom_warn)
    if info:
        out += ["", "Bilgi (karara etki etmez)"]
        out += [f"{'💪' if x.ok else '🐢'} {x.name}: {'evet' if x.ok else 'hayır'} · {x.detail}" for x in info]
    out += ["", "🧱 Seviyeler"]
    out += [f"Direnç: {fmt(x['price'])}{u} ({x['touches']} temas)" for x in reversed(st.resistances[:3])]
    out.append(f"➡️ Fiyat: {fmt(live_price or st.price)}{u}")
    out += [f"Destek: {fmt(x['price'])}{u} ({x['touches']} temas)" for x in st.supports[:3]]
    if st.verdict in ("uygun", "teyit", "piyasa") and st.stop:
        risk = (st.price / st.stop - 1) * 100
        out += ["", "📐 Kurallara göre plan",
                f"Başlangıç stopu: {fmt(st.stop)}{u} (%-{risk:.1f}, desteğin 0.5 ATR altı)",
                f"Çıkış: iz süren stop · en yüksek kapanışın {TRAIL_ATR:g} ATR altı, sadece yukarı gider"]
        if st.target:
            out.append(f"İlk direnç: {fmt(st.target)}{u} (%+{(st.target / st.price - 1) * 100:.1f}) · "
                       f"satış hedefi değil, R/R şartı için")
        out.append("Aldıysan /pozisyon ile ekle, stopu bot her gün güncellesin.")
    out += ["", "ℹ️ Günlük mumlarla hesaplanır; gün kapanana kadar sonuç değişebilir. "
                "Geçmiş performans için /backtest kullan.",
            "⚠️ Kural tabanlı bir kontrol listesidir, yatırım tavsiyesi değildir."]
    return "\n".join(out)
