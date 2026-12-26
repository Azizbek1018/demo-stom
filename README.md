# Dentix — stomatologiya klinikalari uchun demo Telegram bot

**Dentix** — stomatologiya markazlari rahbarlariga mahsulotni namoyish qilish uchun mo'ljallangan yengil demo bot. Python va **aiogram 3.x** asosida yozilgan. Ma'lumotlar bazasi, SMS API yoki AI qo'ng'iroq API'lari ishlatilmaydi: barcha ma'lumotlar xotirada, har bir foydalanuvchi (`user_id`) uchun alohida saqlanadi.

Bot tokeni faqat muhit o'zgaruvchisidan o'qiladi:

```python
BOT_TOKEN = os.getenv("BOT_TOKEN")
```

Lokal ishga tushirishda tokenni vaqtincha muhit o'zgaruvchisi sifatida berasiz, Render'da esa **Environment Variables** bo'limiga kiritasiz.

## Imkoniyatlar

- **🧑 Bemor bo'limi** — QR check-in (navbatga yozilish), oldinda nechta bemor qolgani, taxminiy kutish vaqti (1 bemor = 15 daqiqa) va 3 bosqichli ogohlantirish zanjiri (SMS → AI qo'ng'iroq → zal ekrani).
- **👨‍⚕️ Shifokor paneli** — bitta katta «➡️ KEYINGI (Next)» tugmasi. Joriy bemor bo'yicha qaror: ertaga, ertadan keyin, muolaja tugadi yoki boshqa sana. Keyingi bemor avtomatik chaqiriladi va demo-log chiqadi.
- **📊 Rahbar paneli** — bugun kelganlar, shifokor qabul qilganlar, muolajasi tugaganlar, qayta yozilganlar va o'rtacha kutish vaqti (12 daqiqa).
- **🔄 Demo'ni qayta boshlash** — faqat shu foydalanuvchining holatini boshlang'ich 3 bemorga qaytaradi.
- **📞 Klinikam uchun buyurtma berish** — Telegram havolasi orqali bog'lanish.

## Loyiha tuzilishi

```text
.
├── bot.py             # Butun bot mantig'i (aiogram 3.x)
├── requirements.txt   # faqat aiogram>=3.13.0
├── .gitignore         # __pycache__/, *.pyc
└── README.md
```

## Talablar

- Python 3.10 yoki yuqori versiya
- Telegram bot tokeni ([@BotFather](https://t.me/BotFather))

## 1. Bot tokenini olish

1. Telegramda `@BotFather` botiga o'ting.
2. `/newbot` buyrug'ini yuboring.
3. Bot nomini (masalan, `Dentix Demo`) va username'ini kiriting.
4. BotFather bergan tokenni nusxalab oling.

## 2. Lokal ishga tushirish

**Windows (PowerShell):**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:BOT_TOKEN = "123456789:AA...sizning_tokeningiz"
python bot.py
```

**macOS / Linux:**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export BOT_TOKEN="123456789:AA...sizning_tokeningiz"
python bot.py
```

So'ng Telegramda botingizga `/start` yuboring. Terminalda `Dentix demo bot ishga tushdi.` yozuvi chiqsa, bot ishlayapti.

> Agar PowerShell skriptlarni bloklasa: `.venv\Scripts\Activate.ps1` o'rniga `.venv\Scripts\python -m pip install -r requirements.txt` va `.venv\Scripts\python bot.py` buyruqlaridan foydalanishingiz mumkin.

## 3. Render'ga joylash

### 3.1. Kodni GitHub'ga yuklash

```bash
git init
git add .
git commit -m "Dentix demo bot"
git branch -M main
git remote add origin https://github.com/USERNAME/dentix-demo-bot.git
git push -u origin main
```

### Variant A — Background Worker (tavsiya etiladi)

Polling rejimida ishlaydigan bot uchun eng sodda variant: port ochish shart emas. Render'da Background Worker odatda pullik tariflarda mavjud (joriy tariflarni Render panelida tekshiring).

1. [Render Dashboard](https://dashboard.render.com/) → **New +** → **Background Worker**.
2. GitHub repozitoriyangizni ulang.
3. **Name:** `dentix-demo-bot`, **Region:** o'zingizga qulay hudud, **Branch:** `main`.
4. **Runtime:** Python 3.
5. **Build Command:** `pip install -r requirements.txt`
6. **Start Command:** `python bot.py`
7. **Environment Variables:** `BOT_TOKEN` = BotFather bergan token.
8. **Create Background Worker** tugmasini bosing.

Loglarda `Dentix demo bot ishga tushdi.` va `Run polling for bot @...` yozuvlari chiqishi kerak.

### Variant B — Web Service (bepul tarif bilan)

`bot.py` `PORT` muhit o'zgaruvchisi berilganda kichik HTTP health-check serverini ham ishga tushiradi. Render Web Service uchun `PORT`ni avtomatik beradi, shuning uchun qo'shimcha sozlash shart emas.

1. [Render Dashboard](https://dashboard.render.com/) → **New +** → **Web Service**.
2. GitHub repozitoriyangizni ulang.
3. **Name:** `dentix-demo-bot`, **Branch:** `main`.
4. **Build Command:** `pip install -r requirements.txt`
5. **Start Command:** `python bot.py`
6. **Instance Type:** Free (yoki o'zingizga mos tarif).
7. **Environment Variables:** `BOT_TOKEN` = BotFather bergan token. `PORT`ni qo'lda kiritmang — Render o'zi beradi.
8. **Health Check Path:** `/`
9. **Create Web Service** tugmasini bosing.

Loglarda `Health-check server: http://0.0.0.0:...` va polling satrlari chiqadi.

**Muhim eslatmalar:**

- Render'ning bepul Web Service instansiyasi ~15 daqiqa tashqi HTTP so'rovsiz qolsa uxlab qoladi va bot pollingni to'xtatadi. Demo doim javob berishi uchun `https://<servis-nomingiz>.onrender.com/` manzilini muntazam so'rab turadigan tashqi pinger (masalan, cron-job.org) ishlating yoki doimiy ishlaydigan tarifdan foydalaning.
- Bir vaqtning o'zida bitta token bilan faqat bitta bot instansiyasi ishlashi kerak; aks holda Telegram `Conflict` xatosi beradi.
- Render tariflari va bepul limit shartlari vaqt o'tishi bilan o'zgarishi mumkin — joriy shartlarni Render panelida tekshiring.

## Bog'lanish manzilini o'zgartirish

«📞 Klinikam uchun buyurtma berish» tugmasi havolasini o'zgartirish uchun `bot.py` faylining boshidagi quyidagi qatorni tahrirlang:

```python
CONTACT_USERNAME = "dentix_admin"  # @ belgisiz yozing
```

Havola avtomatik `https://t.me/<username>` ko'rinishida yasaladi.

## Demo cheklovlari

- Barcha holat xotirada saqlanadi: bot qayta ishga tushsa yoki Render qayta deploy qilinsa, barcha demo ma'lumotlar tozalanadi.
- Har bir foydalanuvchi (`user_id`) o'z navbati va hisoblagichlariga ega; bir nechta klinika rahbari bir vaqtda bir-biriga xalaqit bermaydi.
- SMS, AI qo'ng'iroq va zal ekrani faqat simulyatsiya qilinadi — haqiqiy xabar yoki qo'ng'iroq yuborilmaydi.
- O'rtacha kutish vaqti rahbar panelida doimiy `12 daqiqa` sifatida ko'rsatiladi; bemor uchun taxminiy kutish esa `oldindagi bemorlar soni × 15 daqiqa` bilan hisoblanadi.
- `/start` mavjud demo holatini saqlab, asosiy menyuni ochadi. Holatni nolga qaytarish uchun «🔄 Demo'ni qayta boshlash» tugmasidan foydalaning.
