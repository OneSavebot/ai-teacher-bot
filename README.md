# 📚 AI Teacher Reja Bot (Kredit tizimi)

Kattaqo‘rg‘on shahar 3-son texnikumi andozasida **"O‘quv mashg‘ulotining o‘qitish texnologiyasi"** (Texnologik model, Texnologik xarita va 1–5-ilovalar) ni **Gemini AI** yordamida tayyor **Word (`.docx`)** fayl qilib yaratuvchi Telegram bot.

## ✨ Kredit tizimi va narxlar
- **🎁 Yangi foydalanuvchi bonusi:** `444 kredit` (bepul)
- **Xizmat narxlari:**
  - `⚡ Qisqa (Texnologik model va xarita)` — **50 kredit**
  - `📚 Standart (~5 list, 1–5-ilovalar + rasmlar)` — **100 kredit**
  - `💎 PRO (10 listlik + 10 test + chek-list + glossariy)` — **150 kredit**
  - `📚 Mening darslarim` dan qayta yuklash — **0 kredit (bepul)**
- **💳 Kredit paketlari (sotib olish):**
  - `500 kredit` — **10 000 so‘m**
  - `1 200 kredit` — **20 000 so‘m**
  - `3 000 kredit` — **40 000 so‘m**
- **🎁 Qo‘shimcha bepul kreditlar:**
  - **Kunlik bonus:** har 24 soatda **+25 kredit**
  - **Referal tizimi:** har bir taklif qilingan hamkasb uchun **+150 kredit**
  - **Promokodlar:** `/promo KOD` orqali bonus kredit olish
- **🔒 O‘zgarmas shablon:** Tepada `Kattaqo‘rg‘on shahar 3-son texnikumi O‘IBDO‘ ____________ A.Sadullayev`, pastda foydalanuvchi kiritgan `Fan o‘qituvchisi: <Ism-Familiya>`.

## 🛠 Admin buyruqlari
- `/admin` — statistika va tushum
- `/addcredit USER_ID MIQDOR` — kredit qo‘shish
- `/setcredit USER_ID MIQDOR` — balansni belgilash
- `/newpromo KOD KREDIT LIMIT` — promokod yaratish

## 🚀 Render.com Environment Variables
- `BOT_TOKEN` — Telegram bot tokeni
- `GEMINI_API_KEY` — Gemini API kaliti
- `DATABASE_URL` — Neon.tech / Supabase PostgreSQL manzili
- `PAYMENT_PROVIDER_TOKEN` — Payme / Click tokeni (avtomatik to‘lov uchun)
- `CARD_NUMBER` / `CARD_OWNER` — Karta cheki orqali to‘lov uchun *(ixtiyoriy)*
- `ADMIN_IDS` — Admin Telegram ID raqamlari (default: `8317713153`)
- `SERVICE_URL` — Render sayt manzili
