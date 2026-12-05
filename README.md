# 📚 AI Teacher Reja Bot

Kattaqo‘rg‘on shahar 3-son texnikumi andozasida **"O‘quv mashg‘ulotining o‘qitish texnologiyasi"** (Texnologik model, Texnologik xarita va 1–5-ilovalar) ni **Gemini AI** yordamida tayyor **Word (`.docx`)** fayl qilib yaratuvchi Telegram bot.

## ✨ Imkoniyatlari
- Yuqoridagi tasdiqlash qismi (`Kattaqo‘rg‘on shahar 3-son texnikumi O‘IBDO‘ ____________ A.Sadullayev`) **o‘zgarmas** saqlanadi.
- Pastdagi `Fan o‘qituvchisi:` qatoriga foydalanuvchining o‘z **Ism-Familiyasi** avtomatik yoziladi.
- Kiritilgan mavzu asosida Gemini AI reja, maqsad, pedagogik vazifalar, natijalar, texnologik xarita va 1–5-ilovalarni tuzadi.
- Wikimedia Commons API orqali mavzuga mos rasmlar avtomatik topilib 1-ilovaga joylanadi.
- **To‘liq** (1–5-ilovalar bilan) va **Qisqa** (faqat xarita) rejimlari mavjud.

## 🚀 Render.com (Bepul) da ishga tushirish
1. Yangi **public/private** GitHub repo ochib, ushbu fayllarni yuklang.
2. [render.com](https://render.com) → **New +** → **Web Service** → GitHub reponi ulang.
3. Sozlamalar:
   - **Runtime:** `Python 3`
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `python main.py`
   - **Instance Type:** `Free`
4. **Environment Variables:**
   - `BOT_TOKEN` — `@BotFather` dan olingan Telegram bot tokeni
   - `GEMINI_API_KEY` — Google AI Studio'dan olingan Gemini API kaliti
   - `GEMINI_MODEL` — `gemini-3.5-flash-lite` *(ixtiyoriy, default shu)*
   - `SERVICE_URL` — Render sayt manzilingiz *(masalan `https://ai-teacher-bot.onrender.com`)*
5. 24/7 uxlamasligi uchun [UptimeRobot](https://uptimerobot.com) da `https://<sizning-servis>.onrender.com/health` manzilini har 5 daqiqada ping qilib qo'ying.
