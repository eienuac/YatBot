"""Mum kalıpları ve formasyonlar: literatürdeki standart, ölçülebilir tanımlar (Nison, Bulkowski).
Her fonksiyon i. mumda kalıp oluştu mu? (sadece <= i verisi, ileriye bakmaz)
c: {'o','h','l','c','v'} listeleri."""


def _body(c, i):
    return abs(c["c"][i] - c["o"][i])


def _rng(c, i):
    return c["h"][i] - c["l"][i]


def _green(c, i):
    return c["c"][i] > c["o"][i]


def _red(c, i):
    return c["c"][i] < c["o"][i]


def _avg_body(c, i, n=10):
    if i < n:
        return None
    return sum(_body(c, k) for k in range(i - n, i)) / n


def _prior_decline(c, i, n=5):
    """Kalıptan önce kısa vadeli düşüş: kalıbın ilk mumundan önceki kapanış, n gün öncesinin altında."""
    return i >= n + 3 and c["c"][i - 1] < c["c"][i - 1 - n]


# ---------------- tek / çok mum kalıpları (dönüş, yükseliş yönlü) ----------------
def bullish_engulfing(c, i):
    """Yutan boğa: kırmızı mumun gövdesini yeşil mum tamamen yutar (düşüşten sonra)."""
    if i < 1 or not (_red(c, i - 1) and _green(c, i)) or not _prior_decline(c, i):
        return False
    return c["o"][i] <= c["c"][i - 1] and c["c"][i] >= c["o"][i - 1] and _body(c, i) > _body(c, i - 1)


def hammer(c, i):
    """Çekiç: küçük gövde üstte, alt gölge gövdenin en az 2 katı, üst gölge çok kısa (düşüşten sonra)."""
    r = _rng(c, i)
    if r <= 0 or not _prior_decline(c, i):
        return False
    body = _body(c, i)
    lower = min(c["o"][i], c["c"][i]) - c["l"][i]
    upper = c["h"][i] - max(c["o"][i], c["c"][i])
    return body <= 0.35 * r and lower >= 2 * max(body, 1e-12) and lower >= 0.6 * r and upper <= 0.1 * r


def piercing_line(c, i):
    """Delen mum: uzun kırmızı mumdan sonra yeşil mum, onun gövde ortasının üstünde kapanır."""
    if i < 1 or not (_red(c, i - 1) and _green(c, i)) or not _prior_decline(c, i):
        return False
    ab = _avg_body(c, i - 1)
    if not ab or _body(c, i - 1) < ab:
        return False
    mid = (c["o"][i - 1] + c["c"][i - 1]) / 2
    return c["o"][i] < c["c"][i - 1] and mid < c["c"][i] < c["o"][i - 1]


def morning_star(c, i):
    """Sabah yıldızı: uzun kırmızı, küçük gövdeli mum, sonra ilk mumun gövde ortasını geçen yeşil mum."""
    if i < 2 or not _prior_decline(c, i - 1):
        return False
    ab = _avg_body(c, i - 2)
    if not ab:
        return False
    first_long_red = _red(c, i - 2) and _body(c, i - 2) >= ab
    small_mid = _body(c, i - 1) <= 0.3 * _body(c, i - 2)
    mid = (c["o"][i - 2] + c["c"][i - 2]) / 2
    return first_long_red and small_mid and _green(c, i) and c["c"][i] > mid


def three_white_soldiers(c, i):
    """Üç beyaz asker: art arda 3 güçlü yeşil mum, her biri öncekinin gövdesinde açılıp daha yukarıda kapanır."""
    if i < 12:
        return False
    ab = _avg_body(c, i - 2)
    if not ab:
        return False
    for k in (i - 2, i - 1, i):
        if not _green(c, k) or _body(c, k) < 0.6 * ab:
            return False
        if c["h"][k] - c["c"][k] > 0.3 * _body(c, k):      # kısa üst gölge
            return False
    for k in (i - 1, i):
        if not (c["o"][k - 1] <= c["o"][k] <= c["c"][k - 1] and c["c"][k] > c["c"][k - 1]):
            return False
    return True


def bullish_harami(c, i):
    """Boğa harami: uzun kırmızı mumun gövdesi içinde kalan küçük yeşil mum (düşüşten sonra)."""
    if i < 1 or not (_red(c, i - 1) and _green(c, i)) or not _prior_decline(c, i):
        return False
    ab = _avg_body(c, i - 1)
    if not ab or _body(c, i - 1) < ab:
        return False
    return c["c"][i - 1] <= c["o"][i] and c["c"][i] <= c["o"][i - 1] and _body(c, i) <= 0.5 * _body(c, i - 1)


# ---------------- formasyonlar / sıkışma kırılımları ----------------
def inside_bar_breakout(c, i):
    """İç mum kırılımı: önceki mum bir önceki mumun içinde kaldı (sıkışma); bugün iç mumun tepesi aşıldı."""
    if i < 2:
        return False
    inside = c["h"][i - 1] < c["h"][i - 2] and c["l"][i - 1] > c["l"][i - 2]
    return inside and c["c"][i] > c["h"][i - 1]


def nr7_breakout(c, i):
    """NR7 kırılımı: önceki mumun aralığı son 7 mumun en darı (sıkışma); bugün o mumun tepesi aşıldı."""
    if i < 8:
        return False
    r = _rng(c, i - 1)
    narrow = all(r < _rng(c, k) for k in range(i - 7, i - 1))
    return narrow and c["c"][i] > c["h"][i - 1]


def double_bottom(c, i, k=5, tol=0.03, min_gap=10, max_gap=80, min_peak=0.05):
    """İkili dip: iki dip birbirine %3 yakın, aralarında en az %5 yüksek bir tepe; bugün o tepe (boyun) aşıldı.
    Dipler ancak k mum sonra kesinleşen salınım dipleri (ileriye bakmaz)."""
    if i < max_gap + 2 * k:
        return False
    lows = [j for j in range(i - max_gap - k, i - k + 1)
            if c["l"][j] == min(c["l"][j - k:j + k + 1])]
    if len(lows) < 2:
        return False
    for a in range(len(lows) - 1):
        j1, j2 = lows[a], lows[-1]
        if not (min_gap <= j2 - j1 <= max_gap):
            continue
        l1, l2 = c["l"][j1], c["l"][j2]
        if abs(l2 / l1 - 1) > tol:
            continue
        neck = max(c["h"][j1:j2 + 1])
        if neck < max(l1, l2) * (1 + min_peak):
            continue
        # boyun bugün ilk kez aşıldı
        if c["c"][i] > neck and max(c["c"][j2:i]) <= neck:
            return True
    return False


PATTERNS = {
    "Yutan boğa": bullish_engulfing,
    "Çekiç": hammer,
    "Delen mum": piercing_line,
    "Sabah yıldızı": morning_star,
    "Üç beyaz asker": three_white_soldiers,
    "Boğa harami": bullish_harami,
    "İç mum kırılımı": inside_bar_breakout,
    "NR7 kırılımı": nr7_breakout,
    "İkili dip": double_bottom,
}


def detect(c, i=None):
    """i. mumda (varsayılan son mum) oluşan kalıpların adları."""
    i = len(c["c"]) - 1 if i is None else i
    return [name for name, fn in PATTERNS.items() if fn(c, i)]
