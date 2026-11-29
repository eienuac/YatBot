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
- `data.py` — Binance / Yahoo veri kaynakları
- `storage.py` — SQLite
