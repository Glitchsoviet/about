from __future__ import annotations

import asyncio
import csv
import json
import logging
import os
import sys
import time
import warnings
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)
from telegram.warnings import PTBUserWarning

warnings.filterwarnings(
    "ignore",
    message=r"If 'per_message=False'.*",
    category=PTBUserWarning,
)

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
ENV_PATH = BASE_DIR / ".env"
DATA_DIR = BASE_DIR / "data"
APPLICATIONS_PATH = DATA_DIR / "applications.json"
LOG_FILE = BASE_DIR / "bot_log.txt"
EXPORT_PATH = DATA_DIR / "applications.csv"
EXPORT_BACKUP_PATH = DATA_DIR / "applications.csv.bak"

BOT_VERSION = "3.0.0"
RATE_LIMIT_MAX = 20
RATE_LIMIT_WINDOW = 60.0
SKIP_MARKERS = {"-", "пропуск", "skip", "нет", "no", "0", ""}
DEMO_VALUES = {"", "demo"}

STEP_CONSENT = "consent"
STEP_NAME = "name"
STEP_PHONE = "phone"
STEP_SERVICE = "service"
STEP_BUDGET = "budget"
STEP_COMMENT = "comment"
STEP_CONFIRM = "confirm"

CSV_HEADER = [
    "дата", "имя", "телефон", "услуга", "бюджет", "комментарий",
    "telegram_id", "username",
]

logger = logging.getLogger("application_bot")
CONFIG: Dict[str, Any] = {}
_STARTED_AT = time.monotonic()
_rate_state: Dict[int, tuple[float, int]] = {}


def setup_logging() -> None:
    logger.setLevel(logging.INFO)
    if logger.handlers:
        return
    fmt = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    stream = logging.StreamHandler(sys.stdout)
    stream.setFormatter(fmt)
    logger.addHandler(stream)
    try:
        file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
    except OSError:
        return
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def load_config() -> Dict[str, Any]:
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"Ошибка: не найден файл {CONFIG_PATH}")
        sys.exit(1)
    except json.JSONDecodeError as exc:
        print(f"Ошибка: не удалось прочитать {CONFIG_PATH}: {exc}")
        sys.exit(1)
    except OSError as exc:
        print(f"Ошибка: не удалось открыть {CONFIG_PATH}: {exc}")
        sys.exit(1)

    if not isinstance(data, dict):
        print("Ошибка: config.json должен содержать объект JSON")
        sys.exit(1)

    missing = [key for key in ("questions", "services", "budgets", "messages") if key not in data]
    if missing:
        print("Ошибка: в config.json нет обязательных ключей: " + ", ".join(missing))
        sys.exit(1)

    data.setdefault("service_name", "Услуги")
    data.setdefault("card_title", "Новая заявка")
    data.setdefault("confirm_prompt", "Подтвердить отправку заявки?")
    data.setdefault("start_message", data["messages"].get("start", "Нажмите /start"))
    data.setdefault("button_application", "Оставить заявку")
    data.setdefault("button_faq", "Частые вопросы")
    data.setdefault("button_all_questions", "Все вопросы")
    data.setdefault("button_back", "Назад")
    data.setdefault(
        "consent_text",
        "Нажимая «Согласен», вы даёте согласие на обработку персональных данных.",
    )
    data.setdefault("consent_button_yes", "Согласен")
    data.setdefault("consent_button_no", "Не согласен")
    data.setdefault("privacy_url", "")
    data.setdefault("faq", [])
    if not isinstance(data.get("faq"), list):
        data["faq"] = []
    if not isinstance(data.get("export"), dict):
        data["export"] = {}
    data["export"].setdefault("filename", "applications.csv")
    data["export"].setdefault("delimiter", ";")
    data["export"].setdefault("encoding", "utf-8-sig")
    return data


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def load_applications() -> List[Dict[str, Any]]:
    if not APPLICATIONS_PATH.exists():
        return []
    try:
        data = json.loads(APPLICATIONS_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        corrupt = APPLICATIONS_PATH.with_name(
            f"{APPLICATIONS_PATH.name}.corrupt.{int(time.time())}"
        )
        try:
            APPLICATIONS_PATH.rename(corrupt)
        except OSError:
            pass
        logger.warning("applications.json повреждён, файл сохранён как %s", corrupt.name)
        return []
    except OSError as exc:
        logger.warning("Не удалось прочитать applications.json: %s", exc)
        return []
    return data if isinstance(data, list) else []


def write_applications(applications: List[Dict[str, Any]]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = APPLICATIONS_PATH.with_name(APPLICATIONS_PATH.name + ".tmp")
    tmp_path.write_text(
        json.dumps(applications, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(tmp_path, APPLICATIONS_PATH)


def save_application(record: Dict[str, Any]) -> None:
    applications = load_applications()
    applications.append(record)
    write_applications(applications)
    logger.info("Заявка сохранена (всего: %d)", len(applications))


def _rate_limited(user_id: int) -> bool:
    now = time.monotonic()
    window_start, count = _rate_state.get(user_id, (now, 0))
    if now - window_start >= RATE_LIMIT_WINDOW:
        window_start, count = now, 0
    count += 1
    _rate_state[user_id] = (window_start, count)
    if len(_rate_state) > 1000:
        cutoff = now - RATE_LIMIT_WINDOW
        for uid in [u for u, (start, _) in _rate_state.items() if start < cutoff]:
            _rate_state.pop(uid, None)
    return count > RATE_LIMIT_MAX


def _mask_id(raw: str) -> str:
    digits = "".join(ch for ch in raw if ch.isdigit())
    return "****" + digits[-4:] if len(digits) > 4 else "(не задан)"


def _is_admin(update: Update) -> bool:
    raw = os.getenv("ADMIN_CHAT_ID", "").strip()
    if not raw:
        return False
    user = update.effective_user
    chat = update.effective_chat
    return bool(
        (user is not None and str(user.id) == raw)
        or (chat is not None and str(chat.id) == raw)
    )


def _user_info(user: Any) -> Dict[str, Any]:
    return {
        "id": user.id if user else 0,
        "name": user.full_name if user else "Пользователь",
        "username": user.username if user else "",
    }


def build_card(config: Dict[str, Any], answers: Dict[str, Any], user_info: Dict[str, Any]) -> str:
    lines = [
        str(config.get("card_title", "Новая заявка")),
        f"Услуга: {config.get('service_name', 'Услуги')}",
        f"Клиент: {user_info.get('name', '-')} (ID: {user_info.get('id', '-')})",
        f"Имя: {answers.get('name', '-')}",
        f"Телефон: {answers.get('phone', '-')}",
        f"Услуга: {answers.get('service_label', '-')}",
        f"Бюджет: {answers.get('budget_label', '-')}",
        f"Комментарий: {answers.get('comment') or '(без комментария)'}",
        f"Время: {now_str()}",
    ]
    return "\n".join(lines)


def _service_keyboard(config: Dict[str, Any]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(s["label"], callback_data=f"svc:{s['key']}")]
        for s in config["services"]
    ])


def _budget_keyboard(config: Dict[str, Any]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(b["label"], callback_data=f"bud:{b['key']}")]
        for b in config["budgets"]
    ])


def _consent_keyboard(config: Dict[str, Any]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(
            config.get("consent_button_yes", "Согласен"),
            callback_data="consent:yes",
        ),
        InlineKeyboardButton(
            config.get("consent_button_no", "Не согласен"),
            callback_data="consent:no",
        ),
    ]])


def _confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("Да, отправить", callback_data="conf:yes"),
        InlineKeyboardButton("Отмена", callback_data="conf:no"),
    ]])


def _admin_keyboard(user_info: Dict[str, Any]) -> InlineKeyboardMarkup:
    uid = user_info.get("id", 0)
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("Связаться", callback_data=f"lead:contact:{uid}"),
        InlineKeyboardButton("Принять", callback_data=f"lead:accept:{uid}"),
    ]])


def _faq_list_keyboard(config: Dict[str, Any]) -> InlineKeyboardMarkup:
    items = config.get("faq", [])
    rows = [
        [InlineKeyboardButton(item["question"], callback_data=f"faq:q:{idx}")]
        for idx, item in enumerate(items)
    ]
    if rows:
        rows.append([InlineKeyboardButton(
            config.get("button_all_questions", "Все вопросы"),
            callback_data="faq:all",
        )])
    return InlineKeyboardMarkup(rows)


def _faq_answer_keyboard(config: Dict[str, Any]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(
            config.get("button_back", "Назад"),
            callback_data="faq:list",
        )
    ]])


async def _edit_or_send(
    query: Any,
    context: ContextTypes.DEFAULT_TYPE,
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> None:
    if query.message:
        try:
            await query.edit_message_text(text, reply_markup=reply_markup)
            return
        except Exception:
            logger.debug("Не удалось отредактировать сообщение", exc_info=True)
    chat_id = query.from_user.id if query.from_user else None
    if chat_id:
        await context.bot.send_message(chat_id=chat_id, text=text, reply_markup=reply_markup)


async def _begin_flow(update: Update, context: ContextTypes.DEFAULT_TYPE, query: Any) -> None:
    context.user_data.clear()
    context.user_data["user_info"] = _user_info(query.from_user or update.effective_user)
    context.user_data["consent"] = False
    context.user_data["step"] = STEP_CONSENT
    text = str(CONFIG.get("consent_text", ""))
    privacy_url = str(CONFIG.get("privacy_url", "")).strip()
    if privacy_url:
        text = f"{text}\n\nПолитика конфиденциальности: {privacy_url}"
    await _edit_or_send(query, context, text, reply_markup=_consent_keyboard(CONFIG))


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.clear()
    context.user_data["user_info"] = _user_info(update.effective_user)
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton(
            CONFIG.get("button_application", "Оставить заявку"),
            callback_data="app:start",
        )
    ]])
    await update.effective_message.reply_text(
        CONFIG.get("start_message", CONFIG["messages"]["start"]),
        reply_markup=keyboard,
    )


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.clear()
    await update.effective_message.reply_text(CONFIG["messages"]["cancel"])


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    commands = (
        "Команды:\n"
        "/start — оставить заявку\n"
        "/cancel — отменить заполнение\n"
        "/faq — частые вопросы\n"
        "/status — статистика\n"
        "/export — экспорт заявок в CSV (администратор)\n"
        "/log — последние строки журнала (администратор)\n"
        "/delete — удалить свои заявки"
    )
    intro = str(CONFIG["messages"].get("help", "")).strip()
    text = f"{intro}\n\n{commands}" if intro else commands
    await update.effective_message.reply_text(text)


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    applications = load_applications()
    if not _is_admin(update):
        await update.effective_message.reply_text(f"Заявок отправлено: {len(applications)}")
        return
    seconds = int(time.monotonic() - _STARTED_AT)
    uptime = f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
    lines = [
        f"Заявок: {len(applications)}",
        f"Аптайм: {uptime}",
    ]
    if applications:
        lines.append("Последние заявки:")
        for record in applications[-3:]:
            answers = record.get("answers", {})
            lines.append(
                f"• {record.get('timestamp', '-')} | {answers.get('name', '-')} | "
                f"{answers.get('phone', '-')} | {answers.get('service_label', '-')} | "
                f"{answers.get('budget_label', '-')}"
            )
    await update.effective_message.reply_text("\n".join(lines))


async def cmd_faq(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not CONFIG.get("faq"):
        await update.effective_message.reply_text("В разделе FAQ пока нет вопросов.")
        return
    await update.effective_message.reply_text(
        "Частые вопросы:",
        reply_markup=_faq_list_keyboard(CONFIG),
    )


async def cmd_export(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        await update.effective_message.reply_text("Нет доступа.")
        return
    applications = load_applications()
    export_cfg = CONFIG.get("export", {})
    delimiter = export_cfg.get("delimiter", ";")
    encoding = export_cfg.get("encoding", "utf-8-sig")
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if EXPORT_PATH.exists():
            try:
                EXPORT_PATH.replace(EXPORT_BACKUP_PATH)
            except OSError:
                pass
        with open(EXPORT_PATH, "w", encoding=encoding, newline="") as fh:
            writer = csv.writer(fh, delimiter=delimiter)
            writer.writerow(CSV_HEADER)
            for record in applications:
                answers = record.get("answers", {})
                user_info = record.get("user_info", {})
                writer.writerow([
                    record.get("timestamp", ""),
                    answers.get("name", ""),
                    answers.get("phone", ""),
                    answers.get("service_label", ""),
                    answers.get("budget_label", ""),
                    answers.get("comment", ""),
                    user_info.get("id", ""),
                    user_info.get("username", ""),
                ])
        with open(EXPORT_PATH, "rb") as fh:
            await update.effective_message.reply_document(
                document=fh,
                filename=EXPORT_PATH.name,
                caption=f"Заявок: {len(applications)}",
            )
    except Exception:
        logger.exception("Не удалось выполнить экспорт заявок")
        await update.effective_message.reply_text("Не удалось выполнить экспорт заявок.")


async def cmd_log(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_admin(update):
        await update.effective_message.reply_text("Нет доступа.")
        return
    try:
        if not LOG_FILE.exists():
            await update.effective_message.reply_text("Журнал пока пуст.")
            return
        lines = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-10:]
        text = "\n".join(lines)[-3900:] or "(пусто)"
        await update.effective_message.reply_text(f"Последние строки журнала:\n{text}")
    except OSError:
        logger.exception("Не удалось прочитать журнал")
        await update.effective_message.reply_text("Не удалось прочитать журнал.")


async def cmd_delete(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id if update.effective_user else 0
    applications = load_applications()
    remaining = [
        record for record in applications
        if record.get("user_info", {}).get("id") != user_id
    ]
    removed = len(applications) - len(remaining)
    if not removed:
        await update.effective_message.reply_text("Заявок не найдено.")
        return
    try:
        write_applications(remaining)
    except OSError:
        logger.exception("Не удалось удалить заявки пользователя %s", user_id)
        await update.effective_message.reply_text("Не удалось удалить заявки.")
        return
    logger.info("Пользователь %s удалил заявок: %d", user_id, removed)
    await update.effective_message.reply_text(f"Удалено заявок: {removed}.")


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if not message or not message.text:
        return
    user_id = update.effective_user.id if update.effective_user else 0
    if _rate_limited(user_id):
        await message.reply_text("Слишком много сообщений. Подождите минуту.")
        return

    step = context.user_data.get("step")
    text = message.text.strip()

    if step == STEP_NAME:
        if not text:
            await message.reply_text("Пожалуйста, введите имя.")
            return
        context.user_data["name"] = text
        context.user_data["step"] = STEP_PHONE
        await message.reply_text(CONFIG["questions"]["phone"])
        return

    if step == STEP_PHONE:
        if not text:
            await message.reply_text("Пожалуйста, введите телефон.")
            return
        context.user_data["phone"] = text
        context.user_data["step"] = STEP_SERVICE
        await message.reply_text(
            CONFIG["questions"]["service"],
            reply_markup=_service_keyboard(CONFIG),
        )
        return

    if step == STEP_COMMENT:
        if text.lower() in SKIP_MARKERS:
            text = ""
        context.user_data["comment"] = text
        context.user_data["step"] = STEP_CONFIRM
        answers = {
            "name": context.user_data.get("name", "-"),
            "phone": context.user_data.get("phone", "-"),
            "service_label": context.user_data.get("service_label", "-"),
            "budget_label": context.user_data.get("budget_label", "-"),
            "comment": context.user_data.get("comment") or "",
        }
        user_info = context.user_data.get("user_info") or _user_info(update.effective_user)
        card = build_card(CONFIG, answers, user_info)
        prompt = CONFIG.get("confirm_prompt", "Подтвердить отправку заявки?")
        await message.reply_text(
            f"{prompt}\n\n{card}",
            reply_markup=_confirm_keyboard(),
        )
        return

    if step in (STEP_SERVICE, STEP_BUDGET, STEP_CONFIRM):
        await message.reply_text("Пожалуйста, выберите вариант кнопкой под сообщением.")
        return

    if step == STEP_CONSENT:
        await message.reply_text("Нажмите «Согласен» или «Не согласен» под сообщением.")
        return

    await message.reply_text("Чтобы оставить заявку, нажмите /start.")


async def _handle_faq(update: Update, context: ContextTypes.DEFAULT_TYPE, data: str) -> None:
    query = update.callback_query
    await query.answer()
    items = CONFIG.get("faq", [])
    if data == "faq:list":
        if not items:
            await _edit_or_send(query, context, "В разделе FAQ пока нет вопросов.")
            return
        await _edit_or_send(
            query, context, "Частые вопросы:",
            reply_markup=_faq_list_keyboard(CONFIG),
        )
        return
    if data == "faq:all":
        if not items:
            await _edit_or_send(query, context, "В разделе FAQ пока нет вопросов.")
            return
        text = "\n\n".join(
            f"{item.get('question', '')}\n{item.get('answer', '')}" for item in items
        )
        await _edit_or_send(
            query, context, text,
            reply_markup=_faq_answer_keyboard(CONFIG),
        )
        return
    if data.startswith("faq:q:"):
        try:
            idx = int(data.split(":", 2)[2])
        except (ValueError, IndexError):
            idx = -1
        if 0 <= idx < len(items):
            item = items[idx]
            await _edit_or_send(
                query, context,
                f"{item.get('question', '')}\n\n{item.get('answer', '')}",
                reply_markup=_faq_answer_keyboard(CONFIG),
            )
        else:
            await _edit_or_send(query, context, "Вопрос не найден.")
        return
    await _edit_or_send(query, context, "Раздел FAQ.")


async def _handle_lead(update: Update, context: ContextTypes.DEFAULT_TYPE, data: str) -> None:
    query = update.callback_query
    if not _is_admin(update):
        await query.answer("Нет доступа", show_alert=True)
        return
    parts = data.split(":")
    if len(parts) != 3:
        await query.answer("Некорректная кнопка", show_alert=True)
        return
    action, uid = parts[1], parts[2]
    applications = load_applications()
    record = next(
        (r for r in reversed(applications)
         if str(r.get("user_info", {}).get("id", "")) == uid),
        None,
    )

    if action == "contact":
        await query.answer()
        if not record:
            await context.bot.send_message(
                chat_id=update.effective_chat.id,
                text="Заявка не найдена.",
            )
            return
        answers = record.get("answers", {})
        user_info = record.get("user_info", {})
        username = str(user_info.get("username") or "").strip()
        lines = [
            "Контакт клиента:",
            f"Имя: {answers.get('name', '-')}",
            f"Телефон: {answers.get('phone', '-')}",
            f"Telegram: @{username}" if username else "Telegram: username не указан",
        ]
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="\n".join(lines),
        )
        return

    if action == "accept":
        await query.answer("Заявка принята")
        if record is not None and not record.get("accepted"):
            record["accepted"] = True
            record["accepted_at"] = now_str()
            try:
                write_applications(applications)
            except OSError:
                logger.exception("Не удалось сохранить статус заявки")
        msg = query.message
        if msg:
            text = msg.text or ""
            if "Принята" not in text:
                try:
                    await msg.edit_text(text + "\n\n✅ Принята", reply_markup=None)
                except Exception:
                    logger.exception("Не удалось обновить карточку заявки")
        return

    await query.answer("Неизвестное действие", show_alert=True)


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    data = query.data or ""

    if data.startswith("faq:"):
        await _handle_faq(update, context, data)
        return
    if data.startswith("lead:"):
        await _handle_lead(update, context, data)
        return

    user_id = query.from_user.id if query.from_user else 0
    if _rate_limited(user_id):
        await query.answer("Слишком много действий. Подождите минуту.", show_alert=True)
        return

    if data == "app:start":
        await query.answer()
        await _begin_flow(update, context, query)
        return

    step = context.user_data.get("step")

    if data.startswith("consent:"):
        if step != STEP_CONSENT:
            await query.answer("Сессия устарела. Нажмите /start.", show_alert=True)
            return
        await query.answer()
        if data == "consent:yes":
            context.user_data["consent"] = True
            context.user_data["step"] = STEP_NAME
            await _edit_or_send(query, context, CONFIG["questions"]["name"])
        else:
            context.user_data.clear()
            await _edit_or_send(
                query, context,
                "Хорошо, данные не сохраняю. Если надумаете — напишите /start",
            )
        return

    if data.startswith("svc:"):
        if step != STEP_SERVICE:
            await query.answer("Сессия устарела. Нажмите /start.", show_alert=True)
            return
        await query.answer()
        key = data.split(":", 1)[1]
        service = next((s for s in CONFIG["services"] if str(s.get("key")) == key), None)
        if not service:
            await _edit_or_send(
                query, context,
                "Вариант недоступен. Нажмите /start, чтобы начать заново.",
            )
            return
        context.user_data["service_key"] = service["key"]
        context.user_data["service_label"] = service.get("label", key)
        context.user_data["step"] = STEP_BUDGET
        await _edit_or_send(
            query, context, CONFIG["questions"]["budget"],
            reply_markup=_budget_keyboard(CONFIG),
        )
        return

    if data.startswith("bud:"):
        if step != STEP_BUDGET:
            await query.answer("Сессия устарела. Нажмите /start.", show_alert=True)
            return
        await query.answer()
        key = data.split(":", 1)[1]
        budget = next((b for b in CONFIG["budgets"] if str(b.get("key")) == key), None)
        if not budget:
            await _edit_or_send(
                query, context,
                "Вариант недоступен. Нажмите /start, чтобы начать заново.",
            )
            return
        context.user_data["budget_key"] = budget["key"]
        context.user_data["budget_label"] = budget.get("label", key)
        context.user_data["step"] = STEP_COMMENT
        await _edit_or_send(query, context, CONFIG["questions"]["comment"])
        return

    if data.startswith("conf:"):
        if step != STEP_CONFIRM:
            await query.answer("Сессия устарела. Нажмите /start.", show_alert=True)
            return
        await query.answer()
        if data == "conf:no":
            context.user_data.clear()
            await _edit_or_send(query, context, CONFIG["messages"]["cancel"])
            return
        if not context.user_data.get("consent"):
            context.user_data.clear()
            await _edit_or_send(
                query, context,
                "Нужно согласие на обработку персональных данных. Начните заново через /start",
            )
            return
        answers = {
            "name": context.user_data.get("name", "-"),
            "phone": context.user_data.get("phone", "-"),
            "service_label": context.user_data.get("service_label", "-"),
            "budget_label": context.user_data.get("budget_label", "-"),
            "comment": context.user_data.get("comment") or "",
        }
        user_info = context.user_data.get("user_info") or _user_info(query.from_user)
        record = {
            "timestamp": now_str(),
            "user_info": user_info,
            "answers": answers,
        }
        saved = True
        try:
            save_application(record)
        except Exception:
            saved = False
            logger.exception("Не удалось сохранить заявку")

        card = build_card(CONFIG, answers, user_info)
        admin_raw = os.getenv("ADMIN_CHAT_ID", "").strip()
        admin_sent = False
        try:
            admin_id = int(admin_raw)
            await context.bot.send_message(
                chat_id=admin_id,
                text=card,
                reply_markup=_admin_keyboard(user_info),
            )
            admin_sent = True
        except Exception:
            logger.exception("Не удалось отправить заявку администратору")

        context.user_data.clear()
        if saved or admin_sent:
            await _edit_or_send(query, context, CONFIG["messages"]["received"])
        else:
            await _edit_or_send(
                query, context,
                "Не удалось отправить заявку. Попробуйте позже или напишите /start.",
            )
        return

    await query.answer()


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.error("Ошибка обработки обновления", exc_info=context.error)


def _demo_ask(prompt: str, required: bool = True) -> str:
    for _ in range(3):
        try:
            value = input(prompt).strip()
        except EOFError:
            print("\nВвод прерван.")
            sys.exit(1)
        if value or not required:
            return value
        print("Поле не может быть пустым.")
    print("Слишком много пустых попыток.")
    sys.exit(1)


def _demo_choose(options: List[Dict[str, str]], prompt: str) -> Dict[str, str]:
    print(prompt)
    for idx, option in enumerate(options, start=1):
        print(f"  {idx}. {option['label']}")
    for _ in range(3):
        raw = _demo_ask("Выберите номер: ")
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            return options[int(raw) - 1]
        print("Неверный номер.")
    print("Не удалось выбрать вариант.")
    sys.exit(1)


def run_demo(config: Dict[str, Any]) -> None:
    print("Демо-режим: диалог без подключения к Telegram.")
    consent_text = str(config.get("consent_text", ""))
    privacy_url = str(config.get("privacy_url", "")).strip()
    if privacy_url:
        consent_text = f"{consent_text}\n\nПолитика конфиденциальности: {privacy_url}"
    print(f"\n{consent_text}")
    print(
        f"[{config.get('consent_button_yes', 'Согласен')} / "
        f"{config.get('consent_button_no', 'Не согласен')}]"
    )
    answer = _demo_ask("Ваш ответ: ").lower()
    if answer not in {"да", "yes", "y", "д", "согласен"}:
        print("Хорошо, данные не сохраняю. Если надумаете — напишите /start")
        return

    name = _demo_ask(config["questions"]["name"] + " ")
    phone = _demo_ask(config["questions"]["phone"] + " ")
    service = _demo_choose(config["services"], config["questions"]["service"])
    budget = _demo_choose(config["budgets"], config["questions"]["budget"])
    comment = _demo_ask(config["questions"]["comment"] + " ", required=False)
    if comment.lower() in SKIP_MARKERS:
        comment = ""

    answers = {
        "name": name,
        "phone": phone,
        "service_label": service["label"],
        "budget_label": budget["label"],
        "comment": comment,
    }
    user_info = {"id": 0, "name": "demo_user", "username": ""}
    card = build_card(config, answers, user_info)
    confirm = _demo_ask(
        f"{config.get('confirm_prompt', 'Подтвердить отправку заявки?')} (да/нет): "
    ).lower()
    if confirm in {"да", "yes", "y", "д", "подтвердить"}:
        print("\n" + "-" * 40)
        print(card)
        print("-" * 40)
        try:
            save_application({
                "timestamp": now_str(),
                "user_info": user_info,
                "answers": answers,
            })
        except Exception:
            logger.exception("Не удалось сохранить заявку")
            sys.exit(1)
        print(config["messages"]["received"])
        print(f"Заявка сохранена в {APPLICATIONS_PATH}")
    else:
        print(config["messages"]["cancel"])


def main() -> None:
    setup_logging()
    load_env_file(ENV_PATH)

    global CONFIG
    CONFIG = load_config()

    token = os.getenv("TELEGRAM_TOKEN", "").strip()
    admin_raw = os.getenv("ADMIN_CHAT_ID", "").strip()
    token_ok = token.lower() not in DEMO_VALUES
    admin_ok = admin_raw.lower() not in DEMO_VALUES

    if not (token_ok and admin_ok):
        if token_ok and not admin_ok:
            print(
                "Ошибка: TELEGRAM_TOKEN задан, а ADMIN_CHAT_ID не заполнен. "
                "Укажите ID чата администратора в .env."
            )
            sys.exit(1)
        logger.info("Запуск в DEMO-режиме (секреты не заданы)")
        run_demo(CONFIG)
        return

    try:
        admin_id = int(admin_raw)
        if admin_id == 0:
            raise ValueError
    except ValueError:
        print("Ошибка: ADMIN_CHAT_ID должен быть целым числом (ID чата администратора).")
        sys.exit(1)

    application = ApplicationBuilder().token(token).build()
    application.add_handler(CommandHandler("start", cmd_start))
    application.add_handler(CommandHandler("cancel", cmd_cancel))
    application.add_handler(CommandHandler("help", cmd_help))
    application.add_handler(CommandHandler("status", cmd_status))
    application.add_handler(CommandHandler("faq", cmd_faq))
    application.add_handler(CommandHandler("export", cmd_export))
    application.add_handler(CommandHandler("log", cmd_log))
    application.add_handler(CommandHandler("delete", cmd_delete))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text)
    )
    application.add_handler(CallbackQueryHandler(handle_callback))
    application.add_error_handler(error_handler)

    logger.info(
        "Бот v%s запущен (polling). ADMIN_CHAT_ID=%s",
        BOT_VERSION,
        _mask_id(admin_raw),
    )

    asyncio.set_event_loop(asyncio.new_event_loop())
    application.run_polling(close_loop=False)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.info("Остановлено пользователем.")
    except Exception:
        logger.exception("Критическая ошибка при запуске бота")
        sys.exit(1)
