# Fiyat Alarm Botu (kişisel)

Kripto (Binance) ve BIST (Yahoo Finance) için Telegram'dan fiyat, yüzde değişim,
RSI ve hareketli ortalama kesişimi alarmları + günlük özet.

> ⚠️ Yatırım tavsiyesi değildir. BIST verisi ~15 dk gecikmeli olabilir; yfinance resmi
> olmayan bir kaynaktır ve sadece kişisel kullanım içindir.

## Windows kurulumu

1. **Python kur:** https://www.python.org/downloads/ — kurulumda
   **"Add python.exe to PATH"** kutusunu işaretle.
2. **Telegram botu oluştur:** Telegram'da `@BotFather` → `/newbot` → isim ver →
   sana verdiği **token**'ı kopyala. Token'ı kimseyle paylaşma.
3. Bu klasörde **`baslat.bat`**'a çift tıkla. İlk seferde kütüphaneleri kurar ve
   `.env` dosyasını Not Defteri'nde açar. `TELEGRAM_TOKEN=` satırına token'ı yapıştır, kaydet.
4. `baslat.bat`'ı tekrar çalıştır. Telegram'da botuna **/start** yaz →
   bot sana ID'ni söyler. Onu `.env` içindeki `TELEGRAM_OWNER_ID=` satırına yaz.
5. `baslat.bat`'ı bir kez daha çalıştır. Artık hazır, `/yardim` yaz.

Bot sadece `TELEGRAM_OWNER_ID`'deki hesaba cevap verir, başkalarını yok sayar.

## Komutlar

| Komut | Açıklama |
|---|---|
| `/alarm BTC > 100000` | Fiyat eşiği (yön yazmazsan güncel fiyata göre seçilir) |
| `/degisim BTC -5 1h` | 1 saatte %5 düşüş (pencere: `1h`, `4h`, `24h`) |
| `/rsi THYAO < 30 4h` | RSI(14) eşiği (mum: `5m 15m 1h 4h 1d`) |
| `/kesisim BTC 50 200 1d` | MA50/MA200 kesişimi (golden / death cross) |
| `/kosul BTC rsi<30 fiyat>ma200` | Kombine alarm: koşulların **hepsi** sağlanınca bildirir |
| `/gostergeler` | `/kosul`'da kullanılabilecek göstergeler |
| `/check THYAO` | Grafik + tüm göstergelerin özeti (en fazla 3 sembol) |
| `/alim THYAO` | Alım kurulumu kontrol listesi + destek/direnç grafiği |
| `/firsat` · `/firsat bist` · `/firsat kripto` | ~77 BIST hissesi + en hacimli 40 coin + takip listesini tarar, `/alim` şartlarına uyanları listeler |
| `/firsat otomatik 18:30 [bist\|kripto\|hepsi]` · `/firsat kapat` | Her gün belirtilen saatte otomatik tarama (yeni fırsatlar 🆕) |
| `/pozisyon THYAO 330 [stop]` | Aldığın pozisyonu takibe al: stop her gün otomatik yükselir, stopa gelince haber verir |
| `/pozisyonlar` · `/kapat 1 [satış fiyatı]` | Açık pozisyonların durumu · takipten çıkar |
| `/tara` veya `/tara BTC THYAO` | Takip listesinde (veya yazılanlarda) alıma uygun olanları bulur |
| `/backtest THYAO` | `/alim` stratejisinin geçmiş performansı |
| `/backtest THYAO rsi<30 fiyat>ma200` | Koşulların geçmişte oluştuğunda sonrasında ne olduğu |
| `/liste`, `/sil 3`, `/sil hepsi` | Alarm yönetimi |
| `/fiyat BTC THYAO` | Anlık fiyat + günlük değişim |
| `/takip BTC THYAO`, `/cikar BTC` | Günlük özet listesi |
| `/ozet`, `/ozet 09:00`, `/ozet kapat` | Özeti şimdi gönder / her gün gönder / kapat |

Bir alarm tetiklenince, koşul bozulup tekrar sağlanana kadar ve en az 1 saat
geçmeden yeniden bildirmez (fiyat eşik etrafında dalgalanınca mesaj yağmuru olmaz).

## Kombine alarm (`/kosul`)

Biçim: `gösterge<değer@zaman` veya `gösterge>gösterge@zaman`. Zaman yazılmazsa `1d`.

| Gösterge | Anlamı |
|---|---|
| `fiyat` | Son kapanış |
| `rsi` | RSI(14), 0-100 |
| `stoch` | Stochastic %K(14,3,3), 0-100 |
| `macd` | MACD histogramı (>0 yükseliş momentumu) |
| `adx` | ADX(14) trend gücü |
| `hacim` | Son kapanmış mumun hacmi / 20 mum ortalaması |
| `bb` | Bollinger %B (0 = alt bant, 1 = üst bant) |
| `ma50`, `ema21`… | Basit / üstel hareketli ortalama (2-300) |

```
/kosul BTC rsi<30 fiyat>ma200
/kosul ETH stoch<20@4h macd>0@4h
/kosul THYAO bb<0 hacim>1.5 adx<20
```

## `/check` neye bakıyor

- **Trend:** fiyatın MA20/50/200'e göre konumu, MA50/MA200 kesişimi, MACD, ADX yönü (+DI/-DI)
- **Trend gücü:** ADX (<20 yatay, >25 güçlü trend)
- **Aşırı alım/satım:** RSI (1s/4s/günlük), Stochastic, Bollinger bantları
- **Sıkışma:** Bollinger bant genişliği son 6 ayın en darındaysa
- **Hacim:** dünkü hacim / 20 günlük ortalama

ADX yüksekken trend göstergeleri, düşükken osilatörler (RSI/Stoch/Bollinger) daha anlamlıdır.
Hiçbir göstergesi tek başına "al/sat" sinyali değildir.

## `/alim` stratejisi: trendde desteğe geri çekilme

**Ana şartlar (hepsi gerekli):**
1. Fiyat > MA200 (uzun vadeli trend yukarı)
2. MA50 > MA200 (trend sağlam)
3. Fiyat en yakın desteğe en fazla 1.5 ATR uzaklıkta
4. RSI(14) ≤ 55 (aşırı ısınmamış)
5. Risk/getiri ≥ 1:2 (ilk direnç / başlangıç stopu = destek − 0.5 ATR)

**Teyit (en az biri):** Stochastic dipten dönüş · MACD histogramı yükseliyor ·
destekten tepki mumu · hacimli yeşil mum

**Bilgi (karara etki etmez):** göreceli güç: son 3 ayda hisse BIST 100'den (coin BTC'den) iyi mi?

**Çıkış:** iz süren stop. Stop = girişten beri en yüksek kapanış − 2.5 ATR, sadece yukarı gider.
Sabit satış hedefi yoktur; büyük trendler sonuna kadar takip edilir. `/pozisyon` bunu her gün senin için hesaplar.

Sonuç: ✅ uygun · 🟡 teyit bekliyor · 🟠 1 ana şart eksik · ❌ uygun değil.
Eşikler `strategy.py` başında değiştirilebilir.

### Neden iz süren stop? (77 BIST hissesi, 4 yıl, %0.2 komisyonla)

| Çıkış | İşlem | Kazanma | Ort. işlem | 2022-24 | 2024-26 |
|---|---|---|---|---|---|
| Sabit hedef (ilk direnç) | 1116 | %31 | %+0.24 | %+0.29 | %+0.15 |
| İz süren stop 2.5 ATR | 1099 | %24 | %+1.97 | %+2.69 | %+0.70 |

Kazanma oranı düşer ama kazançlar büyür; kârın büyük kısmı az sayıdaki büyük trendden gelir.
Denenip **eklenmeyen** filtreler: piyasa filtresi (XU100 > MA200), MA200 eğimi, hacimsiz geri çekilme,
yükselen dipler, RSI 35-50, başabaş stopu (etkisiz veya dönemler arasında tutarsız).

**Destek/direnç:** son ~1 yılın salınım tepe ve dipleri (iki yanında 5 mum) bulunur,
birbirine yakın olanlar (0.6 ATR) tek seviyede birleştirilir. "Temas" sayısı o seviyeye
kaç kez dönüldüğünü gösterir; çok temaslı seviyeler daha güçlü kabul edilir.

**Backtest:** canlı `/alim` ile birebir aynı kod çalışır, ileriye bakmaz (testle doğrulanır).
Giriş sinyal gününün kapanışında, çıkış iz süren stop veya 60 gün. %0.2 komisyon dahil.
Rapor, eski sabit hedefli sonucu da karşılaştırma için gösterir.

## Tarama evreni

BIST listesi `scanner.py` başındaki `BIST_UNIVERSE`'te (istediğin hisseyi ekle/çıkar).
Kripto tarafı her taramada Binance'te son 24 saatin en hacimli 40 USDT paritesidir
(stablecoin'ler hariç). Takip listen (`/takip`) her zaman taramaya dahildir.

Otomatik tarama için öneri: BIST kapanışından (18:00) ve 15 dk gecikmeden sonra **18:30**.
Kripto günlük mumu Türkiye saatiyle **03:00**'te kapanır.

## Bilmen gerekenler
- Bot **sadece bilgisayar açıkken** çalışır. Windows'un uyku moduna girmesini
  engelle: Ayarlar → Sistem → Güç → "Uyku" = Hiçbir zaman (prize takılıyken).
- Veriler `fiyatbot.db` dosyasında saklanır; botu kapatıp açınca alarmlar kaybolmaz.
- Testler: `.venv\Scripts\python -m pytest`

## Dosyalar
- `bot.py` — Telegram bağlantısı ve zamanlanmış işler
- `commands.py` — komutların mantığı
- `engine.py` — alarm değerlendirme
- `indicators.py` — RSI, MA/EMA, MACD, Bollinger, Stochastic, ADX, hacim
- `analysis.py` — `/check` raporu, grafik, `/kosul` koşulları
- `strategy.py` — destek/direnç ve `/alim` kuralları
- `backtest.py` — geçmiş veride test
- `positions.py` — pozisyon takibi, iz süren stop
- `data.py` — Binance / Yahoo veri kaynakları
- `storage.py` — SQLite
