"""Teknik göstergeler (saf fonksiyonlar).

*_series fonksiyonları girdiyle aynı uzunlukta liste döner; hesaplanamayan
baştaki elemanlar None olur. Diğerleri sadece son değeri döner."""


# ---------------- hareketli ortalamalar ----------------
def sma(closes, n):
    if n <= 0 or len(closes) < n:
        return None
    return sum(closes[-n:]) / n


def sma_series(xs, n):
    out, s = [None] * len(xs), 0.0
    for i, x in enumerate(xs):
        s += x
        if i >= n:
            s -= xs[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def ema_series(xs, n):
    """EMA; ilk değer ilk n elemanın ortalaması."""
    out = [None] * len(xs)
    if len(xs) < n:
        return out
    k, e = 2 / (n + 1), sum(xs[:n]) / n
    out[n - 1] = e
    for i in range(n, len(xs)):
        e = xs[i] * k + e * (1 - k)
        out[i] = e
    return out


def ma_state(closes, fast, slow):
    """Hızlı ortalama yavaşın üstündeyse 'up', altındaysa 'down'."""
    f, s = sma(closes, fast), sma(closes, slow)
    if f is None or s is None:
        return None
    return "up" if f > s else "down"


def last_cross(closes, fast, slow):
    """(şimdiki durum 'up'/'down', son kesişimden beri geçen mum sayısı).
    Veride kesişim yoksa mum sayısı None. 0 = son mumda kesişti."""
    if len(closes) < slow:
        return None, None
    f, s = sma_series(closes, fast), sma_series(closes, slow)
    states = ["up" if f[i] > s[i] else "down" for i in range(slow - 1, len(closes))]
    cur = states[-1]
    for j in range(len(states) - 2, -1, -1):
        if states[j] != cur:
            return cur, len(states) - 2 - j
    return cur, None


def pct_change(closes, n):
    """Son kapanışın n mum önceki kapanışa göre yüzde değişimi."""
    if len(closes) < n + 1 or closes[-1 - n] == 0:
        return None
    return (closes[-1] / closes[-1 - n] - 1) * 100


# ---------------- RSI ----------------
def rsi_series(closes, period=14):
    """Wilder RSI."""
    out = [None] * len(closes)
    if len(closes) < period + 1:
        return out
    gain = loss = 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        gain += max(d, 0.0)
        loss += max(-d, 0.0)
    ag, al = gain / period, loss / period

    def val():
        return 100.0 if al == 0 else 100 - 100 / (1 + ag / al)

    out[period] = val()
    for i in range(period + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (period - 1) + max(d, 0.0)) / period
        al = (al * (period - 1) + max(-d, 0.0)) / period
        out[i] = val()
    return out


def rsi(closes, period=14):
    return rsi_series(closes, period)[-1] if len(closes) > period else None


# ---------------- MACD ----------------
def macd_series(closes, fast=12, slow=26, signal=9):
    """(macd çizgisi, sinyal, histogram) serileri."""
    ef, es = ema_series(closes, fast), ema_series(closes, slow)
    line = [a - b if a is not None and b is not None else None for a, b in zip(ef, es)]
    start = slow - 1
    sig_part = ema_series([x for x in line[start:]], signal) if len(closes) > start else []
    sig = [None] * start + sig_part
    hist = [a - b if a is not None and b is not None else None for a, b in zip(line, sig)]
    return line, sig, hist


def macd(closes, fast=12, slow=26, signal=9):
    """(macd, sinyal, histogram) son değerleri veya None."""
    if len(closes) < slow + signal:
        return None
    line, sig, hist = macd_series(closes, fast, slow, signal)
    return line[-1], sig[-1], hist[-1]


# ---------------- Bollinger ----------------
def bollinger_series(closes, n=20, k=2.0):
    mid, up, lo = sma_series(closes, n), [None] * len(closes), [None] * len(closes)
    for i in range(n - 1, len(closes)):
        w = closes[i - n + 1:i + 1]
        sd = (sum((x - mid[i]) ** 2 for x in w) / n) ** 0.5
        up[i], lo[i] = mid[i] + k * sd, mid[i] - k * sd
    return mid, up, lo


def bollinger(closes, n=20, k=2.0):
    """{'mid','up','lo','pct_b','width'} veya None.
    pct_b: 0 = alt bant, 1 = üst bant, <0 alt bandın altı, >1 üst bandın üstü.
    width: bant genişliği / orta bant (sıkışma tespiti için)."""
    if len(closes) < n:
        return None
    mid, up, lo = (s[-1] for s in bollinger_series(closes[-n:], n, k))
    span = up - lo
    return {"mid": mid, "up": up, "lo": lo,
            "pct_b": (closes[-1] - lo) / span if span else 0.5,
            "width": span / mid if mid else 0.0}


def bb_width_series(closes, n=20, k=2.0):
    mid, up, lo = bollinger_series(closes, n, k)
    return [(u - l) / m if m else None for m, u, l in zip(mid, up, lo)
            if m is not None]


# ---------------- Stochastic ----------------
def stochastic(high, low, close, k=14, smooth=3, d=3):
    """Yavaş stokastik (%K, %D) veya None. 20 altı aşırı satım, 80 üstü aşırı alım."""
    if len(close) < k + smooth + d - 2:
        return None
    raw = []
    for i in range(k - 1, len(close)):
        hh, ll = max(high[i - k + 1:i + 1]), min(low[i - k + 1:i + 1])
        raw.append(50.0 if hh == ll else 100 * (close[i] - ll) / (hh - ll))
    ks = [x for x in sma_series(raw, smooth) if x is not None]
    ds = [x for x in sma_series(ks, d) if x is not None]
    return ks[-1], ds[-1]


# ---------------- ADX ----------------
def adx(high, low, close, n=14):
    """(ADX, +DI, -DI) veya None. ADX trendin GÜCÜNÜ ölçer, yönünü DI'lar gösterir."""
    if len(close) < 2 * n + 1:
        return None
    tr, pdm, mdm = [], [], []
    for i in range(1, len(close)):
        up, down = high[i] - high[i - 1], low[i - 1] - low[i]
        pdm.append(up if up > down and up > 0 else 0.0)
        mdm.append(down if down > up and down > 0 else 0.0)
        tr.append(max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1])))
    atr, p, m = sum(tr[:n]), sum(pdm[:n]), sum(mdm[:n])

    def dis():
        if atr == 0:
            return 0.0, 0.0
        return 100 * p / atr, 100 * m / atr

    def dx():
        pdi, mdi = dis()
        return 100 * abs(pdi - mdi) / (pdi + mdi) if pdi + mdi else 0.0

    dxs = [dx()]
    for i in range(n, len(tr)):
        atr, p, m = atr - atr / n + tr[i], p - p / n + pdm[i], m - m / n + mdm[i]
        dxs.append(dx())
    if len(dxs) < n:
        return None
    a = sum(dxs[:n]) / n
    for x in dxs[n:]:
        a = (a * (n - 1) + x) / n
    pdi, mdi = dis()
    return a, pdi, mdi


# ---------------- hacim ----------------
def volume_ratio(volume, n=20):
    """Son KAPANMIŞ mumun hacmi / önceki n mumun ortalaması.
    (Açık mumun hacmi henüz eksik olduğu için kullanılmaz.)"""
    if len(volume) < n + 2:
        return None
    avg = sum(volume[-n - 2:-2]) / n
    return volume[-2] / avg if avg else None


# ---------------- seri versiyonlar (backtest için, ileriye bakmaz) ----------------
def _roll_mean(xs, n):
    out = [None] * len(xs)
    for i in range(n - 1, len(xs)):
        w = xs[i - n + 1:i + 1]
        if all(x is not None for x in w):
            out[i] = sum(w) / n
    return out


def atr_series(high, low, close, n=14):
    """Wilder ATR: ortalama gerçek aralık (oynaklık ölçüsü)."""
    out = [None] * len(close)
    if len(close) < n + 1:
        return out
    tr = [None] + [max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
                   for i in range(1, len(close))]
    a = sum(tr[1:n + 1]) / n
    out[n] = a
    for i in range(n + 1, len(close)):
        a = (a * (n - 1) + tr[i]) / n
        out[i] = a
    return out


def stoch_series(high, low, close, k=14, smooth=3, d=3):
    raw = [None] * len(close)
    for i in range(k - 1, len(close)):
        hh, ll = max(high[i - k + 1:i + 1]), min(low[i - k + 1:i + 1])
        raw[i] = 50.0 if hh == ll else 100 * (close[i] - ll) / (hh - ll)
    ks = _roll_mean(raw, smooth)
    return ks, _roll_mean(ks, d)


def pivots(high, low, k=5):
    """Salınım tepe/dipleri: (indeks, 'H'/'L', fiyat). j noktası ancak j+k'da kesinleşir."""
    out = []
    for j in range(k, len(high) - k):
        if high[j] == max(high[j - k:j + k + 1]):
            out.append((j, "H", high[j]))
        if low[j] == min(low[j - k:j + k + 1]):
            out.append((j, "L", low[j]))
    return out


def adx_series(high, low, close, n=14):
    """(ADX, +DI, -DI) serileri (Wilder). ADX trendin gücü, DI'lar yönü."""
    N = len(close)
    adx, pdi, mdi = [None] * N, [None] * N, [None] * N
    if N < 2 * n + 2:
        return adx, pdi, mdi
    tr, pdm, mdm = [0.0] * N, [0.0] * N, [0.0] * N
    for i in range(1, N):
        up, dn = high[i] - high[i - 1], low[i - 1] - low[i]
        pdm[i] = up if up > dn and up > 0 else 0.0
        mdm[i] = dn if dn > up and dn > 0 else 0.0
        tr[i] = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
    a, p, m = sum(tr[1:n + 1]), sum(pdm[1:n + 1]), sum(mdm[1:n + 1])
    dxs = []
    for i in range(n, N):
        if i > n:
            a, p, m = a - a / n + tr[i], p - p / n + pdm[i], m - m / n + mdm[i]
        pd_, md_ = (100 * p / a, 100 * m / a) if a else (0.0, 0.0)
        pdi[i], mdi[i] = pd_, md_
        dxs.append(100 * abs(pd_ - md_) / (pd_ + md_) if pd_ + md_ else 0.0)
        if len(dxs) == n:
            adx[i] = sum(dxs) / n
        elif len(dxs) > n:
            adx[i] = (adx[i - 1] * (n - 1) + dxs[-1]) / n
    return adx, pdi, mdi


def prev_max_series(xs, n):
    """i. eleman: önceki n değerin (bugün hariç) en büyüğü."""
    out = [None] * len(xs)
    for i in range(n, len(xs)):
        out[i] = max(xs[i - n:i])
    return out
