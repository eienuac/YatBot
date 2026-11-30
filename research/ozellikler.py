"""Makine öğrenimi için özellik (gösterge) tablosu. Her satır = bir hisse × bir gün (veya saat).
Kural: i. satırdaki her değer SADECE i. mum kapanışına kadarki veriyle hesaplanır (ileriye bakma yok).
Etiketler (gelecek getiri) ayrı fonksiyonda ve açıkça 'fwd_' önekiyle tutulur."""
import numpy as np
import pandas as pd

# Raporlarda görünen Türkçe adlar
NAMES = {
    "r1": "1 günlük getiri", "r5": "5 günlük getiri", "r20": "20 günlük getiri", "r60": "60 günlük getiri",
    "r120": "120 günlük getiri", "c_ma20": "Fiyat / MA20", "c_ma50": "Fiyat / MA50", "c_ma200": "Fiyat / MA200",
    "ma50_ma200": "MA50 / MA200", "ma200_slope": "MA200 eğimi (20g)", "ma50_slope": "MA50 eğimi (10g)",
    "rsi": "RSI(14)", "rsi_d5": "RSI 5 günlük değişim", "macd_h": "MACD histogram (fiyata oranla)",
    "macd_hd": "MACD histogram değişimi", "stoch": "Stokastik %K", "adx": "ADX", "di": "+DI − −DI",
    "atr_p": "ATR / fiyat (oynaklık)", "vol20": "20g getiri oynaklığı", "atr_ratio": "ATR5 / ATR20 (oynaklık genişlemesi)",
    "bb_w_rank": "Bollinger genişliği sırası (sıkışma)", "bb_pos": "Bollinger içindeki konum",
    "v_ratio": "Hacim / 20g ort. hacim", "v_trend": "5g / 20g ort. hacim", "updown_v": "Yükselen gün hacim payı (20g)",
    "obv_slope": "OBV eğimi (20g)", "hi52": "52h zirveye uzaklık", "lo52": "52h dibe uzaklık",
    "hi20": "20g zirveye uzaklık", "rng20": "20g aralıktaki konum", "body": "Mum gövdesi / aralık",
    "up_wick": "Üst fitil / aralık", "lo_wick": "Alt fitil / aralık", "gap": "Açılış boşluğu", "clv": "Kapanış konumu (mum içi)",
    "streak": "Art arda yükseliş/düşüş günü", "rs20": "Endekse göre güç (20g)", "rs60": "Endekse göre güç (60g)",
    "x_r20": "Endeks 20g getirisi", "x_ma200": "Endeks / MA200", "x_adx": "Endeks ADX", "x_vol20": "Endeks oynaklığı",
    "cs_r20": "20g getiri sırası (77 hisse içinde)", "cs_r60": "60g getiri sırası", "cs_v": "Hacim artışı sırası",
    # saatlik
    "hr": "Saat (seans içi)", "h_r1": "1 saatlik getiri", "h_r4": "4 saatlik getiri", "h_r8": "8 saatlik (≈1 gün) getiri",
    "h_r40": "40 saatlik (≈1 hafta) getiri", "h_rsi": "Saatlik RSI", "h_macd": "Saatlik MACD histogram",
    "h_vr": "Saatlik hacim / aynı saatin ortalaması", "h_from_open": "Gün açılışından bu yana", "h_day_pos": "Gün içi aralıktaki konum",
    "h_gap": "Günün açılış boşluğu", "h_atr": "Saatlik ATR / fiyat", "h_c_ma50": "Fiyat / saatlik MA50",
}


def name(f):
    if f.startswith("d_"):
        return "Günlük: " + NAMES.get(f[2:], f[2:])
    if f.startswith("p_"):
        return "Formasyon: " + f[2:]
    return NAMES.get(f, f)


def _wilder(x, n):
    return x.ewm(alpha=1 / n, adjust=False).mean()


def rsi(c, n=14):
    d = c.diff()
    up, dn = _wilder(d.clip(lower=0), n), _wilder((-d).clip(lower=0), n)
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def atr(h, l, c, n=14):
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    return _wilder(tr, n)


def adx(h, l, c, n=14):
    upm, dnm = h.diff(), -l.diff()
    pdm = upm.where((upm > dnm) & (upm > 0), 0.0)
    mdm = dnm.where((dnm > upm) & (dnm > 0), 0.0)
    a = atr(h, l, c, n)
    pdi, mdi = 100 * _wilder(pdm, n) / a, 100 * _wilder(mdm, n) / a
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return _wilder(dx, n), pdi, mdi


def macd_hist(c):
    m = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    return m - m.ewm(span=9, adjust=False).mean()


def frame(c):
    df = pd.DataFrame({k: c[k] for k in "ohlcv"}, index=pd.Index(c["d"], name="d"))
    if "hm" in c:
        df["hm"] = c["hm"]
    return df


def daily_features(c, idx=None):
    """c: tek hissenin günlük mumları (dict). idx: XU100 dict (endeks bağlamı için)."""
    df = frame(c)
    o, h, l, cl, v = df.o, df.h, df.l, df.c, df.v
    F = pd.DataFrame(index=df.index)
    for n in (1, 5, 20, 60, 120):
        F[f"r{n}"] = cl / cl.shift(n) - 1
    ma20, ma50, ma200 = cl.rolling(20).mean(), cl.rolling(50).mean(), cl.rolling(200).mean()
    F["c_ma20"], F["c_ma50"], F["c_ma200"] = cl / ma20 - 1, cl / ma50 - 1, cl / ma200 - 1
    F["ma50_ma200"] = ma50 / ma200 - 1
    F["ma200_slope"], F["ma50_slope"] = ma200 / ma200.shift(20) - 1, ma50 / ma50.shift(10) - 1
    r = rsi(cl)
    F["rsi"], F["rsi_d5"] = r, r - r.shift(5)
    mh = macd_hist(cl)
    F["macd_h"], F["macd_hd"] = mh / cl, (mh - mh.shift(1)) / cl
    ll14, hh14 = l.rolling(14).min(), h.rolling(14).max()
    F["stoch"] = 100 * (cl - ll14) / (hh14 - ll14).replace(0, np.nan)
    a, pdi, mdi = adx(h, l, cl)
    F["adx"], F["di"] = a, pdi - mdi
    at = atr(h, l, cl)
    F["atr_p"] = at / cl
    ret = cl.pct_change()
    F["vol20"] = ret.rolling(20).std()
    F["atr_ratio"] = atr(h, l, cl, 5) / at
    sd = cl.rolling(20).std()
    width = 4 * sd / ma20
    F["bb_w_rank"] = width.rolling(120).rank(pct=True)
    F["bb_pos"] = (cl - (ma20 - 2 * sd)) / (4 * sd).replace(0, np.nan)
    vavg = v.rolling(20).mean().shift(1)
    F["v_ratio"] = v / vavg.replace(0, np.nan)
    F["v_trend"] = v.rolling(5).mean() / v.rolling(20).mean().replace(0, np.nan)
    upv = v.where(ret > 0, 0.0).rolling(20).sum()
    F["updown_v"] = upv / v.rolling(20).sum().replace(0, np.nan)
    obv = (np.sign(ret.fillna(0)) * v).cumsum()
    F["obv_slope"] = (obv - obv.shift(20)) / v.rolling(20).sum().replace(0, np.nan)
    F["hi52"], F["lo52"] = cl / h.rolling(250).max() - 1, cl / l.rolling(250).min() - 1
    F["hi20"] = cl / h.rolling(20).max().shift(1) - 1
    F["rng20"] = (cl - l.rolling(20).min()) / (h.rolling(20).max() - l.rolling(20).min()).replace(0, np.nan)
    rng = (h - l).replace(0, np.nan)
    F["body"] = (cl - o) / rng
    F["up_wick"] = (h - np.maximum(o, cl)) / rng
    F["lo_wick"] = (np.minimum(o, cl) - l) / rng
    F["gap"] = o / cl.shift(1) - 1
    F["clv"] = (cl - l) / rng
    s = np.sign(ret.fillna(0))
    grp = (s != s.shift()).cumsum()
    F["streak"] = s.groupby(grp).cumsum()
    if idx is not None:
        X = frame(idx)
        xc = X.c.reindex(df.index).ffill()
        F["rs20"] = F["r20"] - (xc / xc.shift(20) - 1)
        F["rs60"] = F["r60"] - (xc / xc.shift(60) - 1)
        F["x_r20"] = xc / xc.shift(20) - 1
        F["x_ma200"] = xc / xc.rolling(200).mean() - 1
        xa, _, _ = adx(X.h, X.l, X.c)
        F["x_adx"] = xa.reindex(df.index).ffill()
        F["x_vol20"] = xc.pct_change().rolling(20).std()
    return F.replace([np.inf, -np.inf], np.nan)


def add_cross_section(T):
    """Aynı gün 77 hisse içindeki sıra (0 = en zayıf, 1 = en güçlü). T: MultiIndex (d, sym)."""
    for src, dst in (("r20", "cs_r20"), ("r60", "cs_r60"), ("v_ratio", "cs_v")):
        T[dst] = T.groupby(level="d")[src].rank(pct=True)
    return T


def daily_labels(c, horizons=(5, 20), cost=0.002):
    """Sinyal i. gün kapanışında; alış i+1 açılışında; satış i+h kapanışında. Komisyon (gidiş-dönüş) düşülür.
    Ayrıca o süre içindeki en düşük fiyat (stop analizi için) tutulur."""
    df = frame(c)
    L = pd.DataFrame(index=df.index)
    entry = df.o.shift(-1)
    for hz in horizons:
        L[f"fwd{hz}"] = df.c.shift(-hz) / entry - 1 - cost
        L[f"mdd{hz}"] = df.l[::-1].rolling(hz, min_periods=1).min()[::-1].shift(-1) / entry - 1
    return L


def build_daily(D, start, end, horizons=(5, 20), min_hist=260):
    """Tüm hisseler için özellik + etiket tablosu. start/end: sinyal günü aralığı.
    Etiket penceresi end'i aşan satırlar düşülür (gelecek dönem verisi sızmasın)."""
    idx = D["XU100.IS"]
    parts = []
    for sym, c in D.items():
        if sym == "XU100.IS" or len(c["c"]) < min_hist + 30:
            continue
        F = daily_features(c, idx)
        L = daily_labels(c, horizons)
        T = F.join(L)
        T["sym"] = sym
        T = T.iloc[min_hist:]
        # etiketin bittiği gün (son ufuk) end'den sonra olmasın
        days = pd.Series(range(len(c["d"])), index=c["d"])
        dates = list(c["d"])
        last_h = max(horizons)
        end_pos = days.reindex(T.index).values + last_h
        end_day = [dates[int(p)] if p < len(dates) else "9999" for p in end_pos]
        T = T[(T.index >= start) & (T.index <= end) & (pd.Index(end_day) <= end)]
        parts.append(T)
    T = pd.concat(parts)
    T = T.set_index("sym", append=True)
    T = add_cross_section(T)
    for hz in horizons:
        g = T.groupby(level="d")[f"fwd{hz}"]
        T[f"ex{hz}"] = T[f"fwd{hz}"] - g.transform("median")    # sınıflandırma hedefi (medyanı geçti mi)
        T[f"exm{hz}"] = T[f"fwd{hz}"] - g.transform("mean")     # raporlanan fark (ortalamaya göre, toplamı 0)
    return T


FEATURES = ["r1", "r5", "r20", "r60", "r120", "c_ma20", "c_ma50", "c_ma200", "ma50_ma200", "ma200_slope",
            "ma50_slope", "rsi", "rsi_d5", "macd_h", "macd_hd", "stoch", "adx", "di", "atr_p", "vol20",
            "atr_ratio", "bb_w_rank", "bb_pos", "v_ratio", "v_trend", "updown_v", "obv_slope", "hi52", "lo52",
            "hi20", "rng20", "body", "up_wick", "lo_wick", "gap", "clv", "streak", "rs20", "rs60", "x_r20",
            "x_ma200", "x_adx", "x_vol20", "cs_r20", "cs_r60", "cs_v"]


# ---------------------------------------------------------------- saatlik
def hourly_features(c, daily_F):
    """c: saatlik mumlar. daily_F: aynı hissenin günlük özellikleri (BİR ÖNCEKİ günün kapanışı kullanılır)."""
    df = frame(c)
    df["dkey"] = df.index
    df = df.reset_index(drop=True)
    o, h, l, cl, v = df.o, df.h, df.l, df.c, df.v
    F = pd.DataFrame(index=df.index)
    F["hr"] = df.hm.str.slice(0, 2).astype(int)
    for n in (1, 4, 8, 40):
        F[f"h_r{n}"] = cl / cl.shift(n) - 1
    F["h_rsi"] = rsi(cl)
    F["h_macd"] = macd_hist(cl) / cl
    F["h_atr"] = atr(h, l, cl) / cl
    F["h_c_ma50"] = cl / cl.rolling(50).mean() - 1
    # hacim: aynı saat diliminin son 20 günlük ortalamasına göre (açılış saati hep yüksek)
    vm = v.groupby(df.hm).transform(lambda s: s.rolling(20, min_periods=5).mean().shift(1))
    F["h_vr"] = v / vm.replace(0, np.nan)
    day = df.dkey
    first = ~day.eq(day.shift())
    dopen = o.where(first).ffill()
    F["h_from_open"] = cl / dopen - 1
    dh, dl = h.groupby(day).cummax(), l.groupby(day).cummin()
    F["h_day_pos"] = (cl - dl) / (dh - dl).replace(0, np.nan)
    prev_close = cl.where(day.ne(day.shift(-1))).shift(1).ffill()
    F["h_gap"] = dopen / prev_close.where(first).ffill() - 1
    # günlük bağlam: önceki günün kapanış özellikleri
    prevF = daily_F.shift(1)
    keep = ["r20", "r60", "c_ma50", "c_ma200", "ma200_slope", "rsi", "adx", "di", "atr_p", "v_ratio", "hi52",
            "rs20", "x_r20", "x_ma200"]
    G = prevF[keep].reindex(day.values)
    G.index = df.index
    for k in keep:
        F["d_" + k] = G[k]
    F["d"], F["hm"] = day.values, df.hm.values
    return F.replace([np.inf, -np.inf], np.nan), df


def hourly_labels(df, horizons=(4, 8), cost=0.002):
    L = pd.DataFrame(index=df.index)
    entry = df.o.shift(-1)
    for hz in horizons:
        L[f"fwd{hz}"] = df.c.shift(-hz) / entry - 1 - cost
    # gün sonuna kadar (gün içi kapat): bir sonraki mumdan o günün son kapanışına
    last_close = df.c.groupby(df["dkey"]).transform("last")
    same_day_next = df["dkey"].shift(-1).eq(df["dkey"])
    L["fwd_eod"] = (last_close / entry - 1 - cost).where(same_day_next)
    return L


H_FEATURES = ["hr", "h_r1", "h_r4", "h_r8", "h_r40", "h_rsi", "h_macd", "h_atr", "h_c_ma50", "h_vr",
              "h_from_open", "h_day_pos", "h_gap", "d_r20", "d_r60", "d_c_ma50", "d_c_ma200", "d_ma200_slope",
              "d_rsi", "d_adx", "d_di", "d_atr_p", "d_v_ratio", "d_hi52", "d_rs20", "d_x_r20", "d_x_ma200"]


def build_hourly(H, D, start, end, horizons=(4, 8)):
    idx = D["XU100.IS"]
    parts = []
    for sym, c in H.items():
        if sym == "XU100.IS" or sym not in D or len(c["c"]) < 300:
            continue
        dF = daily_features(D[sym], idx)
        F, df = hourly_features(c, dF)
        L = hourly_labels(df, horizons)
        T = F.join(L)
        T["sym"] = sym
        T = T.iloc[60:]
        T = T[(T.d >= start) & (T.d <= end)]
        parts.append(T)
    T = pd.concat(parts, ignore_index=True)
    for hz in list(horizons) + ["_eod"]:
        k = f"fwd{hz}"
        g = T.groupby(["d", "hm"])[k]
        T[f"ex{hz}"] = T[k] - g.transform("median")
        T[f"exm{hz}"] = T[k] - g.transform("mean")
    return T
