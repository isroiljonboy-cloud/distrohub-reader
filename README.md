# DistroHub Reader

Telegram'dagi uchta guruhdan e'lonlarni o'qib beradigan kichik servis:

- @diller_distribyutor_uz
- @dillerlar_uz
- @distribyutor_uzbekistan

Shuningdek, ish vakansiyalari manbalaridan `GET /job-ads` orqali
e'lonlar beriladi (standart ro'yxat kodda, `JOB_SOURCES` env var
bilan almashtiriladi): @BOR_ISH, @Andijon_Asaka_ish,
@ISH_BOR_KERAK_TOSHKENT_ISHCHI, @ishlar_kerak_bormi1,
@kunlik_ishlar_bormi, @andijonda_ish_bor_vodiy,
@andijonda_namanganda_fargonada, @ishlar_bormi_kerak,
@andijon_namangan_fargona_bor. Format `/ads` bilan bir xil.
`GET /dialogs` hisob dialoglari ro'yxatini (sarlavha, username, tur,
o'qilmaganlar soni) beradi — xabarlar mazmuni chiqarilmaydi.
Ikkala endpoint ham `ADS_TOKEN` bilan himoyalangan.

Ilova **faqat o'qiydi** — foydalanuvchi hisobidan hech qachon xabar
yubormaydi, guruhlarga yozmaydi. E'lonlar `GET /ads` orqali JSON
sifatida beriladi; Mosi ularni olib, qulay matn bilan qayta yozib
@distro_hub kanalga joylaydi. Rasmi bor e'lonlarning rasmi ham
yuklanib, `GET /media/<fayl>` orqali beriladi — Mosi uni yuklab olib,
postga `send-photo` bilan ilova qiladi.

## Rasmlar

- Rasmi bor xabar aniqlansa, rasmning **eng katta o'lchami** `media/`
  papkaga `<guruh>_<xabar_id>.jpg` nomi bilan yuklanadi (masalan,
  `dillerlar_uz_12345.jpg`). Video va hujjatlar yuklanmaydi.
- Matnsiz, faqat rasmlik e'lonlar ham saqlanadi — ularning `text`
  maydoni `null` bo'ladi, rasmi esa `photo_url` da beriladi.
- `media/` da ko'pi bilan **300 ta rasm** saqlanadi; oshib ketsa eng
  eski rasmlar avtomatik o'chiriladi.
- Har bir e'lonning `photo_url` maydoni bor: rasmi bo'lsa, to'liq URL
  (masalan `https://.../media/dillerlar_uz_12345.jpg?token=...`),
  bo'lmasa `null`. `/media` ham `/ads` kabi faqat `ADS_TOKEN` bilan
  ochiladi — tokensiz so'rov `403` qaytaradi.
- Mosi tarafdagi kundalik cron `/ads` dan e'lonni olib, `photo_url`
  bo'lsa rasmni yuklab oladi va @distro_hub postiga `send-photo`
  bilan ilova qiladi; rasmi bo'lmasa oddiy matnli post joylanadi.

> **Muhim:** bir guruhda "Copying and forwarding is not allowed"
> (nusxalash va forward qilish mumkin emas) degan cheklov bo'lishi
> mumkin. Shuning uchun qayta joylangan e'lon matnida **asl
> e'lonchining kontakti (telefon/raqam, username) doim saqlanishi**
> kerak — rasm yoki matn muallif nomisiz joylanmaydi. Agar biror
> guruh rasmlarining qayta ishlatilishiga e'tiroz bildirsa, uning
> username'ini `SKIP_PHOTO_GROUPS` env var ga qo'shing (masalan
> `SKIP_PHOTO_GROUPS=@dillerlar_uz`) — o'sha guruhning rasmlari
> yuklanmaydi, faqat matni olinadi.

## Nima uchun Render'da?

Mosi'ning kompyuteri Telegram serverlariga to'g'ridan-to'g'ri ulana
olmaydi (tarmoq cheklovi). Render'da bunday cheklov yo'q, shuning uchun
o'qish shu yerda ishlaydi.

## Deploy qilish (Render)

### 1-qadam. Kodni GitHub'ga yuklash

```bash
cd distrohub-reader
git init
git add app.py requirements.txt render.yaml .gitignore README.md
git commit -m "DistroHub Reader"
git remote add origin https://github.com/<sening-logining>/distrohub-reader.git
git push -u origin main
```

> `.gitignore` sessiya fayllarini git'ga tushishdan saqlaydi — ularni
> hech qachon repozitoriyga yuklamang.

### 2-qadam. Render'da Web Service yaratish

1. [dashboard.render.com](https://dashboard.render.com) → **New +** → **Web Service**
2. GitHub repozitoriy `distrohub-reader` ni tanlang
3. Render `render.yaml` ni o'zi topadi — sozlamalar tayyor bo'ladi:
   - **Plan:** Free
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `gunicorn app:app --bind 0.0.0.0:$PORT --timeout 120 --workers 1 --threads 4`
4. **Environment** bo'limida quyidagi o'zgaruvchilarni to'ldiring:

| O'zgaruvchi | Qiymat |
|---|---|
| `API_ID` | my.telegram.org dan olingan raqam |
| `API_HASH` | my.telegram.org dan olingan hash |
| `PHONE` | Ikkinchi Telegram hisobning raqami, masalan `+998706073320` |
| `ADS_TOKEN` | Render o'zi tasodifiy qiymat yaratadi (`generateValue`) — uni nusxalab oling, u `/ads` va `/media` kaliti bo'ladi |
| `TELETHON_SESSION` | Hozircha bo'sh qoldiring — 4-qadamdan keyin to'ldiriladi |
| `SKIP_PHOTO_GROUPS` | Ixtiyoriy. Rasmlari yuklanmaydigan guruhlar, vergul bilan, masalan `@dillerlar_uz,@x`. Bo'sh bo'lsa, hamma guruhning rasmlari yuklanadi |

5. **Create Web Service** ni bosing. Deploy tugashini kuting.

### 3-qadam. Brauzerda login qilish

Servis URL'ini oching (masalan `https://distrohub-reader.onrender.com`):

1. Bosh sahifada telefon raqam tekshiriladi — **"Kodni yuborish"** ni bosing.
2. Ikkinchi Telegram hisobga kelgan **kodni** ikkinchi formaga yozib, **"Tasdiqlash"** ni bosing.
3. Sahifada uzun **sessiya stringi** chiqadi — uni to'liq nusxalab oling.

> Free plan'da servis 15 daqiqa harakatsiz qolsa "uxlab" qoladi,
> disk ham vaqtincha. Shuning uchun sessiya stringini saqlab qo'yish shart.

### 4-qadam. Sessiyani doimiy qilish

1. Render Dashboard → servis → **Environment** → `TELETHON_SESSION` ga nusxalangan sessiya stringini qo'ying.
2. **Save Changes** — Render servisni avtomatik qayta deploy qiladi.

### 5-qadam. Tekshirish

```bash
curl "https://distrohub-reader.onrender.com/health"
curl "https://distrohub-reader.onrender.com/ads?token=<ADS_TOKEN>"
```

`/ads` quyidagi JSON ni qaytarishi kerak:

```json
{
  "ok": true,
  "count": 12,
  "ads": [
    {
      "group": "@dillerlar_uz",
      "message_id": 12345,
      "date": "2026-12-08T09:15:00+00:00",
      "text": "E'lon matni...",
      "sender": "Ism Familiya",
      "photo_file": "dillerlar_uz_12345.jpg",
      "photo_url": "https://distrohub-reader.onrender.com/media/dillerlar_uz_12345.jpg?token=<ADS_TOKEN>"
    }
  ]
}
```

Rasmni tekshirish:

```bash
curl "https://distrohub-reader.onrender.com/media/dillerlar_uz_12345.jpg?token=<ADS_TOKEN>" -o test.jpg
```

Tekshiruv muvaffaqiyatli bo'lsa, URL va `ADS_TOKEN` ni Mosi'ga bering —
u e'lonlarni olib, kunlik reposting'ni sozlaydi.

## Xavfsizlik

- `API_HASH` va sessiya stringi — maxfiy. Ularni hech kimga
  bermang, chatlarda yozmang, GitHub'ga yuklamang.
- Ilova faqat shu uchta guruhni o'qiydi, boshqa hech qanday chatni
  ochmaydi va hech narsa yubormaydi.
- Ulanishni istalgan payt uzish mumkin: Telegram →
  **Sozlamalar → Qurilmalar** → sessiyani tugatish.
- `/ads` faqat `ADS_TOKEN` bilan ochiladi; tokensiz so'rov `403` qaytaradi.
