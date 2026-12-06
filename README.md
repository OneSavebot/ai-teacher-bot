# 📚 AI Teacher Reja Bot (PRO Edition)

Kattaqo‘rg‘on shahar 3-son texnikumi andozasida **"O‘quv mashg‘ulotining o‘qitish texnologiyasi"** (Texnologik model, Texnologik xarita va 1–5-ilovalar) ni **Gemini AI** yordamida tayyor **Word (`.docx`)** fayl qilib yaratuvchi Telegram bot.

## ✨ Tariflar va imkoniyatlar
- **🎁 Bepul rejim (`2 ta` limit):** Standart (~5 list) yoki Qisqa ishlanma yaratish.
- **💎 PRO obuna (`45 000 so‘m / 30 kun`):** Cheksiz generatsiya va **10 listlik (10+ betlik)** kengaytirilgan Word hujjat (6 ta bo‘lim, 3 ta jadval, 4 ta rasm, 15 ta savol-javob, 10 ta test, chek-list va glossariy).
- **💳 To‘lovlar:** Telegram orqali avtomatik **Payme / Click** (`PAYMENT_PROVIDER_TOKEN`) hamda zaxira **Karta orqali chek** (`CARD_NUMBER` + Admin tasdiqlashi).
- **🔒 O‘zgarmas shablon:** Tepada `Kattaqo‘rg‘on shahar 3-son texnikumi O‘IBDO‘ ____________ A.Sadullayev`, pastda esa foydalanuvchi kiritgan `Fan o‘qituvchisi: <Ism-Familiya>`.

## 🚀 Render.com da sozlash
1. **Build Command:** `pip install -r requirements.txt`
2. **Start Command:** `python main.py`
3. **Majburiy Environment Variables:**
   - `BOT_TOKEN` — `@BotFather` tokeni
   - `GEMINI_API_KEY` — Gemini API kaliti
4. **To‘lovlar va doimiy baza uchun Environment Variables:**
   - `PAYMENT_PROVIDER_TOKEN` — `@BotFather` → Payments → **Payme** yoki **Click** dan olingan token (100% avtomatik to‘lov uchun)
   - `CARD_NUMBER` / `CARD_OWNER` — Karta orqali chek qabul qilish uchun *(ixtiyoriy)*
   - `ADMIN_IDS` — Sizning Telegram ID raqamingiz (`/myid` buyrug‘i orqali oling)
   - `DATABASE_URL` — Bepul PostgreSQL manzili (masalan Neon.tech / Supabase — Render qayta yonganda obunalar o‘chmasligi uchun tavsiya etiladi)
   - `PRO_PRICE_UZS` — `45000` *(default)*
   - `FREE_LIMIT` — `2` *(default)*
   - `SERVICE_URL` — Render sayt manzilingiz
