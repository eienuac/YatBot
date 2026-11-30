"""Grafik formasyonları — ölçülebilir, ileriye bakmayan tanımlar (Bulkowski / Edwards-Magee esaslı).

Tepe/dip noktası (pivot): j. mumun yükseği, iki yanındaki K mumun hepsinden yüksekse tepe. Bu ancak j+K günü
kapanınca bilinebilir; bu yüzden i. günde sadece j <= i-K pivotları kullanılır.
Her formasyon "onay" gününde sinyal verir: boyun çizgisi / direnç / destek kapanışla kırıldığında.
detect_all(c) → {formasyon_adı: [(onay_günü_indeksi, ayrıntı), ...]}
"""
import numpy as np

K = 5            # pivot için iki yanda bakılan mum
MAX_WAIT = 30    # formasyon tamamlandıktan sonra kırılım için beklenen en fazla gün

BULLISH = {"TOBO (ters omuz-baş-omuz)", "İkili dip", "Boğa bayrağı", "Yükselen üçgen",
           "Simetrik üçgen (yukarı kırılım)", "Fincan-kulp", "Düşen kama"}
BEARISH = {"OBO (omuz-baş-omuz)", "İkili tepe", "Ayı bayrağı", "Alçalan üçgen",
           "Simetrik üçgen (aşağı kırılım)", "Yükselen kama"}


def pivots(h, l, k=K):
    n = len(h)
    hi, lo = [], []
    for j in range(k, n - k):
        w = slice(j - k, j + k + 1)
        if h[j] == max(h[w]) and h[j] > max(h[j - k:j]):
            hi.append(j)
        if l[j] == min(l[w]) and l[j] < min(l[j - k:j]):
            lo.append(j)
    return hi, lo


def _line(x1, y1, x2, y2, x):
    return y1 + (y2 - y1) * (x - x1) / (x2 - x1)


def _first_cross(c, start, end, level_fn, up):
    """start..end arasında kapanışın seviyeyi ilk kez kestiği gün (up=True yukarı)."""
    for i in range(start, min(end, len(c))):
        lv, lv0 = level_fn(i), level_fn(i - 1)
        if up and c[i] > lv and c[i - 1] <= lv0:
            return i
        if not up and c[i] < lv and c[i - 1] >= lv0:
            return i
    return None


def head_shoulders(o, h, l, c, hi, lo, inverse=False):
    """OBO: üç tepe, ortadaki en yüksek, omuzlar birbirine yakın, önce yükseliş trendi; boyun çizgisi aşağı kırılır.
    TOBO: aynası."""
    out, P = [], (lo if inverse else hi)
    s = -1 if inverse else 1
    val = (lambda j: -l[j]) if inverse else (lambda j: h[j])
    for a in range(len(P) - 2):
        p1, p2, p3 = P[a], P[a + 1], P[a + 2]
        if not (15 <= p3 - p1 <= 120):
            continue
        v1, v2, v3 = val(p1), val(p2), val(p3)
        head, sh = abs(v2), (abs(v1) + abs(v3)) / 2
        if not (v2 > v1 and v2 > v3 and abs(v2 - max(v1, v3)) / head >= 0.03):
            continue
        if abs(v1 - v3) / head > 0.06:
            continue
        r = (p3 - p2) / (p2 - p1)
        if not 0.4 <= r <= 2.5:
            continue
        # önceki trend: 1. omuzdan 30 gün önce fiyat en az %8 daha aşağıda (OBO) / yukarıda (TOBO)
        b = p1 - 30
        if b < 0 or not (s * (c[p1] / c[b] - 1) >= 0.08):
            continue
        # boyun: omuzlar arasındaki dip/tepe noktaları
        seg1, seg2 = range(p1, p2 + 1), range(p2, p3 + 1)
        if inverse:
            n1, n2 = max(seg1, key=lambda j: h[j]), max(seg2, key=lambda j: h[j])
            y1, y2 = h[n1], h[n2]
        else:
            n1, n2 = min(seg1, key=lambda j: l[j]), min(seg2, key=lambda j: l[j])
            y1, y2 = l[n1], l[n2]
        if n1 == n2:
            continue
        neck = lambda i, n1=n1, n2=n2, y1=y1, y2=y2: _line(n1, y1, n2, y2, i)
        i = _first_cross(c, p3 + K, p3 + K + MAX_WAIT, neck, up=inverse)
        if i is None:
            continue
        # sağ omuzdan sonra fiyat başın ötesine geçmemiş olmalı
        if inverse and min(l[p3:i + 1]) < l[p2]:
            continue
        if not inverse and max(h[p3:i + 1]) > h[p2]:
            continue
        out.append((i, dict(p=(p1, p2, p3), neck=(n1, y1, n2, y2))))
    return out


def double(o, h, l, c, hi, lo, bottom=True):
    out, P = [], (lo if bottom else hi)
    for a in range(len(P) - 1):
        p1, p2 = P[a], P[a + 1]
        if not 10 <= p2 - p1 <= 80:
            continue
        v1, v2 = (l[p1], l[p2]) if bottom else (h[p1], h[p2])
        if abs(v1 - v2) / max(v1, v2) > 0.03:
            continue
        mid = range(p1, p2 + 1)
        if bottom:
            m = max(mid, key=lambda j: h[j]); lvl = h[m]
            if lvl / max(v1, v2) - 1 < 0.05:
                continue
            b = p1 - 30
            if b < 0 or c[p1] / c[b] - 1 > -0.08:          # önce düşüş
                continue
        else:
            m = min(mid, key=lambda j: l[j]); lvl = l[m]
            if 1 - lvl / min(v1, v2) < 0.05:
                continue
            b = p1 - 30
            if b < 0 or c[p1] / c[b] - 1 < 0.08:           # önce yükseliş
                continue
        i = _first_cross(c, p2 + K, p2 + K + MAX_WAIT, lambda i, v=lvl: v, up=bottom)
        if i is None:
            continue
        if bottom and min(l[p2:i + 1]) < min(v1, v2) * 0.98:
            continue
        if not bottom and max(h[p2:i + 1]) > max(v1, v2) * 1.02:
            continue
        out.append((i, dict(p=(p1, p2), level=lvl)))
    return out


def flags(o, h, l, c, v, atr, bull=True):
    """Bayrak: ≤10 günde güçlü direk (≥%12 ve ≥3 ATR), ardından 4-20 günlük dar, ters eğimli/yatay dinlenme
    (direğin en fazla yarısı kadar geri çekilme, hacim düşük), sonra bayrağın üst (alt) sınırının kırılması."""
    out, n = [], len(c)
    last = -100
    s = 1 if bull else -1
    for p in range(30, n - 5):                    # p: direğin ucu
        if p - last < 15:
            continue
        top = h[p] if bull else l[p]
        base_i = min(range(p - 10, p), key=lambda j: s * (l[j] if bull else h[j]))
        base = l[base_i] if bull else h[base_i]
        move = s * (top / base - 1)
        if move < 0.12 or not atr[p] or abs(top - base) < 3 * atr[p]:
            continue
        if bull and h[p] < max(h[p - 10:p + 1]) or (not bull and l[p] > min(l[p - 10:p + 1])):
            continue
        pole_v = np.mean(v[base_i:p + 1])
        for i in range(p + 5, min(p + 21, n)):      # bayrak p+1..i-1 (≥4 gün), i kırılım günü
            fl = range(p + 1, i)
            fh, fl_low = max(h[j] for j in fl), min(l[j] for j in fl)
            if bull:
                if fh > top * 1.01 or (top - fl_low) > 0.5 * (top - base) or (top - fl_low) / top < 0.03:
                    break
            else:
                if fl_low < top * 0.99 or (fh - top) > 0.5 * (base - top) or (fh - top) / top < 0.03:
                    break
            xs = np.arange(len(fl)); slope = np.polyfit(xs, [c[j] for j in fl], 1)[0] / c[p]
            if s * slope > 0.002:                    # bayrak direk yönünde yükseliyorsa bayrak değil
                continue
            if np.mean([v[j] for j in fl]) > pole_v:
                continue
            if (bull and c[i] > fh and c[i - 1] <= fh) or (not bull and c[i] < fl_low and c[i - 1] >= fl_low):
                out.append((i, dict(pole=(base_i, p), flag=(p + 1, i - 1))))
                last = p
                break
    return out


def triangles(o, h, l, c, hi, lo):
    """Üçgenler: son 2-3 tepe ve 2-3 dip, 20-90 gün içinde.
    Yükselen: tepeler yatay (±%2), dipler yükseliyor → yukarı kırılım. Alçalan: aynası.
    Simetrik: tepeler alçalıyor, dipler yükseliyor → hangi yöne kırılırsa.
    Kama: ikisi de aynı yöne ama daralarak (düşen kama yukarı, yükselen kama aşağı kırılır)."""
    out = {k: [] for k in ("Yükselen üçgen", "Alçalan üçgen", "Simetrik üçgen (yukarı kırılım)",
                           "Simetrik üçgen (aşağı kırılım)", "Düşen kama", "Yükselen kama")}
    used = set()
    n = len(c)
    hi_a, lo_a = np.array(hi), np.array(lo)
    for i in range(60, n):
        H = hi_a[(hi_a <= i - K) & (hi_a >= i - 90)][-3:]
        L = lo_a[(lo_a <= i - K) & (lo_a >= i - 90)][-3:]
        if len(H) < 2 or len(L) < 2:
            continue
        start = min(H[0], L[0])
        if i - start < 20 or (tuple(H), tuple(L)) in used:
            continue
        hv, lv = [h[j] for j in H], [l[j] for j in L]
        # sınır çizgileri (ilk ve son pivotlardan)
        up = lambda x: _line(H[0], hv[0], H[-1], hv[-1], x)
        dn = lambda x: _line(L[0], lv[0], L[-1], lv[-1], x)
        if up(i) <= dn(i):                            # çizgiler kesişmiş
            continue
        width0, width1 = up(start) - dn(start), up(i) - dn(i)
        if width1 > 0.75 * width0:                    # daralma şart
            continue
        # pivotlar arasında fiyat sınırların çok dışına taşmamış olmalı
        if max(c[j] - up(j) for j in range(start, i)) > 0.02 * c[i]:
            continue
        if max(dn(j) - c[j] for j in range(start, i)) > 0.02 * c[i]:
            continue
        flat_top = max(hv) / min(hv) - 1 <= 0.02
        flat_bot = max(lv) / min(lv) - 1 <= 0.02
        rising_lo = all(lv[k + 1] > lv[k] * 1.01 for k in range(len(lv) - 1))
        falling_hi = all(hv[k + 1] < hv[k] * 0.99 for k in range(len(hv) - 1))
        rising_hi = all(hv[k + 1] > hv[k] * 1.01 for k in range(len(hv) - 1))
        falling_lo = all(lv[k + 1] < lv[k] * 0.99 for k in range(len(lv) - 1))
        brk_up = c[i] > up(i) and c[i - 1] <= up(i - 1)
        brk_dn = c[i] < dn(i) and c[i - 1] >= dn(i - 1)
        name = None
        if flat_top and rising_lo and brk_up:
            name = "Yükselen üçgen"
        elif flat_bot and falling_hi and brk_dn:
            name = "Alçalan üçgen"
        elif falling_hi and rising_lo:
            name = "Simetrik üçgen (yukarı kırılım)" if brk_up else ("Simetrik üçgen (aşağı kırılım)" if brk_dn else None)
        elif falling_hi and falling_lo and brk_up:
            name = "Düşen kama"
        elif rising_hi and rising_lo and brk_dn:
            name = "Yükselen kama"
        if name:
            out[name].append((i, dict(H=tuple(H), L=tuple(L))))
            used.add((tuple(H), tuple(L)))
    return out


def cup_handle(o, h, l, c, hi):
    """Fincan-kulp: sol kenar tepe → %12-40 derin, U biçimli fincan → sol kenara ±%5 yakın sağ kenar (30-150 gün sonra)
    → 5-25 günlük, en fazla %12 geri çekilen kulp → sağ kenarın kapanışla kırılması."""
    out, used = [], set()
    for a in range(len(hi) - 1):
        L = hi[a]
        for R in hi[a + 1:]:
            if R - L > 150:
                break
            if R - L < 30 or abs(h[R] / h[L] - 1) > 0.05:
                continue
            seg = range(L, R + 1)
            b = min(seg, key=lambda j: l[j])
            depth = 1 - l[b] / min(h[L], h[R])
            if not 0.12 <= depth <= 0.40 or not 0.25 <= (b - L) / (R - L) <= 0.75:
                continue
            # U biçimi: dibin etrafındaki 1/3'lük bölümde fiyat dibe yakın kalmış (V değil)
            third = max(3, (R - L) // 6)
            near = [l[j] for j in range(max(L, b - third), min(R, b + third) + 1)]
            if np.mean(near) > l[b] + 0.5 * (min(h[L], h[R]) - l[b]):
                continue
            rim = max(h[L], h[R])
            for i in range(R + 6, min(R + 26, len(c))):
                hl = min(l[R + 1:i])
                if hl < h[R] * 0.88 or hl < l[b] + 0.5 * (h[R] - l[b]):
                    break
                if c[i] > rim and c[i - 1] <= rim and max(h[R + 1:i]) <= rim * 1.01:
                    if R not in used:
                        out.append((i, dict(L=L, b=b, R=R)))
                        used.add(R)
                    break
            if R in used:
                break
    return out


def atr_list(h, l, c, n=14):
    tr = [h[0] - l[0]] + [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, len(c))]
    out, a = [None] * len(c), None
    for i, x in enumerate(tr):
        a = x if a is None else a + (x - a) / n
        out[i] = a if i >= n else None
    return out


def detect_all(cd):
    o, h, l, c, v = (np.asarray(cd[k], dtype=float) for k in "ohlcv")
    hi, lo = pivots(h, l)
    atr = atr_list(h, l, c)
    R = {"OBO (omuz-baş-omuz)": head_shoulders(o, h, l, c, hi, lo),
         "TOBO (ters omuz-baş-omuz)": head_shoulders(o, h, l, c, hi, lo, inverse=True),
         "İkili tepe": double(o, h, l, c, hi, lo, bottom=False),
         "İkili dip": double(o, h, l, c, hi, lo, bottom=True),
         "Boğa bayrağı": flags(o, h, l, c, v, atr, True),
         "Ayı bayrağı": flags(o, h, l, c, v, atr, False),
         "Fincan-kulp": cup_handle(o, h, l, c, hi)}
    R.update(triangles(o, h, l, c, hi, lo))
    return R
