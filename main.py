import asyncio
import html
import logging
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone

import aiohttp
from aiohttp import web
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
    ReplyKeyboardMarkup,
)

import db
from ai_service import generate_lesson_plan
from docx_builder import build_lesson_docx
from media_service import fetch_wikimedia_images

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
SERVICE_URL = os.environ.get("SERVICE_URL", "").strip().rstrip("/")
PORT = int(os.environ.get("PORT", "10000"))

PRO_PRICE_UZS = int(os.environ.get("PRO_PRICE_UZS", "45000"))
PRO_DAYS = int(os.environ.get("PRO_DAYS", "30"))
PAYMENT_PROVIDER_TOKEN = os.environ.get("PAYMENT_PROVIDER_TOKEN", "").strip()
CARD_NUMBER = os.environ.get("CARD_NUMBER", "").strip()
CARD_OWNER = os.environ.get("CARD_OWNER", "").strip()
ADMIN_IDS = {
    int(x.strip())
    for x in os.environ.get("ADMIN_IDS", "8317713153").split(",")
    if x.strip().isdigit()
}

TASHKENT_TZ = timezone(timedelta(hours=5))
router = Router()


class ProfileForm(StatesGroup):
    waiting_name = State()
    waiting_subject = State()
    waiting_students = State()


class LessonForm(StatesGroup):
    subject = State()
    group_name = State()
    lesson_date = State()
    topic = State()
    lesson_type = State()
    mode = State()


class PaymentForm(StatesGroup):
    waiting_receipt = State()


def main_menu_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📝 Yangi dars ishlanmasi")],
            [KeyboardButton(text="💎 PRO obuna (45 000 so‘m)")],
            [KeyboardButton(text="📚 Mening darslarim"), KeyboardButton(text="👤 Profilim")],
            [KeyboardButton(text="ℹ️ Yordam")],
        ],
        resize_keyboard=True,
    )


def cancel_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="❌ Bekor qilish")]],
        resize_keyboard=True,
    )


def _parse_topic(raw: str) -> tuple[str, str]:
    text = raw.strip()
    m = re.match(r"^(\d+)\s*(?:-?\s*mavzu)?[.:)\-\s]+(.+)$", text, flags=re.IGNORECASE)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return "", text


def _safe_filename(text: str) -> str:
    clean = re.sub(r"[^\w\s-]", "", text, flags=re.UNICODE).strip()
    clean = re.sub(r"\s+", "_", clean)
    return (clean or "dars_ishlanmasi")[:45]


def _fmt_pro_status(user: dict) -> str:
    if db.is_pro_active(user):
        dt = db.parse_pro_until(user).astimezone(TASHKENT_TZ)
        return f"💎 <b>PRO</b> (faol: {dt.strftime('%d.%m.%Y %H:%M')} gacha)"
    rem = db.remaining_free_credits(user)
    return f"🆓 <b>Bepul</b> (qolgan limit: {rem}/{db.FREE_LIMIT} ta)"


def _pro_offer_kb() -> InlineKeyboardMarkup:
    rows = []
    if PAYMENT_PROVIDER_TOKEN:
        rows.append([
            InlineKeyboardButton(
                text=f"💳 Payme / Click (Avtomatik — {PRO_PRICE_UZS:,} so‘m)".replace(",", " "),
                callback_data="buy_pro:invoice",
            )
        ])
    if CARD_NUMBER:
        rows.append([
            InlineKeyboardButton(
                text=f"💳 Karta orqali to‘lash ({PRO_PRICE_UZS:,} so‘m)".replace(",", " "),
                callback_data="buy_pro:card",
            )
        ])
    if not rows:
        rows.append([
            InlineKeyboardButton(
                text="📩 Admin bilan bog‘lanish / To‘lov ma’lumoti",
                callback_data="buy_pro:no_gateway",
            )
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _send_pro_offer(target_msg: Message, user: dict, prefix: str = "") -> None:
    price_str = f"{PRO_PRICE_UZS:,}".replace(",", " ")
    text = (
        f"{prefix}"
        f"💎 <b>PRO OBUNA — {price_str} so‘m / {PRO_DAYS} kun</b>\n\n"
        f"• <b>10 list (10+ betlik)</b> mukammal Word (.docx) dars ishlanmalari\n"
        f"• 6 ta chuqur bo‘lim, 3 ta jadval, 4 ta rasm (1-ilova)\n"
        f"• 15 ta savol-javob + <b>10 ta test savoli</b> (2-ilova)\n"
        f"• 5 ta guruh topshirig‘i, kuzatuv chek-listi va glossariy (3–5-ilovalar)\n"
        f"• <b>Cheksiz</b> generatsiya va qayta yuklash\n\n"
        f"📌 Hozirgi holatingiz: {_fmt_pro_status(user)}"
    )
    await target_msg.answer(text, reply_markup=_pro_offer_kb())


# ──────────────────────────────────────────
#  START, MYID VA PROFIL
# ──────────────────────────────────────────
@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = db.get_user(message.from_user.id)
    if not user or not user.get("full_name"):
        db.upsert_user(message.from_user.id)
        await state.set_state(ProfileForm.waiting_name)
        await message.answer(
            "👋 <b>Assalomu alaykum!</b>\n\n"
            "Men texnikum andozasida <b>“O‘quv mashg‘ulotining o‘qitish texnologiyasi”</b> "
            "(Texnologik model, xarita va 1–5-ilovalar) ni tayyor <b>Word (.docx)</b> fayl qilib beraman.\n\n"
            "🎁 Sizda <b>2 ta bepul</b> dars ishlanmasi yaratish imkoniyati bor.\n"
            "💎 <b>PRO obuna (45 000 so‘m/oy):</b> cheksiz va to‘liq <b>10 listlik</b> ishlanmalar!\n\n"
            "✍️ Boshlash uchun hujjat oxiriga qo‘yiladigan <b>Ism-Familiyangizni</b> kiriting\n"
            "<i>(Masalan: Shavkatov Y.Sh)</i>:",
            reply_markup=cancel_kb(),
        )
        return

    await message.answer(
        f"👋 Xush kelibsiz, <b>{html.escape(user['full_name'])}</b>!\n"
        f"Tarif: {_fmt_pro_status(user)}\n\n"
        "Kerakli bo‘limni tanlang:",
        reply_markup=main_menu_kb(),
    )


@router.message(Command("myid"))
async def cmd_myid(message: Message) -> None:
    await message.answer(f"🆔 Sizning Telegram ID raqamingiz: <code>{message.from_user.id}</code>")


@router.message(Command("cancel"))
@router.message(F.text == "❌ Bekor qilish")
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Amal bekor qilindi.", reply_markup=main_menu_kb())


@router.message(ProfileForm.waiting_name)
async def save_profile_name(message: Message, state: FSMContext) -> None:
    name = (message.text or "").strip()
    if len(name) < 3:
        await message.answer("Iltimos, to‘g‘ri ism-familiya kiriting (masalan: <code>Shavkatov Y.Sh</code>):")
        return
    db.upsert_user(message.from_user.id, full_name=name)
    await state.clear()
    await message.answer(
        f"✅ Saqlandi! Endi barcha hujjatlarda <b>Fan o‘qituvchisi: {html.escape(name)}</b> ko‘rinadi.\n\n"
        "Yangi dars ishlanmasi yaratish uchun <b>📝 Yangi dars ishlanmasi</b> tugmasini bosing.",
        reply_markup=main_menu_kb(),
    )


@router.message(ProfileForm.waiting_subject)
async def save_profile_subject(message: Message, state: FSMContext) -> None:
    subj = (message.text or "").strip()
    if len(subj) < 2:
        await message.answer("Fan nomini kiriting:")
        return
    db.upsert_user(message.from_user.id, default_subject=subj)
    await state.clear()
    await message.answer(f"✅ Odatiy fan saqlandi: <b>{html.escape(subj)}</b>", reply_markup=main_menu_kb())


@router.message(ProfileForm.waiting_students)
async def save_profile_students(message: Message, state: FSMContext) -> None:
    try:
        cnt = int((message.text or "").strip())
        if not 1 <= cnt <= 200:
            raise ValueError
    except ValueError:
        await message.answer("1 dan 200 gacha butun son kiriting (masalan: <code>16</code>):")
        return
    db.upsert_user(message.from_user.id, default_students=cnt)
    await state.clear()
    await message.answer(f"✅ Odatiy talabalar soni saqlandi: <b>{cnt}</b>", reply_markup=main_menu_kb())


@router.message(F.text == "👤 Profilim")
async def show_profile(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = db.get_user(message.from_user.id) or db.upsert_user(message.from_user.id)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✏️ Ism-familiyani o‘zgartirish", callback_data="prof:name")],
            [InlineKeyboardButton(text="📘 Odatiy fanni o‘zgartirish", callback_data="prof:subj")],
            [InlineKeyboardButton(text="👥 Talabalar sonini o‘zgartirish", callback_data="prof:stud")],
        ]
    )
    await message.answer(
        "👤 <b>O‘qituvchi profili</b>\n\n"
        f"• <b>Ism-familiya:</b> {html.escape(user.get('full_name') or 'kiritilmagan')}\n"
        f"• <b>Odatiy fan:</b> {html.escape(user.get('default_subject') or 'kiritilmagan')}\n"
        f"• <b>Talabalar soni:</b> {user.get('default_students', 16)}\n"
        f"• <b>Tarif:</b> {_fmt_pro_status(user)}\n"
        "• <b>Tasdiqlovchi:</b> A.Sadullayev <i>(o‘zgarmas)</i>",
        reply_markup=kb,
    )


@router.callback_query(F.data.startswith("prof:"))
async def profile_edit_cb(call: CallbackQuery, state: FSMContext) -> None:
    action = call.data.split(":", 1)[1]
    await call.answer()
    if action == "name":
        await state.set_state(ProfileForm.waiting_name)
        await call.message.answer("✍️ Yangi ism-familiyangizni kiriting:", reply_markup=cancel_kb())
    elif action == "subj":
        await state.set_state(ProfileForm.waiting_subject)
        await call.message.answer("📘 Odatiy fan nomini kiriting:", reply_markup=cancel_kb())
    elif action == "stud":
        await state.set_state(ProfileForm.waiting_students)
        await call.message.answer("👥 Talabalar sonini kiriting (masalan: 16):", reply_markup=cancel_kb())


@router.message(F.text == "ℹ️ Yordam")
async def show_help(message: Message) -> None:
    await message.answer(
        "ℹ️ <b>Botdan foydalanish qo‘llanmasi</b>\n\n"
        f"1. Yangi foydalanuvchilar <b>{db.FREE_LIMIT} ta bepul</b> dars ishlanmasini (~5 list) yarata oladi.\n"
        f"2. <b>💎 PRO obuna</b> ({PRO_PRICE_UZS:,} so‘m/oy) — cheksiz va <b>10 listlik</b> to‘liq ishlanmalar (10 ta test, chek-list, glossariy va 4 ta rasm bilan).\n"
        "3. <b>👤 Profilim</b> bo‘limida ism-familiyangizni saqlang — u hujjat oxiriga avtomatik yoziladi.\n"
        "4. <b>📚 Mening darslarim</b> orqali oldingi darslarni istalgan payt qayta yuklab olishingiz mumkin.".replace(",", " "),
        reply_markup=main_menu_kb(),
    )


# ──────────────────────────────────────────
#  PRO OBUNA VA AVTOMATIK TO'LOVLAR
# ──────────────────────────────────────────
@router.message(F.text.startswith("💎 PRO obuna"))
async def show_pro_menu(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = db.get_user(message.from_user.id) or db.upsert_user(message.from_user.id)
    await _send_pro_offer(message, user)


@router.callback_query(F.data == "buy_pro:invoice")
async def buy_pro_invoice(call: CallbackQuery) -> None:
    await call.answer()
    if not PAYMENT_PROVIDER_TOKEN:
        await call.message.answer("❌ Payme/Click tokeni hozircha sozlanmagan.")
        return
    await call.bot.send_invoice(
        chat_id=call.from_user.id,
        title=f"AI Teacher Bot — PRO ({PRO_DAYS} kun)",
        description=(
            f"Cheksiz 10 listlik Word (.docx) dars ishlanmalari, "
            f"10 ta test savoli, chek-list va glossariy ({PRO_DAYS} kunlik obuna)."
        ),
        payload=f"pro:{call.from_user.id}:{PRO_DAYS}",
        provider_token=PAYMENT_PROVIDER_TOKEN,
        currency="UZS",
        prices=[LabeledPrice(label=f"PRO obuna ({PRO_DAYS} kun)", amount=PRO_PRICE_UZS * 100)],
        start_parameter="pro_sub",
    )


@router.pre_checkout_query()
async def process_pre_checkout(pre_checkout_q: PreCheckoutQuery) -> None:
    await pre_checkout_q.answer(ok=True)


@router.message(F.successful_payment)
async def process_successful_payment(message: Message) -> None:
    sp = message.successful_payment
    charge_id = sp.telegram_payment_charge_id or ""
    db.create_payment(
        user_id=message.from_user.id,
        amount_uzs=sp.total_amount // 100,
        provider="telegram_pay",
        status="paid",
        external_id=charge_id,
    )
    new_end = db.grant_pro(message.from_user.id, days=PRO_DAYS)
    end_str = new_end.astimezone(TASHKENT_TZ).strftime("%d.%m.%Y %H:%M")

    await message.answer(
        f"🎉 <b>To‘lov muvaffaqiyatli qabul qilindi!</b>\n\n"
        f"💎 <b>PRO obunangiz</b> <b>{end_str}</b> gacha avtomatik faollashtirildi.\n"
        f"Endi cheksiz <b>10 listlik</b> dars ishlanmalarini yaratishingiz mumkin!",
        reply_markup=main_menu_kb(),
    )
    for admin_id in ADMIN_IDS:
        try:
            await message.bot.send_message(
                admin_id,
                f"💰 <b>Yangi avtomatik to‘lov!</b>\n"
                f"User: <code>{message.from_user.id}</code>\n"
                f"Summa: {sp.total_amount // 100:,} {sp.currency}".replace(",", " "),
            )
        except Exception:
            pass


@router.callback_query(F.data == "buy_pro:card")
async def buy_pro_card(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    if not CARD_NUMBER:
        await call.message.answer("❌ Karta ma’lumotlari kiritilmagan.")
        return
    await state.set_state(PaymentForm.waiting_receipt)
    price_str = f"{PRO_PRICE_UZS:,}".replace(",", " ")
    owner_line = f"\n👤 Egasi: <b>{html.escape(CARD_OWNER)}</b>" if CARD_OWNER else ""
    await call.message.answer(
        f"💳 <b>Karta orqali to‘lov</b>\n\n"
        f"Summa: <b>{price_str} so‘m</b>\n"
        f"Karta raqami: <code>{html.escape(CARD_NUMBER)}</code>"
        f"{owner_line}\n\n"
        "📸 To‘lovni amalga oshirib, <b>chek rasmini (skrinshotini)</b> shu yerga yuboring:",
        reply_markup=cancel_kb(),
    )


@router.callback_query(F.data == "buy_pro:no_gateway")
async def buy_pro_no_gateway(call: CallbackQuery) -> None:
    await call.answer()
    await call.message.answer(
        "ℹ️ To‘lov tizimi (`PAYMENT_PROVIDER_TOKEN` yoki `CARD_NUMBER`) hozircha admin tomonidan ulanmoqda.\n"
        f"Sizning ID raqamingiz: <code>{call.from_user.id}</code>"
    )


@router.message(PaymentForm.waiting_receipt, F.photo | F.document)
async def handle_receipt_upload(message: Message, state: FSMContext) -> None:
    await state.clear()
    file_id = message.photo[-1].file_id if message.photo else message.document.file_id
    pay_id = db.create_payment(
        user_id=message.from_user.id,
        amount_uzs=PRO_PRICE_UZS,
        provider="card_receipt",
        status="pending",
        external_id=file_id,
    )

    if not ADMIN_IDS:
        await message.answer(
            "✅ Chekingiz saqlandi, lekin admin ID sozlanmagan. Admin bilan bog‘laning.",
            reply_markup=main_menu_kb(),
        )
        return

    user = db.get_user(message.from_user.id) or {}
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=f"✅ {PRO_DAYS} kun PRO berish", callback_data=f"adm_pay:ok:{pay_id}"),
                InlineKeyboardButton(text="❌ Rad etish", callback_data=f"adm_pay:no:{pay_id}"),
            ]
        ]
    )
    caption = (
        f"🧾 <b>Yangi to‘lov cheki (#{pay_id})</b>\n"
        f"👤 Foydalanuvchi: {html.escape(user.get('full_name') or message.from_user.full_name)}\n"
        f"🆔 ID: <code>{message.from_user.id}</code>\n"
        f"💰 Summa: {PRO_PRICE_UZS:,} so‘m".replace(",", " ")
    )
    for admin_id in ADMIN_IDS:
        try:
            if message.photo:
                await message.bot.send_photo(admin_id, photo=file_id, caption=caption, reply_markup=kb)
            else:
                await message.bot.send_document(admin_id, document=file_id, caption=caption, reply_markup=kb)
        except Exception as e:
            logger.warning(f"Admin {admin_id} ga chek yuborishda xato: {e}")

    await message.answer(
        "⏳ <b>Chekingiz adminga yuborildi!</b>\n"
        "Tasdiqlanishi bilan sizga xabar keladi va PRO obuna yoqiladi.",
        reply_markup=main_menu_kb(),
    )


@router.message(PaymentForm.waiting_receipt)
async def handle_receipt_invalid(message: Message) -> None:
    await message.answer("Iltimos, to‘lov chekining <b>rasmini</b> yoki <b>faylini</b> yuboring (yoki `❌ Bekor qilish`).")


# ──────────────────────────────────────────
#  ADMIN PANEL
# ──────────────────────────────────────────
@router.message(Command("admin"))
async def cmd_admin(message: Message) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    st = db.get_stats()
    rev = f"{st['total_revenue']:,}".replace(",", " ")
    await message.answer(
        "🛠 <b>Admin statistika</b>\n\n"
        f"• Jami foydalanuvchilar: <b>{st['total_users']}</b>\n"
        f"• Faol PRO obunachilar: <b>{st['active_pro']}</b>\n"
        f"• Yaratilgan darslar: <b>{st['total_lessons']}</b>\n"
        f"• Jami tushum: <b>{rev} so‘m</b>\n\n"
        "<b>Buyruqlar:</b>\n"
        "<code>/givepro USER_ID 30</code> — PRO berish\n"
        "<code>/takepro USER_ID</code> — PRO ni o‘chirish"
    )


@router.message(Command("givepro"))
async def cmd_givepro(message: Message) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    parts = (message.text or "").split()
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer("Format: <code>/givepro USER_ID [kun]</code>")
        return
    uid = int(parts[1])
    days = int(parts[2]) if len(parts) >= 3 and parts[2].isdigit() else PRO_DAYS
    new_end = db.grant_pro(uid, days=days)
    db.create_payment(uid, 0, "admin_grant", "paid", f"by:{message.from_user.id}")
    end_str = new_end.astimezone(TASHKENT_TZ).strftime("%d.%m.%Y %H:%M")
    await message.answer(f"✅ <code>{uid}</code> ga {days} kun PRO berildi ({end_str} gacha).")
    try:
        await message.bot.send_message(
            uid,
            f"🎉 Sizga admin tomonidan <b>{days} kunlik PRO obuna</b> faollashtirildi ({end_str} gacha)!",
        )
    except Exception:
        pass


@router.message(Command("takepro"))
async def cmd_takepro(message: Message) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    parts = (message.text or "").split()
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer("Format: <code>/takepro USER_ID</code>")
        return
    uid = int(parts[1])
    db.revoke_pro(uid)
    await message.answer(f"✅ <code>{uid}</code> ning PRO obunasi o‘chirildi.")


@router.callback_query(F.data.startswith("adm_pay:"))
async def admin_payment_decision(call: CallbackQuery) -> None:
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Ruxsat yo‘q.", show_alert=True)
        return
    _, decision, pay_id_str = call.data.split(":", 2)
    pay_id = int(pay_id_str)
    pay = db.get_payment(pay_id)
    if not pay:
        await call.answer("To‘lov topilmadi.", show_alert=True)
        return
    if pay["status"] != "pending":
        await call.answer(f"Allaqachon ko‘rib chiqilgan: {pay['status']}", show_alert=True)
        return

    uid = pay["user_id"]
    if decision == "ok":
        db.update_payment_status(pay_id, "paid")
        new_end = db.grant_pro(uid, days=PRO_DAYS)
        end_str = new_end.astimezone(TASHKENT_TZ).strftime("%d.%m.%Y %H:%M")
        await call.answer("PRO yoqildi!")
        await call.message.edit_caption(caption=(call.message.caption or "") + f"\n\n✅ <b>Tasdiqlandi ({end_str} gacha)</b>")
        try:
            await call.bot.send_message(
                uid,
                f"🎉 <b>To‘lovingiz tasdiqlandi!</b>\n"
                f"💎 PRO obunangiz <b>{end_str}</b> gacha faollashtirildi. Endi 10 listlik ishlanmalarni cheksiz yaratishingiz mumkin!",
            )
        except Exception:
            pass
    else:
        db.update_payment_status(pay_id, "rejected")
        await call.answer("Rad etildi.")
        await call.message.edit_caption(caption=(call.message.caption or "") + "\n\n❌ <b>Rad etildi</b>")
        try:
            await call.bot.send_message(
                uid,
                "❌ Yuborilgan to‘lov cheki tasdiqlanmadi. Iltimos, qayta tekshirib yuboring.",
            )
        except Exception:
            pass


# ──────────────────────────────────────────
#  YANGI DARS ISHLANMASI WIZARD
# ──────────────────────────────────────────
@router.message(F.text == "📝 Yangi dars ishlanmasi")
async def start_lesson_wizard(message: Message, state: FSMContext) -> None:
    user = db.get_user(message.from_user.id)
    if not user or not user.get("full_name"):
        db.upsert_user(message.from_user.id)
        await state.set_state(ProfileForm.waiting_name)
        await message.answer(
            "Avval hujjat oxirida ko‘rinadigan <b>Ism-Familiyangizni</b> kiriting (masalan: <code>Shavkatov Y.Sh</code>):",
            reply_markup=cancel_kb(),
        )
        return

    if not db.is_pro_active(user) and db.remaining_free_credits(user) <= 0:
        await state.clear()
        await _send_pro_offer(
            message,
            user,
            prefix=f"⚠️ Sizdagi <b>{db.FREE_LIMIT} ta bepul</b> dars ishlanmasi limiti tugadi.\n\n",
        )
        return

    await state.clear()
    await state.set_state(LessonForm.subject)

    def_subj = user.get("default_subject", "").strip()
    kb = (
        InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text=f"📌 {def_subj}", callback_data="wiz_subj:default")]]
        )
        if def_subj
        else None
    )
    await message.answer("1/5. 📘 <b>Fan nomini kiriting:</b>", reply_markup=cancel_kb())
    if kb:
        await message.answer("Yoki saqlangan fanni tanlang:", reply_markup=kb)


@router.callback_query(LessonForm.subject, F.data == "wiz_subj:default")
async def wiz_subject_default(call: CallbackQuery, state: FSMContext) -> None:
    user = db.get_user(call.from_user.id) or {}
    subj = user.get("default_subject", "")
    await call.answer()
    await state.update_data(subject=subj)
    await _ask_group(call.message, state)


@router.message(LessonForm.subject)
async def wiz_subject_text(message: Message, state: FSMContext) -> None:
    subj = (message.text or "").strip()
    if len(subj) < 2:
        await message.answer("Iltimos, fan nomini kiriting:")
        return
    user = db.get_user(message.from_user.id) or {}
    if not user.get("default_subject"):
        db.upsert_user(message.from_user.id, default_subject=subj)
    await state.update_data(subject=subj)
    await _ask_group(message, state)


async def _ask_group(msg: Message, state: FSMContext) -> None:
    await state.set_state(LessonForm.group_name)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="⏭ Bo‘sh qoldirish", callback_data="wiz_grp:skip")]]
    )
    await msg.answer("2/5. 👥 <b>Guruh nomini kiriting</b> (masalan: <code>21-24</code>):", reply_markup=kb)


@router.callback_query(LessonForm.group_name, F.data == "wiz_grp:skip")
async def wiz_group_skip(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.update_data(group_name="")
    await _ask_date(call.message, state)


@router.message(LessonForm.group_name)
async def wiz_group_text(message: Message, state: FSMContext) -> None:
    await state.update_data(group_name=(message.text or "").strip())
    await _ask_date(message, state)


async def _ask_date(msg: Message, state: FSMContext) -> None:
    await state.set_state(LessonForm.lesson_date)
    today_str = datetime.now(TASHKENT_TZ).strftime("%d.%m.%Y")
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"📅 Bugungi sana ({today_str})", callback_data=f"wiz_date:{today_str}")],
            [InlineKeyboardButton(text="⏭ Bo‘sh qoldirish", callback_data="wiz_date:skip")],
        ]
    )
    await msg.answer("3/5. 🗓 <b>Dars sanasini kiriting</b> (yoki tugmani tanlang):", reply_markup=kb)


@router.callback_query(LessonForm.lesson_date, F.data.startswith("wiz_date:"))
async def wiz_date_cb(call: CallbackQuery, state: FSMContext) -> None:
    val = call.data.split(":", 1)[1]
    await call.answer()
    await state.update_data(lesson_date="" if val == "skip" else val)
    await _ask_topic(call.message, state)


@router.message(LessonForm.lesson_date)
async def wiz_date_text(message: Message, state: FSMContext) -> None:
    await state.update_data(lesson_date=(message.text or "").strip())
    await _ask_topic(message, state)


async def _ask_topic(msg: Message, state: FSMContext) -> None:
    await state.set_state(LessonForm.topic)
    await msg.answer(
        "4/5. 🎯 <b>Mavzu raqami va nomini kiriting</b>\n"
        "<i>(Masalan: <code>5. Savdo do‘konlarida tovarni sotish</code>)</i>:",
        reply_markup=cancel_kb(),
    )


@router.message(LessonForm.topic)
async def wiz_topic_text(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    if len(raw) < 3:
        await message.answer("Mavzu nomini to‘liqroq kiriting:")
        return
    num, title = _parse_topic(raw)
    await state.update_data(topic_num=num, topic_title=title)
    await state.set_state(LessonForm.lesson_type)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📘 Nazariy-amaliy (2 soat / 80 min)", callback_data="wiz_type:Nazariy-amaliy mashg‘ulot|2 soat (80 min)")],
            [InlineKeyboardButton(text="📗 Amaliy mashg‘ulot (2 soat / 80 min)", callback_data="wiz_type:Amaliy mashg‘ulot|2 soat (80 min)")],
            [InlineKeyboardButton(text="📙 Nazariy mashg‘ulot (2 soat / 80 min)", callback_data="wiz_type:Nazariy mashg‘ulot|2 soat (80 min)")],
            [InlineKeyboardButton(text="⏱ 40 daqiqalik (1 soat / Nazariy-amaliy)", callback_data="wiz_type:Nazariy-amaliy mashg‘ulot|1 soat (40 min)")],
        ]
    )
    await message.answer("5/5. ⚙️ <b>Mashg‘ulot turi va vaqtini tanlang:</b>", reply_markup=kb)


@router.callback_query(LessonForm.lesson_type, F.data.startswith("wiz_type:"))
async def wiz_type_cb(call: CallbackQuery, state: FSMContext) -> None:
    payload = call.data.split(":", 1)[1]
    ltype, duration = payload.split("|", 1)
    await call.answer()
    await state.update_data(lesson_type=ltype, duration=duration)
    await state.set_state(LessonForm.mode)

    user = db.get_user(call.from_user.id) or {}
    pro_active = db.is_pro_active(user)
    pro_label = "💎 PRO To‘liq (10 listlik + test + chek-list)" if pro_active else "🔒 PRO 10 listlik (Obuna kerak)"

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=pro_label, callback_data="wiz_mode:pro")],
            [InlineKeyboardButton(text="📚 Standart (~5 list, 1–5-ilovalar)", callback_data="wiz_mode:full")],
            [InlineKeyboardButton(text="⚡ Qisqa (Faqat Texnologik model va xarita)", callback_data="wiz_mode:short")],
        ]
    )
    await call.message.answer("📄 <b>Hujjat hajmini tanlang:</b>", reply_markup=kb)


@router.callback_query(LessonForm.mode, F.data.startswith("wiz_mode:"))
async def wiz_mode_cb(call: CallbackQuery, state: FSMContext) -> None:
    mode = call.data.split(":", 1)[1]
    user = db.get_user(call.from_user.id) or {}
    pro_active = db.is_pro_active(user)

    if mode == "pro" and not pro_active:
        await call.answer("10 listlik hujjat faqat PRO obunada ochiladi!", show_alert=True)
        await _send_pro_offer(
            call.message,
            user,
            prefix="🔒 <b>10 listlik kengaytirilgan dars ishlanmasi</b> faqat PRO obunada ishlaydi.\n\n",
        )
        return

    if not pro_active and db.remaining_free_credits(user) <= 0:
        await call.answer("Bepul limit tugagan!", show_alert=True)
        await state.clear()
        await _send_pro_offer(
            call.message,
            user,
            prefix=f"⚠️ Sizdagi <b>{db.FREE_LIMIT} ta bepul</b> limit tugadi.\n\n",
        )
        return

    data = await state.get_data()
    await state.clear()
    await call.answer()

    teacher_name = user.get("full_name") or call.from_user.full_name or "O‘qituvchi"
    students_count = int(user.get("default_students") or 16)

    await _generate_and_send_docx(
        chat_msg=call.message,
        user_id=call.from_user.id,
        subject=data["subject"],
        group_name=data.get("group_name", ""),
        lesson_date=data.get("lesson_date", ""),
        topic_num=data.get("topic_num", ""),
        topic_title=data["topic_title"],
        lesson_type=data["lesson_type"],
        duration=data["duration"],
        students_count=students_count,
        teacher_name=teacher_name,
        mode=mode,
    )


async def _generate_and_send_docx(
    chat_msg: Message,
    user_id: int,
    subject: str,
    group_name: str,
    lesson_date: str,
    topic_num: str,
    topic_title: str,
    lesson_type: str,
    duration: str,
    students_count: int,
    teacher_name: str,
    mode: str,
) -> None:
    user = db.get_user(user_id) or {}
    pro_active = db.is_pro_active(user)
    if not pro_active and db.remaining_free_credits(user) <= 0:
        await _send_pro_offer(chat_msg, user, prefix="⚠️ Bepul limit tugadi.\n\n")
        return

    label = "10 listlik PRO" if mode == "pro" else ("standart" if mode == "full" else "qisqa")
    status_msg = await chat_msg.answer(f"⏳ <b>Gemini AI</b> {label} dars ishlanmasini tuzmoqda...")
    tmp_path = None
    try:
        plan = await asyncio.to_thread(
            generate_lesson_plan,
            subject=subject,
            topic_title=topic_title,
            lesson_type=lesson_type,
            duration=duration,
            students_count=students_count,
            mode=mode,
        )

        images = []
        if mode in ("full", "pro"):
            await status_msg.edit_text("🖼 Mavzuga mos rasmlar qidirilmoqda (Wikimedia Commons)...")
            queries = plan.get("image_search_queries") or [topic_title]
            img_count = 4 if mode == "pro" else 2
            images = await asyncio.to_thread(fetch_wikimedia_images, queries, img_count)

        await status_msg.edit_text("📄 <b>Word (.docx)</b> hujjat shakllantirilmoqda...")
        fd, tmp_path = tempfile.mkstemp(suffix=".docx")
        os.close(fd)

        await asyncio.to_thread(
            build_lesson_docx,
            output_path=tmp_path,
            subject=subject,
            group_name=group_name,
            lesson_date=lesson_date,
            topic_num=topic_num,
            topic_title=topic_title,
            lesson_type=lesson_type,
            duration=duration,
            students_count=students_count,
            teacher_name=teacher_name,
            plan=plan,
            mode=mode,
            images=images,
        )

        lesson_id = db.save_lesson(
            user_id=user_id,
            subject=subject,
            group_name=group_name,
            lesson_date=lesson_date,
            topic_num=topic_num,
            topic_title=topic_title,
            lesson_type=lesson_type,
            duration=duration,
            students_count=students_count,
            mode=mode,
            plan_data=plan,
        )

        if not pro_active:
            db.consume_free_credit(user_id)
            updated_user = db.get_user(user_id) or {}
            limit_note = f"\n🎁 Qolgan bepul limit: <b>{db.remaining_free_credits(updated_user)}/{db.FREE_LIMIT}</b>"
        else:
            limit_note = "\n💎 <b>PRO rejim (10 listlik format)</b>"

        fname = f"{_safe_filename(topic_title)}.docx"
        kb = InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="🔄 Qayta generatsiya qilish", callback_data=f"regen:{lesson_id}")]]
        )
        await chat_msg.answer_document(
            document=FSInputFile(tmp_path, filename=fname),
            caption=(
                f"✅ <b>Tayyor!</b>\n"
                f"📘 Fan: {html.escape(subject)}\n"
                f"🎯 Mavzu: {html.escape(topic_title)}\n"
                f"👨‍🏫 O‘qituvchi: {html.escape(teacher_name)}"
                f"{limit_note}"
            ),
            reply_markup=kb,
        )
        await status_msg.delete()
        await chat_msg.answer("Yana dars ishlanmasi yaratish uchun menyudan foydalaning:", reply_markup=main_menu_kb())
    except Exception as e:
        logger.exception("Dars ishlanmasini yaratishda xato:")
        await status_msg.edit_text(
            f"❌ Xatolik yuz berdi: <code>{html.escape(str(e))}</code>\n"
            "GEMINI_API_KEY sozlanganini va internet aloqasini tekshiring."
        )
        await chat_msg.answer("Asosiy menyu:", reply_markup=main_menu_kb())
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


# ──────────────────────────────────────────
#  MENING DARSLARIM & QAYTA GENERATSIYA
# ──────────────────────────────────────────
@router.message(F.text == "📚 Mening darslarim")
async def show_my_lessons(message: Message) -> None:
    lessons = db.get_user_lessons(message.from_user.id, limit=8)
    if not lessons:
        await message.answer("Hozircha saqlangan dars ishlanmalari yo‘q.", reply_markup=main_menu_kb())
        return

    buttons = []
    for item in lessons:
        prefix = "💎" if item["mode"] == "pro" else ("📚" if item["mode"] == "full" else "⚡")
        title = item["topic_title"]
        short = (title[:34] + "…") if len(title) > 35 else title
        buttons.append(
            [InlineKeyboardButton(text=f"{prefix} {short}", callback_data=f"dl:{item['id']}")]
        )
    await message.answer("📚 <b>Oxirgi yaratilgan dars ishlanmalaringiz:</b>", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@router.callback_query(F.data.startswith("dl:"))
async def redownload_lesson(call: CallbackQuery) -> None:
    lesson_id = int(call.data.split(":", 1)[1])
    item = db.get_lesson_by_id(lesson_id, call.from_user.id)
    if not item:
        await call.answer("Dars topilmadi.", show_alert=True)
        return
    await call.answer("Fayl tayyorlanmoqda...")

    user = db.get_user(call.from_user.id) or {}
    teacher_name = user.get("full_name") or "O‘qituvchi"
    plan = item["plan_data"]
    images = []
    if item["mode"] in ("full", "pro"):
        queries = plan.get("image_search_queries") or [item["topic_title"]]
        img_count = 4 if item["mode"] == "pro" else 2
        images = await asyncio.to_thread(fetch_wikimedia_images, queries, img_count)

    tmp_path = None
    try:
        fd, tmp_path = tempfile.mkstemp(suffix=".docx")
        os.close(fd)
        await asyncio.to_thread(
            build_lesson_docx,
            output_path=tmp_path,
            subject=item["subject"],
            group_name=item["group_name"],
            lesson_date=item["lesson_date"],
            topic_num=item["topic_num"],
            topic_title=item["topic_title"],
            lesson_type=item["lesson_type"],
            duration=item["duration"],
            students_count=item["students_count"],
            teacher_name=teacher_name,
            plan=plan,
            mode=item["mode"],
            images=images,
        )
        fname = f"{_safe_filename(item['topic_title'])}.docx"
        await call.message.answer_document(
            document=FSInputFile(tmp_path, filename=fname),
            caption=f"📄 <b>{html.escape(item['topic_title'])}</b> (arxivdan yuklandi)",
        )
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


@router.callback_query(F.data.startswith("regen:"))
async def regenerate_lesson(call: CallbackQuery) -> None:
    lesson_id = int(call.data.split(":", 1)[1])
    item = db.get_lesson_by_id(lesson_id, call.from_user.id)
    if not item:
        await call.answer("Dars topilmadi.", show_alert=True)
        return

    user = db.get_user(call.from_user.id) or {}
    pro_active = db.is_pro_active(user)
    if not pro_active and db.remaining_free_credits(user) <= 0:
        await call.answer("Bepul limit tugagan!", show_alert=True)
        await _send_pro_offer(call.message, user, prefix="⚠️ Qayta generatsiya uchun PRO obuna kerak.\n\n")
        return

    await call.answer()
    teacher_name = user.get("full_name") or "O‘qituvchi"
    await _generate_and_send_docx(
        chat_msg=call.message,
        user_id=call.from_user.id,
        subject=item["subject"],
        group_name=item["group_name"],
        lesson_date=item["lesson_date"],
        topic_num=item["topic_num"],
        topic_title=item["topic_title"],
        lesson_type=item["lesson_type"],
        duration=item["duration"],
        students_count=item["students_count"],
        teacher_name=teacher_name,
        mode=item["mode"],
    )


# ──────────────────────────────────────────
#  RENDER WEB SERVER + POLLING
# ──────────────────────────────────────────
async def _handle_root(_request):
    return web.Response(text="📚 AI Teacher Reja Bot — ishlayapti!")


async def _handle_health(_request):
    return web.Response(text="OK")


async def _handle_ping(_request):
    return web.Response(text="pong")


async def _keep_alive_task():
    if not SERVICE_URL:
        return
    await asyncio.sleep(60)
    async with aiohttp.ClientSession() as session:
        while True:
            try:
                async with session.get(f"{SERVICE_URL}/ping", timeout=aiohttp.ClientTimeout(total=10)) as resp:
                    logger.info(f"Keep-alive ping: {resp.status}")
            except Exception as e:
                logger.warning(f"Ping xatosi: {e}")
            await asyncio.sleep(600)


async def main() -> None:
    if not BOT_TOKEN:
        logger.error("❌ BOT_TOKEN topilmadi!")
        raise SystemExit(1)

    db.init_db()
    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    dp.include_router(router)

    await bot.delete_webhook(drop_pending_updates=True)

    app = web.Application()
    app.router.add_get("/", _handle_root)
    app.router.add_get("/health", _handle_health)
    app.router.add_get("/ping", _handle_ping)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    logger.info(f"🌐 Web server port {PORT} da ishga tushdi")

    ping_task = asyncio.create_task(_keep_alive_task())
    try:
        logger.info("🤖 Bot polling boshlandi")
        await dp.start_polling(bot)
    finally:
        ping_task.cancel()
        await runner.cleanup()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
