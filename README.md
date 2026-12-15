# 📚 AI Teacher Reja Bot (Kredit tizimi)

Kattaqo‘rg‘on shahar 3-son texnikumi andozasida **"O‘quv mashg‘ulotining o‘qitish texnologiyasi"** (Texnologik model, Texnologik xarita va 1–5-ilovalar) ni **Gemini AI** yordamida tayyor **Word (`.docx`)** fayl qilib yaratuvchi Telegram bot.

## ✨ Kredit tizimi va imkoniyatlar
- **🎁 Yangi foydalanuvchi bonusi:** `444 kredit` (bepul)
- **Xizmat narxlari:**
  - `⚡ Qisqa (Texnologik model va xarita)` — **50 kredit**
  - `📚 Standart (~5 list, 1–5-ilovalar)` — **100 kredit**
  - `💎 PRO (10 listlik + 10 test + chek-list + glossariy)` — **150 kredit**
  - `📚 Mening darslarim` dan qayta yuklash / guruh-sanasini o‘zgartirib yuklash — **0 kredit (bepul)**
- **⚙️ Moslashuvchan tanlovlar:** Har darsda talabalar sonini tanlash, **rasmli / rasmsiz** rejimni yoqish-o‘chirish, arxivda sahifalash (`6` tadan).
- **💳 Kredit paketlari (sotib olish):** `500` (`10 000 so‘m`), `1 200` (`20 000 so‘m`), `3 000` (`40 000 so‘m`).
- **🎁 Qo‘shimcha bepul kreditlar:** Kunlik bonus (`+25`), Referal (`+150`), Promokodlar (`/promo KOD`).
- **🔒 O‘zgarmas shablon:** Tepada `Kattaqo‘rg‘on shahar 3-son texnikumi O‘IBDO‘ ____________ A.Sadullayev`, pastda foydalanuvchi kiritgan `Fan o‘qituvchisi: <Ism-Familiya>`.

## 🛠 Admin paneli (`/admin`)
- Statistika, **📢 Hammaga xabar (Broadcast)**, **💳 Oxirgi to‘lovlar**, **🎟 Promokod yaratish** tugmalari
- `/addcredit USER_ID MIQDOR`, `/setcredit USER_ID MIQDOR`, `/newpromo KOD KREDIT LIMIT`

## 🚀 Render.com Environment Variables
- `BOT_TOKEN` — Telegram bot tokeni
- `GEMINI_API_KEY` — Gemini API kaliti
- `DATABASE_URL` — Neon.tech / Supabase PostgreSQL manzili
- `PAYMENT_PROVIDER_TOKEN` — Payme / Click tokeni
- `CARD_NUMBER` / `CARD_OWNER` — Karta cheki orqali to‘lov uchun
- `ADMIN_IDS` — Admin Telegram ID raqamlari (default: `8317713153`)
- `SERVICE_URL` — Render sayt manzili (avtomatik Webhook uchun)
