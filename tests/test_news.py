import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

import news
from storage import Store

RSS = """<?xml version="1.0"?><rss><channel>
<item><title>Tüpraş'tan bedelli sermaye artırımı kararı - Ekonomim</title><source>Ekonomim</source>
<pubDate>Sat, 28 Nov 2026 09:00:00 GMT</pubDate><link>https://x/1</link></item>
<item><title>Tüpraş'tan bedelli sermaye artırımı kararı - Paratic</title><source>Paratic</source>
<pubDate>Sat, 28 Nov 2026 08:00:00 GMT</pubDate><link>https://x/2</link></item>
<item><title>Eski haber - Kaynak</title><source>Kaynak</source>
<pubDate>Mon, 02 Nov 2026 08:00:00 GMT</pubDate><link>https://x/3</link></item>
</channel></rss>"""

GOOD = {"ilgili_haber_sayisi": 1, "olaylar": [{"baslik": "Bedelli sermaye artırımı", "tur": "sermaye_artirimi_bedelli",
        "etki": "olumsuz", "onem": "yuksek", "aciklama": "Hisse sayısı artacak"}], "duygu": "olumsuz",
        "risk": "yuksek", "guven": "yuksek", "ozet": "Bedelli artırım kararı alındı.",
        "olasi_senaryo": "Kısa vadede satış baskısı olabilir."}


class FakeClient:
    def __init__(self, payload=GOOD, stop="end_turn"):
        self.calls, self.payload, self.stop = [], payload, stop
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        return SimpleNamespace(stop_reason=self.stop,
                               content=[SimpleNamespace(type="thinking", thinking=""),
                                        SimpleNamespace(type="text", text=json.dumps(self.payload))])


def test_parse_rss_dedupes_and_filters_old():
    items = news.parse_rss(RSS, days=7, now=datetime(2026, 11, 29, tzinfo=timezone.utc))
    assert len(items) == 1                                  # kopya ve 7 günden eski olan atıldı
    assert items[0]["title"] == "Tüpraş'tan bedelli sermaye artırımı kararı" and items[0]["source"] == "Ekonomim"


def test_query():
    assert news.query_for("bist", "AKSA.IS") == '"Aksa Akrilik"'
    assert news.query_for("bist", "TUPRS.IS") == '"Tüpraş" OR TUPRS'
    assert news.query_for("crypto", "BTCUSDT") == '"Bitcoin" kripto'
    assert news.query_for("bist", "XYZAB.IS") == "XYZAB hisse"


def test_analyze_request_shape(monkeypatch):
    monkeypatch.setenv("HABER_MODEL", "claude-opus-5-5")
    c = FakeClient()
    a = news.analyze("TUPRS", [{"title": "t", "source": "s", "date": "2026-11-28T00:00:00", "link": ""}], "ctx", c)
    assert a["risk"] == "yuksek"
    kw = c.calls[0]
    assert kw["model"] == "claude-opus-5-5" and kw["fallbacks"] == "default"
    assert kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert kw["output_config"]["format"]["type"] == "json_schema" and kw["output_config"]["effort"] == "medium"
    assert "<haberler>" in kw["messages"][0]["content"] and "ctx" in kw["messages"][0]["content"]
    assert "thinking" not in kw and "temperature" not in kw
    with pytest.raises(RuntimeError):
        news.analyze("X", [{"title": "t", "source": "s", "date": "2026", "link": ""}], client=FakeClient(stop="refusal"))
    assert news.analyze("X", [])["ilgili_haber_sayisi"] == 0   # haber yoksa yapay zekâya gitmez


def test_schema_is_strict():
    def walk(s):
        if s.get("type") == "object":
            assert s["additionalProperties"] is False and set(s["required"]) == set(s["properties"])
            for v in s["properties"].values():
                walk(v)
        if s.get("type") == "array":
            walk(s["items"])
    walk(news.SCHEMA)


def test_decision_rules(monkeypatch):
    base = {**GOOD, "olaylar": [], "risk": "dusuk", "duygu": "notr", "guven": "orta"}
    assert news.decision(GOOD) == "engelle"
    assert news.decision({**base, "risk": "orta"}) == "dikkat"
    assert news.decision({**base, "duygu": "olumsuz"}) == "dikkat"
    pos_ev = [{"baslik": "x", "tur": "temettu", "etki": "olumlu", "onem": "orta", "aciklama": ""}]
    assert news.decision({**base, "duygu": "olumlu", "olaylar": pos_ev}) == "olumlu"
    assert news.decision({**base, "duygu": "olumlu"}) == "notr"                      # sadece ton, olay yok
    assert news.decision({**base, "duygu": "olumlu", "guven": "dusuk", "olaylar": pos_ev}) == "notr"
    assert news.decision(base) == "notr"
    monkeypatch.setenv("HABER_FILTRESI", "uyari"); assert not news.blocks("engelle")
    monkeypatch.setenv("HABER_FILTRESI", "engelle"); assert news.blocks("engelle") and not news.blocks("dikkat")


def test_get_uses_cache(tmp_path):
    store = Store(str(tmp_path / "n.db"))
    calls = []
    def fetcher(m, s):
        calls.append(s); return [{"title": "t", "source": "s", "date": "2026-11-28T00:00:00", "link": ""}]
    c = FakeClient()
    n1 = news.get(store, "bist", "TUPRS.IS", client=c, fetcher=fetcher)
    n2 = news.get(store, "bist", "TUPRS.IS", client=c, fetcher=fetcher)
    assert n1["decision"] == "engelle" and n2["ts"] == n1["ts"] and len(c.calls) == 1   # ikincisi önbellekten
    news.get(store, "bist", "TUPRS.IS", refresh=True, client=c, fetcher=fetcher)
    assert len(c.calls) == 2
    txt = news.format_news("TUPRS", n1)
    assert "YÜKSEK" in txt and "Olası senaryo" in txt and "Yatırım tavsiyesi değildir" in txt


def test_command_disabled(tmp_path, monkeypatch):
    from commands import UserError, cmd_haber
    monkeypatch.setenv("HABER_FILTRESI", "kapali")
    with pytest.raises(UserError, match="kapalı"):
        cmd_haber(Store(str(tmp_path / "n.db")), None, ["THYAO"])


def test_scan_annotates_signals(tmp_path, monkeypatch):
    import scanner, strategy
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setenv("HABER_FILTRESI", "engelle")
    store = Store(str(tmp_path / "n.db"))
    monkeypatch.setattr(news, "get", lambda store, m, s, context="": {"decision": "engelle", "analysis": GOOD,
                                                                       "time": "x", "items": []})
    st = strategy.Setup("uygun", 100.0, stop=95.0, target=115.0, rr=3.0, regime="yukselen")
    bo = strategy.Breakout(False, 100.0, None, [], "yukselen")
    rows = [("bist", "AAA.IS", st, bo)]
    nm = scanner.news_for_signals(store, rows)
    txt = scanner.format_scan(rows, 0, "bist", newsmap=nm)
    assert "Haber riski YÜKSEK" in txt and "(bekletiliyor)" in txt


def test_position_news_alert(tmp_path, monkeypatch):
    import positions
    from storage import Position
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    store = Store(str(tmp_path / "n.db"))
    p = Position(1, "bist", "AAA.IS", 100.0, 95.0, 95.0, 100.0, "2026-11-27")
    state = {"dec": "notr"}
    monkeypatch.setattr(news, "get", lambda store, m, s, context="": {"decision": state["dec"], "analysis": GOOD,
                                                                       "time": "x", "items": []})
    assert positions.news_check(store, p, 1000.0) == []            # nötr: bildirim yok
    state["dec"] = "engelle"
    assert positions.news_check(store, p, 2000.0) == []            # 6 saat dolmadı
    msgs = positions.news_check(store, p, 1000.0 + 7 * 3600)
    assert len(msgs) == 1 and "pozisyon #1" in msgs[0]
    assert positions.news_check(store, p, 1000.0 + 14 * 3600) == []  # aynı risk tekrar bildirilmez


@pytest.mark.parametrize("title,sym,rel,tur", [
    ("Tüpraş'tan bedelli sermaye artırımı kararı", "TUPRS.IS", True, "sermaye_artirimi_bedelli"),
    ("Dev derbide Tüpraş Stadyumu'nda dondurucu gece", "TUPRS.IS", False, None),
    ("Kocaeli'de iş arayanlara fırsat: Tüpraş projesine 4 işçi alınacak", "TUPRS.IS", False, None),
    ("Türk Telekom yeni tarifesini açıkladı", "THYAO.IS", False, None),
    ("THY'den rekor kâr açıklaması", "THYAO.IS", True, "bilanco_kar"),
    ("Bimeks hisseleri yükseldi", "BIMAS.IS", False, None),
    ("İsrail polisi Türk turisti Mescid-i Aksa'da gözaltına aldı", "AKSA.IS", False, None),
    ("SPK'dan Pasifik Eurasia hisselerinde manipülasyon suç duyurusu", "PASEU.IS", True, "spk_sorusturma_ceza"),
    ("Reeder'da icra ve iflas süreci", "REEDR.IS", True, "diger"),
    ("Aselsan'ın yeni sözleşmesi imzalandı", "ASELS.IS", True, "yeni_is_sozlesme"),
    ("Ford Otosan bedelsiz sermaye artırımı için SPK'ya başvurdu", "FROTO.IS", True, "sermaye_artirimi_bedelsiz"),
])
def test_rules(title, sym, rel, tur):
    assert news.relevant(title, sym) is rel
    a = news.analyze_rules(sym, [{"title": title, "source": "x", "date": "2026-11-28", "link": ""}])
    assert (a["olaylar"][0]["tur"] if a["olaylar"] else None) == tur
    assert a["yontem"] == "kural"


def test_rules_decision_and_method(monkeypatch, tmp_path):
    items = [{"title": t, "source": "x", "date": "2026-11-28", "link": ""} for t in
             ["Tüpraş'tan bedelli sermaye artırımı kararı", "Tüpraş hisseleri düştü", "Tüpraş temettü takvimi"]]
    a = news.analyze_rules("TUPRS.IS", items)
    assert news.decision(a) == "engelle" and a["ilgili_haber_sayisi"] == 3
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("HABER_ANALIZ", "otomatik")
    assert news.method() == "kural" and news.enabled()          # anahtar yoksa ücretsiz yöntem
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert news.method() == "yapayzeka"
    monkeypatch.setenv("HABER_ANALIZ", "kural")
    assert news.method() == "kural"
    n = news.get(Store(str(tmp_path / "r.db")), "bist", "TUPRS.IS", fetcher=lambda m, s: items)
    assert n["analysis"]["yontem"] == "kural" and "anahtar kelime" in news.format_news("TUPRS", n)


def test_sports_headlines_filtered():
    import news
    for t in ["Türk Hava Yolları, Göztepe Deplasmanında Set Vermeden Kazandı", "Göztepe - Türk Hava Yolları / Fotoğraflar"]:
        assert news.IRRELEVANT.search(t.lower())
    assert not news.IRRELEVANT.search("türk hava yolları yeni uçak siparişi verdi")


def test_rule_fixes_from_labelled_set():
    """Gerçek başlıklardan oluşan etiketli setteki hatalar (Aralık 2026 testi)."""
    import news

    def dec(sym, title):
        it = [{"title": title, "date": "2026-09-17", "source": "t", "link": ""}]
        a = news.analyze_rules(sym, it)
        return a["ilgili_haber_sayisi"], [e["etki"] for e in a["olaylar"]], news.decision(a)
    assert dec("SASA.IS", "SASA bedelli sermaye artırımı kararı aldı")[2] == "engelle"     # kod büyük harfle
    assert dec("SASA.IS", "sasalı çiftçiler hasada başladı")[0] == 0                       # küçük harf kelime değil
    assert dec("SKBNK.IS", "Şekerbank hissesi 10 günde yüzde 50 düştü!")[1] == ["olumsuz"]
    assert dec("FROTO.IS", "FROTO neden düştü? İşte 5 kritik sebep")[1] == ["olumsuz"]
    assert dec("GARAN.IS", "Garanti BBVA'nın kredi notunu Moody's yükseltti")[1] == ["olumlu"]
    assert dec("AKBNK.IS", "Akbank'a 2 milyar liralık vergi cezası")[2] == "dikkat"


def test_third_party_and_namesake_not_severe():
    import news

    def dec(sym, title):
        a = news.analyze_rules(sym, [{"title": title, "date": "2026-10-04", "source": "t", "link": ""}])
        return news.decision(a)
    assert dec("TUPRS.IS", "Tüpraş, Petkim ve Opet'e Hizmet Veren Türk Şirketi İflas Etti!") != "engelle"
    assert dec("ARCLK.IS", "Arçelik, Tofaş, Aselsan referansları arasındaydı: 27 yıllık şirket konkordato ilan etti") != "engelle"
    assert dec("THYAO.IS", "Kıbrıs Türk Hava Yolları neden iflas etmişti?") != "engelle"
    assert dec("ULKER.IS", "Güllü'nün kızı Tuğyan Gültem Ülker gözaltına alındı") != "engelle"
    assert dec("VESTL.IS", "Vestel konkordato ilan etti") == "engelle"
