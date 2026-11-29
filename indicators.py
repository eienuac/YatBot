"""Teknik göstergeler (saf fonksiyonlar)."""


def sma(closes, n):
    if n <= 0 or len(closes) < n:
        return None
    return sum(closes[-n:]) / n


def rsi(closes, period=14):
    """Wilder RSI."""
    if len(closes) < period + 1:
        return None
    gain = loss = 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        gain += max(d, 0.0)
        loss += max(-d, 0.0)
    ag, al = gain / period, loss / period
    for i in range(period + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (period - 1) + max(d, 0.0)) / period
        al = (al * (period - 1) + max(-d, 0.0)) / period
    if al == 0:
        return 100.0
    return 100 - 100 / (1 + ag / al)


def pct_change(closes, n):
    """Son kapanışın n mum önceki kapanışa göre yüzde değişimi."""
    if len(closes) < n + 1 or closes[-1 - n] == 0:
        return None
    return (closes[-1] / closes[-1 - n] - 1) * 100


def ma_state(closes, fast, slow):
    """Hızlı ortalama yavaşın üstündeyse 'up', altındaysa 'down'."""
    f, s = sma(closes, fast), sma(closes, slow)
    if f is None or s is None:
        return None
    return "up" if f > s else "down"


def ema_series(xs, n):
    """EMA serisi; xs[n-1:] ile hizalı."""
    if len(xs) < n:
        return []
    k, e = 2 / (n + 1), sum(xs[:n]) / n
    out = [e]
    for x in xs[n:]:
        e = x * k + e * (1 - k)
        out.append(e)
    return out


def macd(closes, fast=12, slow=26, signal=9):
    """(macd, sinyal, histogram) veya None."""
    if len(closes) < slow + signal:
        return None
    ef, es = ema_series(closes, fast)[slow - fast:], ema_series(closes, slow)
    line = [a - b for a, b in zip(ef, es)]
    sig = ema_series(line, signal)
    return line[-1], sig[-1], line[-1] - sig[-1]


def last_cross(closes, fast, slow):
    """(şimdiki durum 'up'/'down', son kesişimden beri geçen mum sayısı).
    Veride kesişim yoksa mum sayısı None. 0 = son mumda kesişti."""
    if len(closes) < slow:
        return None, None
    ps = [0.0]
    for x in closes:
        ps.append(ps[-1] + x)

    def state(i):  # closes[:i+1] ile durum
        f = (ps[i + 1] - ps[i + 1 - fast]) / fast
        s = (ps[i + 1] - ps[i + 1 - slow]) / slow
        return "up" if f > s else "down"

    last = len(closes) - 1
    cur = state(last)
    for i in range(last - 1, slow - 2, -1):
        if state(i) != cur:
            return cur, last - 1 - i
    return cur, None
