"""Dentix — stomatologiya klinikalari uchun yengil demo Telegram bot.

Barcha ma'lumotlar xotirada, har bir foydalanuvchi (user_id) uchun alohida
saqlanadi. Ma'lumotlar bazasi, SMS yoki AI qo'ng'iroq API'lari ishlatilmaydi.
"""

from __future__ import annotations

import asyncio
import html
import logging
import os
from contextlib import suppress
from typing import Any

from aiogram import Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    User,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("dentix")

# ─── Konfiguratsiya ──────────────────────────────────────────────────────────

# Buyurtma tugmasi uchun bog'lanish manzili. O'z Telegram usernameingizni yozing (@ belgisisiz).
CONTACT_USERNAME = "nasriddinov1018"
CONTACT_URL = f"https://t.me/{CONTACT_USERNAME}"

DOCTOR_NAME = "Dr. Aziz"
ROOM_NAME = "3-xona"
MINUTES_PER_PATIENT = 15
AVERAGE_WAIT_MINUTES = 12

# Shifokor "KEYINGI" bosgandan keyin tanlaydigan variantlar:
# action -> (hisoblagich nomi, demo-log sarlavhasi)
OUTCOMES: dict[str, tuple[str, str]] = {
    "tomorrow": ("rebooked_tomorrow", "📅 <b>Ertaga qayta yozildi:</b>"),
    "day_after": ("rebooked_day_after", "📆 <b>Ertadan keyin qayta yozildi:</b>"),
    "completed": ("completed", "✅ <b>Muolaja tugadi:</b>"),
    "other": ("rebooked_other", "🗓 <b>Boshqa sanaga yozildi:</b>"),
}

COUNTER_LOG_LABELS: dict[str, str] = {
    "rebooked_tomorrow": "📅 Ertaga qayta yozilganlar",
    "rebooked_day_after": "📆 Ertadan keyin qayta yozilganlar",
    "completed": "✅ Muolajasi tugaganlar",
    "rebooked_other": "🗓 Boshqa sanaga yozilganlar",
}

# ─── In-memory demo holati ───────────────────────────────────────────────────

# Har bir Telegram foydalanuvchisi uchun alohida holat: states[user_id] = {...}
states: dict[int, dict[str, Any]] = {}


def initial_patients() -> list[dict[str, Any]]:
    """Boshlang'ich navbatdagi 3 ta bemor."""
    return [
        {
            "name": "Alisher Karimov",
            "doctor": DOCTOR_NAME,
            "room": ROOM_NAME,
            "user_id": None,
            "ticket": 1,
            "sms_sent": False,
            "call_sent": False,
        },
        {
            "name": "Madina Rustamova",
            "doctor": DOCTOR_NAME,
            "room": ROOM_NAME,
            "user_id": None,
            "ticket": 2,
            "sms_sent": False,
            "call_sent": False,
        },
        {
            "name": "Javohir To'rayev",
            "doctor": DOCTOR_NAME,
            "room": ROOM_NAME,
            "user_id": None,
            "ticket": 3,
            "sms_sent": False,
            "call_sent": False,
        },
    ]


def new_state() -> dict[str, Any]:
    """Yangi foydalanuvchi uchun boshlang'ich demo holati.

    accepted — shifokor qabuliga chaqirilgan bemorlar soni. Boshlang'ich holatda
    4 bemor allaqachon qabul qilingan (ularning muolajasi tugagan).
    rebooked_other — "Boshqa sana" tanlangan bemorlar uchun qo'shimcha hisoblagich.
    """
    return {
        "queue": initial_patients(),
        "current": None,
        "arrived_today": 7,
        "accepted": 4,
        "completed": 4,
        "rebooked_tomorrow": 0,
        "rebooked_day_after": 0,
        "rebooked_other": 0,
        "next_ticket": 4,
    }


def get_state(user_id: int) -> dict[str, Any]:
    """Foydalanuvchi holatini qaytaradi; bo'lmasa, boshlang'ich holat yaratadi."""
    state = states.get(user_id)
    if state is None:
        state = new_state()
        states[user_id] = state
    return state


# ─── Yordamchi funksiyalar ───────────────────────────────────────────────────


def esc(value: Any) -> str:
    """HTML matni uchun xavfsiz qiladi (apostrof va qo'shtirnoqlar tegilmaydi)."""
    return html.escape(str(value), quote=False)


def display_name(user: User) -> str:
    """Telegram profilidagi ismni oladi."""
    name = " ".join(part.strip() for part in (user.first_name, user.last_name) if part and part.strip())
    if name:
        return name
    if user.username:
        return f"@{user.username}"
    return f"Mehmon #{user.id}"


def find_queue_index(state: dict[str, Any], user_id: int) -> int | None:
    """Foydalanuvchining kutayotganlar ro'yxatidagi indeksi."""
    for index, patient in enumerate(state["queue"]):
        if patient.get("user_id") == user_id:
            return index
    return None


def is_user_active(state: dict[str, Any], user_id: int) -> bool:
    """Foydalanuvchi hozir navbatda yoki qabuldami?"""
    current = state["current"]
    return (current is not None and current.get("user_id") == user_id) or (
        find_queue_index(state, user_id) is not None
    )


def patients_ahead(state: dict[str, Any], queue_index: int) -> int:
    """Navbatdagi bemordan oldin turgan bemorlar soni.

    Qabulda bemor bo'lsa, u ham oldinda turgan hisoblanadi. Shu sababli
    ogohlantirish bosqichlari (2 -> SMS, 1 -> AI qo'ng'iroq, 0 -> zal ekrani)
    "KEYINGI" bosilganda yuboriladigan demo-log bilan bir xil ishlaydi.
    """
    return queue_index + (1 if state["current"] is not None else 0)


def wait_label(ahead: int) -> str:
    """Kutish vaqtini matn ko'rinishida qaytaradi (1 bemor = 15 daqiqa)."""
    if ahead <= 0:
        return "0 daqiqa (keyingi navbat sizniki)"
    return f"{ahead * MINUTES_PER_PATIENT} daqiqa"


def warning_status_text(ahead: int) -> str:
    """Foydalanuvchining joriy ogohlantirish bosqichi."""
    if ahead >= 3:
        return f"🔔 <b>Ogohlantirish:</b> hali erta — oldingizda {ahead} bemor."
    if ahead == 2:
        return "📩 <b>Ogohlantirish:</b> oldinda 2 bemor qoldi — sizga SMS yuborildi (demo)."
    if ahead == 1:
        return "🤖 <b>Ogohlantirish:</b> oldinda 1 bemor qoldi — sizga AI qo'ng'iroq qilindi (demo)."
    return "🖥 <b>Ogohlantirish:</b> siz navbatdasiz — keyingi chaqiriqda zal ekranida e'lon qilinasiz."


def sms_log(patient: dict[str, Any]) -> str:
    return (
        f"📩 <b>SMS (demo):</b> {esc(patient['name'])} — oldinda 2 bemor qoldi.\n"
        f"Taxminiy kutish: {2 * MINUTES_PER_PATIENT} daqiqa."
    )


def ai_call_log(patient: dict[str, Any]) -> str:
    return (
        f"🤖 <b>AI qo'ng'iroq (demo):</b> {esc(patient['name'])} — oldinda 1 bemor qoldi.\n"
        f"Iltimos, {esc(patient['room'])} yonida bo'lsin."
    )


def notify_patient_on_checkin(patient: dict[str, Any], ahead: int) -> list[str]:
    """Yangi bemor darhol 1- yoki 2-bosqichga tushsa, demo-xabar yaratadi."""
    if ahead == 2:
        patient["sms_sent"] = True
        return [sms_log(patient)]
    if ahead == 1:
        patient["call_sent"] = True
        return [ai_call_log(patient)]
    return []


def notify_waiting_after_call(state: dict[str, Any]) -> list[str]:
    """Navbatdagilarning yangi bosqichga o'tganlariga demo-xabar yuboradi."""
    logs: list[str] = []
    for index, patient in enumerate(state["queue"]):
        ahead = patients_ahead(state, index)
        if ahead == 2 and not patient.get("sms_sent"):
            patient["sms_sent"] = True
            logs.append(sms_log(patient))
        elif ahead == 1 and not patient.get("call_sent"):
            patient["call_sent"] = True
            logs.append(ai_call_log(patient))
    return logs


def call_next_patient(state: dict[str, Any], logs: list[str]) -> None:
    """Navbat boshidagi bemorni qabulga chaqiradi va demo-logni to'ldiradi."""
    if not state["queue"]:
        state["current"] = None
        logs.append("📭 <b>Navbatda boshqa bemor yo'q.</b>\nShifokor keyingi bemorni kutmoqda.")
        return

    patient = state["queue"].pop(0)
    state["current"] = patient
    state["accepted"] += 1

    logs.append(
        f"🩺 <b>KEYINGI bemor:</b> {esc(patient['name'])} qabulga chaqirildi "
        f"({esc(patient['doctor'])} • {esc(patient['room'])})."
    )
    logs.append(
        f"🖥 <b>Zal ekrani (demo):</b> «{esc(patient['name'])}, iltimos, {esc(patient['room'])}ga kiring!»"
    )
    logs.extend(notify_waiting_after_call(state))


# ─── Klaviaturalar ───────────────────────────────────────────────────────────


def main_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🧑 Bemor (Navbat / Check-in)", callback_data="menu:patient")],
            [InlineKeyboardButton(text="👨‍⚕️ Shifokor paneli (1-Tugmali)", callback_data="menu:doctor")],
            [InlineKeyboardButton(text="📊 Rahbar paneli (Statistika)", callback_data="menu:leader")],
            [InlineKeyboardButton(text="🔄 Demo'ni qayta boshlash", callback_data="menu:reset")],
            [InlineKeyboardButton(text="📞 Klinikam uchun buyurtma berish", callback_data="menu:order")],
        ]
    )


def patient_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📲 Navbatga yozilish (QR Check-in)", callback_data="pat:checkin")],
            [InlineKeyboardButton(text="👀 Jonli navbatimni ko'rish", callback_data="pat:live")],
            [InlineKeyboardButton(text="🏠 Asosiy menyu", callback_data="menu:main")],
        ]
    )


def after_checkin_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="👀 Jonli navbatimni ko'rish", callback_data="pat:live")],
            [InlineKeyboardButton(text="⬅️ Bemor bo'limi", callback_data="menu:patient")],
            [InlineKeyboardButton(text="🏠 Asosiy menyu", callback_data="menu:main")],
        ]
    )


def live_queue_keyboard(state: dict[str, Any], user_id: int) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text="🔄 Yangilash", callback_data="pat:refresh")]]
    if not is_user_active(state, user_id):
        rows.append(
            [InlineKeyboardButton(text="📲 Navbatga yozilish (QR Check-in)", callback_data="pat:checkin")]
        )
    rows.append([InlineKeyboardButton(text="⬅️ Bemor bo'limi", callback_data="menu:patient")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def doctor_panel_keyboard() -> InlineKeyboardMarkup:
    # Panelning yagona katta amaliy tugmasi + menyuga qaytish.
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➡️ KEYINGI (Next)", callback_data="doc:next")],
            [InlineKeyboardButton(text="🏠 Asosiy menyu", callback_data="menu:main")],
        ]
    )


def outcome_keyboard(ticket: int) -> InlineKeyboardMarkup:
    # Callback ichida bemor raqami ham yuboriladi: eskirgan oynani ikki marta
    # bosish keyingi bemorga tasodifan qo'llanib ketmaydi.
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📅 Ertaga", callback_data=f"doc:out:tomorrow:{ticket}")],
            [InlineKeyboardButton(text="📆 Ertadan keyin", callback_data=f"doc:out:day_after:{ticket}")],
            [InlineKeyboardButton(text="✅ Muolaja tugadi", callback_data=f"doc:out:completed:{ticket}")],
            [InlineKeyboardButton(text="🗓 Boshqa sana", callback_data=f"doc:out:other:{ticket}")],
        ]
    )


def leader_panel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Yangilash", callback_data="leader:refresh")],
            [InlineKeyboardButton(text="📞 Klinikam uchun buyurtma berish", callback_data="menu:order")],
            [InlineKeyboardButton(text="🏠 Asosiy menyu", callback_data="menu:main")],
        ]
    )


def order_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💬 Telegram orqali bog'lanish", url=CONTACT_URL)],
            [InlineKeyboardButton(text="⬅️ Asosiy menyu", callback_data="menu:main")],
        ]
    )


# ─── Matnlar: umumiy va bemor bo'limi ────────────────────────────────────────

MAIN_MENU_TEXT = (
    "🦷 <b>Dentix</b> — stomatologiya klinikalari uchun aqlli navbat demo-boti\n\n"
    "Bu demo-bot klinika ishini uchta nuqtai nazardan ko'rsatadi:\n"
    "• 🧑 <b>Bemor</b> — QR check-in va jonli navbat;\n"
    "• 👨‍⚕️ <b>Shifokor</b> — bitta tugma bilan qabulni boshqarish;\n"
    "• 📊 <b>Rahbar</b> — bugungi statistika va o'rtacha kutish vaqti.\n\n"
    "<i>Barcha ma'lumotlar faqat sizning demo sessiyangizda, xotirada saqlanadi.</i>\n\n"
    "Kerakli bo'limni tanlang 👇"
)

RESET_NOTICE = (
    "🔄 <b>Demo qayta boshlandi!</b>\n"
    "Navbat, hisoblagichlar va barcha sozlamalar boshlang'ich holatga qaytdi: "
    "navbatda yana 3 bemor bor.\n\n"
)

ORDER_TEXT = (
    "📞 <b>Klinikangiz uchun Dentix botini buyurtma qiling!</b>\n\n"
    "Dentix demo-botini klinikangizga moslashtirish, ishga tushirish va "
    "xodimlaringizni o'rgatish bo'yicha biz bilan bog'laning.\n\n"
    "<b>Klinikangizda nimalar bo'ladi?</b>\n"
    "• QR check-in va jonli navbat;\n"
    "• SMS, AI qo'ng'iroq va zal ekrani integratsiyalari;\n"
    "• Shifokor uchun 1 tugmali qabul paneli;\n"
    "• Rahbar uchun real vaqt statistikasi.\n\n"
    f"💬 <b>Telegram:</b> @{CONTACT_USERNAME}\n\n"
    "<i>Quyidagi tugma orqali to'g'ridan-to'g'ri yozishingiz mumkin.</i>"
)


def patient_menu_text(state: dict[str, Any]) -> str:
    current = state["current"]
    current_text = esc(current["name"]) if current is not None else "yo'q"
    return (
        "🧑 <b>Bemor bo'limi</b>\n\n"
        "QR kod orqali navbatga yoziling yoki navbatingizni jonli kuzatib turing.\n\n"
        f"👥 Navbatda kutayotganlar: <b>{len(state['queue'])} kishi</b>\n"
        f"🚶 Hozir qabulda: <b>{current_text}</b>\n\n"
        "Kerakli amalni tanlang 👇"
    )


def checkin_success_text(patient: dict[str, Any], ahead: int, immediate_logs: list[str]) -> str:
    lines = [
        "✅ <b>Siz navbatga yozildingiz!</b>",
        "",
        f"🎫 Navbat raqami: <b>#{patient['ticket']}</b>",
        f"👤 Bemor: <b>{esc(patient['name'])}</b>",
        f"👨‍⚕️ Shifokor: <b>{esc(patient['doctor'])}</b> • {esc(patient['room'])}",
        f"👥 Oldingizda: <b>{ahead} bemor</b>",
        f"⏳ Taxminiy kutish: <b>{wait_label(ahead)}</b>",
    ]
    if immediate_logs:
        lines += ["", *immediate_logs]
    lines += [
        "",
        "<b>🔔 3 bosqichli ogohlantirish zanjiri (demo):</b>",
        "1️⃣ 2 bemor qolganda — 📩 SMS yuboriladi",
        "2️⃣ 1 bemor qolganda — 🤖 AI qo'ng'iroq qiladi",
        "3️⃣ Navbatingiz kelganda — 🖥 Zal ekranida e'lon qilinadi",
        "",
        "<i>Bu demo: SMS va AI qo'ng'iroqlar haqiqatda yuborilmaydi.</i>",
    ]
    return "\n".join(lines)


def checkin_existing_text(state: dict[str, Any], patient: dict[str, Any], queue_index: int) -> str:
    ahead = patients_ahead(state, queue_index)
    return "\n".join(
        [
            "ℹ️ <b>Siz allaqachon navbatdasiz</b>",
            "",
            f"🎫 Navbat raqami: <b>#{patient['ticket']}</b>",
            f"👤 Bemor: <b>{esc(patient['name'])}</b>",
            f"👨‍⚕️ Shifokor: <b>{esc(patient['doctor'])}</b> • {esc(patient['room'])}",
            f"👥 Oldingizda: <b>{ahead} bemor</b>",
            f"⏳ Taxminiy kutish: <b>{wait_label(ahead)}</b>",
            "",
            warning_status_text(ahead),
            "",
            "Navbatni jonli kuzatish uchun quyidagi tugmani bosing 👇",
        ]
    )


def checkin_current_text(patient: dict[str, Any]) -> str:
    return (
        "🟢 <b>Siz hozir shifokor qabulidasiz</b>\n\n"
        f"👤 Bemor: <b>{esc(patient['name'])}</b>\n"
        f"👨‍⚕️ Shifokor: <b>{esc(patient['doctor'])}</b> • {esc(patient['room'])}\n\n"
        f"Iltimos, {esc(patient['room'])}ga kiring."
    )


def live_queue_text(state: dict[str, Any], user_id: int) -> str:
    queue = state["queue"]
    current = state["current"]
    current_text = esc(current["name"]) if current is not None else "yo'q"
    lines = [
        "👀 <b>Jonli navbat</b>",
        "",
        f"👨‍⚕️ Shifokor: <b>{DOCTOR_NAME}</b> • {ROOM_NAME}",
        f"🚶 Hozir qabulda: <b>{current_text}</b>",
        f"👥 Navbatda kutayotganlar: <b>{len(queue)} kishi</b>",
    ]

    if queue:
        lines += ["", "<b>Navbat ro'yxati:</b>"]
        for number, patient in enumerate(queue, start=1):
            suffix = "  ← siz" if patient.get("user_id") == user_id else ""
            lines.append(f"{number}. {esc(patient['name'])}{suffix}")
    else:
        lines += ["", "📭 Navbat hozircha bo'sh."]

    queue_index = find_queue_index(state, user_id)
    lines.append("")

    if current is not None and current.get("user_id") == user_id:
        lines += [
            "🟢 <b>Siz hozir shifokor qabulidasiz.</b>",
            f"Iltimos, {esc(current['room'])}ga kiring.",
        ]
    elif queue_index is not None:
        patient = queue[queue_index]
        ahead = patients_ahead(state, queue_index)
        lines += [
            "🙋 <b>Sizning navbatingiz:</b>",
            f"🎫 Navbat raqami: <b>#{patient['ticket']}</b>",
            f"👥 Oldingizda: <b>{ahead} bemor</b>",
            f"⏳ Taxminiy kutish: <b>{wait_label(ahead)}</b>",
            "",
            warning_status_text(ahead),
        ]
    else:
        ahead_for_new = len(queue) + (1 if current is not None else 0)
        if ahead_for_new == 0:
            lines += [
                "ℹ️ Siz hozir navbatda emassiz.",
                "📲 Navbat bo'sh — yozilsangiz, birinchi bo'lib qabulga chaqirilasiz.",
            ]
        else:
            lines += [
                "ℹ️ Siz hozir navbatda emassiz.",
                f"📲 Yangi bemor uchun taxminiy kutish: <b>{ahead_for_new * MINUTES_PER_PATIENT} daqiqa</b>",
            ]

    lines += ["", f"<i>Hisob-kitob: 1 bemor ≈ {MINUTES_PER_PATIENT} daqiqa.</i>"]
    return "\n".join(lines)


# ─── Matnlar: shifokor va rahbar panellari ───────────────────────────────────


def doctor_panel_text(state: dict[str, Any]) -> str:
    current = state["current"]
    queue = state["queue"]

    if current is not None:
        current_block = (
            f"🟢 <b>Hozir xonada:</b> {esc(current['name'])} (№{current['ticket']})\n"
            f"👨‍⚕️ {esc(current['doctor'])} • {esc(current['room'])}"
        )
        hint = "KEYINGI bosilsa, joriy bemor bo'yicha qaror so'raladi."
    else:
        current_block = "⚪ <b>Hozir xonada:</b> bemor yo'q"
        hint = "KEYINGI bosilsa, navbatdagi birinchi bemor qabulga chaqiriladi."

    if queue:
        queue_lines = [
            f"{number}. {esc(patient['name'])}" for number, patient in enumerate(queue[:5], start=1)
        ]
        if len(queue) > 5:
            queue_lines.append(f"… yana {len(queue) - 5} bemor")
        queue_block = f"⏳ <b>Navbatda kutayotganlar:</b> {len(queue)} kishi\n" + "\n".join(queue_lines)
    else:
        queue_block = "⏳ <b>Navbatda kutayotganlar:</b> 0 kishi"

    return (
        "👨‍⚕️ <b>Shifokor paneli</b>\n\n"
        f"{current_block}\n\n"
        f"{queue_block}\n\n"
        f"<i>{hint}</i>"
    )


def outcome_prompt_text(current: dict[str, Any]) -> str:
    return (
        "🦷 <b>Shifokor paneli</b>\n\n"
        f"👤 Hozirgi bemor: <b>{esc(current['name'])}</b> (№{current['ticket']})\n"
        f"👨‍⚕️ {esc(current['doctor'])} • {esc(current['room'])}\n\n"
        "❓ <b>Ushbu bemor qayta kelishi kerakmi?</b>\n\n"
        "Kerakli variantni tanlang 👇"
    )


def doctor_log_text(logs: list[str], state: dict[str, Any]) -> str:
    current = state["current"]
    if current is not None:
        summary = (
            f"🟢 <b>Hozir xonada:</b> {esc(current['name'])}\n"
            f"⏳ <b>Navbatda:</b> {len(state['queue'])} kishi"
        )
    else:
        summary = "⚪ <b>Hozir xonada:</b> bemor yo'q\n⏳ <b>Navbatda:</b> 0 kishi"

    return (
        "🦷 <b>Dentix — shifokor paneli</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "📋 <b>Demo-log:</b>\n\n"
        + "\n\n".join(logs)
        + "\n\n━━━━━━━━━━━━━━━━━━━━\n"
        + summary
        + "\n\n<i>Davom etish uchun «➡️ KEYINGI (Next)» tugmasini bosing.</i>"
    )


def leader_panel_text(state: dict[str, Any]) -> str:
    current = state["current"]
    current_text = esc(current["name"]) if current is not None else "yo'q"
    return (
        "📊 <b>Rahbar paneli</b>\n\n"
        "📅 <b>Bugungi ko'rsatkichlar:</b>\n"
        f"👥 Bugun kelgan bemorlar: <b>{state['arrived_today']} ta</b>\n"
        f"🩺 Shifokor qabul qilganlar: <b>{state['accepted']} ta</b>\n"
        f"✅ Muolajasi tugaganlar: <b>{state['completed']} ta</b>\n"
        f"📅 Ertaga qayta yozilganlar: <b>{state['rebooked_tomorrow']} ta</b>\n"
        f"📆 Ertadan keyin qayta yozilganlar: <b>{state['rebooked_day_after']} ta</b>\n"
        f"🗓 Boshqa sanaga yozilganlar: <b>{state['rebooked_other']} ta</b>\n\n"
        f"⏱ <b>O'rtacha kutish vaqti:</b> {AVERAGE_WAIT_MINUTES} daqiqa\n"
        f"🚶 <b>Hozir qabulda:</b> {current_text}\n"
        f"⏳ <b>Navbatda kutayotganlar:</b> {len(state['queue'])} kishi\n\n"
        "<i>Demo: ma'lumotlar faqat sizning sessiyangizda saqlanadi.</i>"
    )


# ─── Xabarni tahrirlash ──────────────────────────────────────────────────────


async def render(callback: CallbackQuery, text: str, keyboard: InlineKeyboardMarkup) -> None:
    """Callback xabarini yangilaydi; matn o'zgarmagan bo'lsa xato bermaydi."""
    message = callback.message
    if not isinstance(message, Message):
        return
    try:
        await message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
    except TelegramBadRequest as exc:
        if "message is not modified" in str(exc).lower():
            return
        await message.answer(text, reply_markup=keyboard, parse_mode="HTML")


# ─── Handlerlar ──────────────────────────────────────────────────────────────

router = Router()


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    """Asosiy menyuni ko'rsatadi. Mavjud demo holati saqlanib qoladi."""
    if message.from_user is None:
        return
    get_state(message.from_user.id)
    await message.answer(MAIN_MENU_TEXT, reply_markup=main_menu_keyboard(), parse_mode="HTML")


@router.callback_query(F.data == "menu:main")
async def cb_main_menu(callback: CallbackQuery) -> None:
    await callback.answer()
    await render(callback, MAIN_MENU_TEXT, main_menu_keyboard())


@router.callback_query(F.data == "menu:reset")
async def cb_reset(callback: CallbackQuery) -> None:
    """Faqat bosgan foydalanuvchining demo holatini boshlang'ichga qaytaradi."""
    states[callback.from_user.id] = new_state()
    await callback.answer("Demo qayta boshlandi 🔄")
    await render(callback, RESET_NOTICE + MAIN_MENU_TEXT, main_menu_keyboard())


@router.callback_query(F.data == "menu:order")
async def cb_order(callback: CallbackQuery) -> None:
    await callback.answer()
    await render(callback, ORDER_TEXT, order_keyboard())


# ─── Bemor bo'limi ───────────────────────────────────────────────────────────


@router.callback_query(F.data == "menu:patient")
async def cb_patient_menu(callback: CallbackQuery) -> None:
    state = get_state(callback.from_user.id)
    await callback.answer()
    await render(callback, patient_menu_text(state), patient_menu_keyboard())


@router.callback_query(F.data == "pat:checkin")
async def cb_checkin(callback: CallbackQuery) -> None:
    user = callback.from_user
    state = get_state(user.id)

    queue_index = find_queue_index(state, user.id)
    if queue_index is not None:
        await callback.answer("Siz allaqachon navbatdasiz 🙂")
        await render(
            callback,
            checkin_existing_text(state, state["queue"][queue_index], queue_index),
            after_checkin_keyboard(),
        )
        return

    current = state["current"]
    if current is not None and current.get("user_id") == user.id:
        await callback.answer("Siz hozir qabuldasiz 🙂")
        await render(callback, checkin_current_text(current), after_checkin_keyboard())
        return

    patient = {
        "name": display_name(user),
        "doctor": DOCTOR_NAME,
        "room": ROOM_NAME,
        "user_id": user.id,
        "ticket": state["next_ticket"],
        "sms_sent": False,
        "call_sent": False,
    }
    state["next_ticket"] += 1
    state["queue"].append(patient)
    state["arrived_today"] += 1

    ahead = patients_ahead(state, len(state["queue"]) - 1)
    immediate_logs = notify_patient_on_checkin(patient, ahead)

    await callback.answer("Navbatga yozildingiz ✅")
    await render(callback, checkin_success_text(patient, ahead, immediate_logs), after_checkin_keyboard())


@router.callback_query((F.data == "pat:live") | (F.data == "pat:refresh"))
async def cb_live_queue(callback: CallbackQuery) -> None:
    user_id = callback.from_user.id
    state = get_state(user_id)
    if callback.data == "pat:refresh":
        await callback.answer("Navbat yangilandi 🔄")
    else:
        await callback.answer()
    await render(callback, live_queue_text(state, user_id), live_queue_keyboard(state, user_id))


# ─── Shifokor paneli ─────────────────────────────────────────────────────────


@router.callback_query(F.data == "menu:doctor")
async def cb_doctor_menu(callback: CallbackQuery) -> None:
    state = get_state(callback.from_user.id)
    await callback.answer()
    await render(callback, doctor_panel_text(state), doctor_panel_keyboard())


@router.callback_query(F.data == "doc:next")
async def cb_doctor_next(callback: CallbackQuery) -> None:
    state = get_state(callback.from_user.id)
    current = state["current"]

    # Xonada bemor bor: avval uning taqdiri so'raladi.
    if current is not None:
        await callback.answer()
        await render(callback, outcome_prompt_text(current), outcome_keyboard(current["ticket"]))
        return

    # Xonada bemor yo'q: navbatdagi birinchi bemor avtomatik chaqiriladi.
    if not state["queue"]:
        await callback.answer(
            "⚠️ Navbatda bemor yo'q. Yangi bemor navbatga yozilishini kuting.",
            show_alert=True,
        )
        return

    logs: list[str] = []
    call_next_patient(state, logs)
    await callback.answer("Keyingi bemor chaqirildi ✅")
    await render(callback, doctor_log_text(logs, state), doctor_panel_keyboard())


@router.callback_query(F.data.startswith("doc:out:"))
async def cb_outcome(callback: CallbackQuery) -> None:
    """Joriy bemor bo'yicha qarorni qabul qiladi va keyingi bemorni chaqiradi."""
    parts = (callback.data or "").split(":")
    if len(parts) != 4 or parts[2] not in OUTCOMES or not parts[3].isdigit():
        await callback.answer("Noma'lum amal.", show_alert=True)
        return

    action, ticket = parts[2], int(parts[3])
    state = get_state(callback.from_user.id)
    current = state["current"]

    # Eski xabardagi tugma ikki marta bosilsa yoki boshqa bemorga tegishli bo'lsa.
    if current is None or current["ticket"] != ticket:
        await callback.answer("Bu oyna eskirgan — holat allaqachon o'zgargan.", show_alert=True)
        await render(callback, doctor_panel_text(state), doctor_panel_keyboard())
        return

    counter_key, action_label = OUTCOMES[action]
    state[counter_key] += 1

    logs = [
        f"{action_label} {esc(current['name'])} (№{current['ticket']})",
        f"📊 <b>{COUNTER_LOG_LABELS[counter_key]}:</b> {state[counter_key]} ta",
    ]

    # Joriy bemor xonadan chiqadi va keyingi bemor avtomatik chaqiriladi.
    state["current"] = None
    call_next_patient(state, logs)

    await callback.answer("Saqlandi ✅")
    await render(callback, doctor_log_text(logs, state), doctor_panel_keyboard())


# ─── Rahbar paneli ───────────────────────────────────────────────────────────


@router.callback_query(F.data == "menu:leader")
async def cb_leader_menu(callback: CallbackQuery) -> None:
    state = get_state(callback.from_user.id)
    await callback.answer()
    await render(callback, leader_panel_text(state), leader_panel_keyboard())


@router.callback_query(F.data == "leader:refresh")
async def cb_leader_refresh(callback: CallbackQuery) -> None:
    state = get_state(callback.from_user.id)
    await callback.answer("Statistika yangilandi 🔄")
    await render(callback, leader_panel_text(state), leader_panel_keyboard())


# ─── Render uchun health-check serveri (ixtiyoriy) ───────────────────────────


async def start_health_server() -> asyncio.AbstractServer | None:
    """PORT muhit o'zgaruvchisi berilgan bo'lsa, kichik HTTP health-check serveri.

    Render'dagi bepul Web Service uchun kerak: u ochiq port kutadi. Lokal
    ishga tushirishda PORT bo'lmasa, server umuman ishga tushmaydi.
    """
    port_raw = (os.getenv("PORT") or "").strip()
    if not port_raw:
        return None
    try:
        port = int(port_raw)
    except ValueError:
        logger.warning("PORT qiymati noto'g'ri: %r — health-check server o'chirildi.", port_raw)
        return None

    body = "Dentix demo bot ishlayapti.".encode("utf-8")
    response = (
        b"HTTP/1.1 200 OK\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n"
        + f"Content-Length: {len(body)}\r\n".encode("ascii")
        + b"Connection: close\r\n\r\n"
        + body
    )

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            with suppress(Exception):
                await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5)
            writer.write(response)
            await writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            writer.close()
            with suppress(Exception):
                await writer.wait_closed()

    server = await asyncio.start_server(handle, host="0.0.0.0", port=port)
    logger.info("Health-check server: http://0.0.0.0:%s", port)
    return server


def get_bot_token() -> str:
    token = (os.getenv("BOT_TOKEN") or "").strip()
    if not token or token == "your_token_here":
        raise SystemExit(
            "Xato: BOT_TOKEN topilmadi.\n"
            "Lokal ishga tushirish uchun BOT_TOKEN muhit o'zgaruvchisini o'rnating.\n"
            "Render'da BOT_TOKEN ni Environment Variables bo'limiga qo'shing."
        )
    return token


async def main() -> None:
    bot = Bot(token=get_bot_token())
    dispatcher = Dispatcher()
    dispatcher.include_router(router)

    health_server = await start_health_server()
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        logger.info("Dentix demo bot ishga tushdi.")
        await dispatcher.start_polling(bot)
    finally:
        if health_server is not None:
            health_server.close()
            await health_server.wait_closed()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
