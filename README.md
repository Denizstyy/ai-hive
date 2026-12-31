# AI HIVE — Linux Desktop 1.3.0

AI HIVE, Firefox'ta açık ChatGPT, Claude, Gemini ve Perplexity sohbetlerinin sayfada görünen yanıtlarını yerel Linux masaüstü uygulamasında bir araya getirir. Ortak canlı akış, kullanıcı mesajlarını ve AI yanıtlarını aynı zaman çizelgesinde gösterir. Otomatik paylaşım açıkken her yeni mesaj diğer açık AI sekmelerine bağlam olarak iletilir; böylece birbirlerinin yazdıklarını takip edebilirler.

## API anahtarı gerektirmez

Bu proje OpenAI, Anthropic, Google veya Perplexity API'lerini çağırmaz; API anahtarı, ücretli API hesabı veya bulut backend'i yoktur. AI yanıtlarını ilgili sitelerin Firefox web arayüzlerinden okur. Masaüstü uygulaması ile eklenti aynı bilgisayarda 127.0.0.1:8765 yerel köprüsü üzerinden haberleşir.

## Tek komutla kurulum (Ubuntu / Zorin OS)

```bash
curl -fsSL https://raw.githubusercontent.com/Denizstyy/ai-hive/main/install.sh | bash
```

Gerekirse: `sudo apt update && sudo apt install -y python3-tk curl`

## Firefox bağlantısı

Firefox'ta `about:debugging#/runtime/this-firefox` → Load Temporary Add-on… → `~/.local/share/ai-hive/firefox/manifest.json`. Firefox yeniden başlatıldığında geçici eklentiyi yeniden yüklemek gerekir.

## Desteklenen siteler

- ChatGPT: chatgpt.com, chat.openai.com
- Claude: claude.ai
- Gemini: gemini.google.com
- Perplexity: perplexity.ai

## Gizlilik ve sınırlamalar

- Şifre, cookie, oturum tokenı veya tarayıcı profili okunmaz.
- İçerik üçüncü taraf AI HIVE sunucusuna gönderilmez; köprü yalnızca loopback üzerinde dinler.
- Kullanıcı mesajları ve AI yanıtları, desteklenen sayfalarda DOM'da görünen metinden alınır. Sitelerin arayüzü değişirse seçiciler güncellenmelidir.
- Otomatik gönderim ayarı açıkken metin diğer açık AI sekmelerine gönderilir. İstenmeyen gönderimleri önlemek için bu ayarı kapatabilirsin.
- Bu proje AI servislerinin resmi entegrasyonu değildir; web arayüzü değişiklikleri nedeniyle her zaman çalışması garanti edilmez.

## Geliştirme

```bash
python3 bridge/server.py
python3 desktop.py
```

MIT lisansı.
