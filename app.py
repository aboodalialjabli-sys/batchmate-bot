import os
import time
import html
import hmac
import sqlite3
import logging

from contextlib import contextmanager
from datetime import datetime, timezone

from flask import Flask, jsonify, request, abort
import telebot
from telebot import types


# =========================================================
# 1. إعدادات رفيق الدفعة
# =========================================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS_RAW = os.getenv("ADMIN_IDS", "").strip()
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip()

RENDER_URL = os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")

ADMIN_IDS = {
    int(x.strip())
    for x in ADMIN_IDS_RAW.split(",")
    if x.strip().isdigit()
}

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN غير موجود في Render")

if not WEBHOOK_SECRET:
    raise RuntimeError("WEBHOOK_SECRET غير موجود في Render")

if not RENDER_URL:
    hostname = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip()
    if hostname:
        RENDER_URL = "https://" + hostname

if not RENDER_URL:
    raise RuntimeError("تعذر العثور على رابط Render")

if not (1 <= len(WEBHOOK_SECRET) <= 256):
    raise RuntimeError("WEBHOOK_SECRET يجب أن يكون بين 1 و256 حرفًا")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "batchmate.db")

MAX_FILE_MB = 50

WEBHOOK_URL = RENDER_URL + "/webhook"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)

logger = logging.getLogger("batchmate")

bot = telebot.TeleBot(
    BOT_TOKEN,
    parse_mode="HTML",
    threaded=True,
    num_threads=8
)

app = Flask(__name__)

admin_upload_state = {}
admin_broadcast_state = {}


# =========================================================
# 2. المواد والمستويات
# =========================================================

LEVELS = {
    "level1": {
        "name": "المستوى الأول",
        "subjects": [
            "الرياضيات (2)",
            "برمجة الحاسوب (2)",
            "الاحتمالات والإحصاء",
            "مقدمة في الأمن السيبراني",
            "التصميم المنطقي الرقمي",
            "مهارات اللغة العربية (2)",
            "مهارات اللغة الإنجليزية (2)",
        ],
    }
}

CATEGORIES = [
    "المحاضرات",
    "الملخصات",
    "الاختبارات",
    "المراجع والكتب",
    "الجداول"
]


def utc_now():
    return datetime.now(timezone.utc).isoformat(
        timespec="seconds"
    )


def safe_html(value):
    return html.escape(str(value or ""))


def is_admin(user_id):
    return user_id in ADMIN_IDS


# =========================================================
# 3. قاعدة البيانات
# =========================================================

@contextmanager
def db():
    conn = sqlite3.connect(
        DB_PATH,
        timeout=30,
        check_same_thread=False
    )

    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")

    try:
        yield conn
    finally:
        conn.close()


def init_db():
    with db() as conn:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                first_name TEXT,
                username TEXT,
                joined_at TEXT NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                level_key TEXT NOT NULL,
                subject TEXT NOT NULL,
                category TEXT NOT NULL,
                file_id TEXT NOT NULL,
                file_name TEXT NOT NULL,
                added_by INTEGER NOT NULL,
                added_at TEXT NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS announcements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                admin_id INTEGER NOT NULL,
                message TEXT NOT NULL,
                sent_at TEXT NOT NULL
            )
        """)

        conn.commit()

    logger.info("Database initialized successfully")


def register_user(user):
    with db() as conn:

        conn.execute("""
            INSERT INTO users (
                user_id,
                first_name,
                username,
                joined_at
            )
            VALUES (?, ?, ?, ?)

            ON CONFLICT(user_id) DO UPDATE SET
                first_name=excluded.first_name,
                username=excluded.username
        """, (
            user.id,
            user.first_name or "",
            user.username or "",
            utc_now()
        ))

        conn.commit()


# =========================================================
# 4. القوائم الرئيسية
# =========================================================

def back_button(callback="home"):
    markup = types.InlineKeyboardMarkup()

    markup.add(
        types.InlineKeyboardButton(
            "⬅️ رجوع",
            callback_data=callback
        )
    )

    return markup


def main_menu(chat_id):
    markup = types.InlineKeyboardMarkup(row_width=2)

    markup.add(
        types.InlineKeyboardButton(
            "📚 المواد الدراسية",
            callback_data="levels"
        ),
        types.InlineKeyboardButton(
            "📢 الإعلانات",
            callback_data="announcements"
        )
    )

    markup.add(
        types.InlineKeyboardButton(
            "ℹ️ عن البوت",
            callback_data="about"
        ),
        types.InlineKeyboardButton(
            "🛠 لوحة المسؤولين",
            callback_data="admin"
        ) if is_admin(chat_id) else types.InlineKeyboardButton(
            "📖 طريقة الاستخدام",
            callback_data="help"
        )
    )

    bot.send_message(
        chat_id,
        "🎓 <b>مرحبًا بك في رفيق الدفعة</b>\n\n"
        "منصتك الجامعية لمواد ومحاضرات وملخصات "
        "تخصص الأمن السيبراني.\n\n"
        "اختر الخدمة التي تريدها من الأزرار بالأسفل.\n\n"
        "👨‍💻 <b>المطوّر والمؤسس:</b>\n"
        "أحمد خالد الجبلي",
        reply_markup=markup
    )


def send_levels(chat_id):
    markup = types.InlineKeyboardMarkup(row_width=1)

    for key, level in LEVELS.items():
        markup.add(
            types.InlineKeyboardButton(
                "🎓 " + level["name"],
                callback_data=f"level:{key}"
            )
        )

    markup.add(
        types.InlineKeyboardButton(
            "🏠 القائمة الرئيسية",
            callback_data="home"
        )
    )

    bot.send_message(
        chat_id,
        "اختر مستواك الدراسي:",
        reply_markup=markup
    )


def send_subjects(chat_id, level_key):
    level = LEVELS.get(level_key)

    if not level:
        bot.send_message(
            chat_id,
            "هذا المستوى غير متاح حاليًا.",
            reply_markup=back_button("levels")
        )
        return

    markup = types.InlineKeyboardMarkup(row_width=1)

    for index, subject in enumerate(level["subjects"]):
        markup.add(
            types.InlineKeyboardButton(
                "📘 " + subject,
                callback_data=f"subject:{level_key}:{index}"
            )
        )

    markup.add(
        types.InlineKeyboardButton(
            "⬅️ المستويات",
            callback_data="levels"
        )
    )

    bot.send_message(
        chat_id,
        f"مواد {level['name']}:",
        reply_markup=markup
    )


def send_categories(chat_id, level_key, subject_index):
    level = LEVELS.get(level_key)

    if not level:
        return

    if subject_index < 0 or subject_index >= len(level["subjects"]):
        return

    subject = level["subjects"][subject_index]

    markup = types.InlineKeyboardMarkup(row_width=2)

    for index, category in enumerate(CATEGORIES):
        markup.add(
            types.InlineKeyboardButton(
                category,
                callback_data=(
                    f"category:{level_key}:{index}:{subject_index}"
                )
            )
        )

    markup.add(
        types.InlineKeyboardButton(
            "⬅️ المواد",
            callback_data=f"level:{level_key}"
        )
    )

    bot.send_message(
        chat_id,
        f"📘 <b>{safe_html(subject)}</b>\n\n"
        "اختر نوع المحتوى:",
        reply_markup=markup
    )


# =========================================================
# 5. إرسال الملفات
# =========================================================

def send_files(chat_id, level_key, subject_index, category_index):

    level = LEVELS.get(level_key)

    if not level:
        return

    if subject_index < 0 or subject_index >= len(level["subjects"]):
        return

    if category_index < 0 or category_index >= len(CATEGORIES):
        return

    subject = level["subjects"][subject_index]
    category = CATEGORIES[category_index]

    with db() as conn:
        rows = conn.execute("""
            SELECT id, file_id, file_name
            FROM files
            WHERE level_key=?
            AND subject=?
            AND category=?
            ORDER BY id DESC
            LIMIT 30
        """, (
            level_key,
            subject,
            category
        )).fetchall()

    if not rows:
        bot.send_message(
            chat_id,
            f"لا توجد ملفات في قسم {category} لهذه المادة حاليًا.",
            reply_markup=back_button(
                f"subject:{level_key}:{subject_index}"
            )
        )
        return

    bot.send_message(
        chat_id,
        f"📂 ملفات {category} — {safe_html(subject)}"
    )

    for row in rows:
        try:
            bot.send_document(
                chat_id,
                row["file_id"],
                caption=f"📄 <b>{safe_html(row['file_name'])}</b>"
            )

        except Exception:
            logger.exception(
                "Failed to send file ID %s",
                row["id"]
            )

            bot.send_message(
                chat_id,
                "تعذر إرسال أحد الملفات. حاول لاحقًا."
            )


# =========================================================
# 6. لوحة المسؤولين
# =========================================================

def admin_menu(chat_id):

    if not is_admin(chat_id):
        bot.send_message(
            chat_id,
            "هذه القائمة للمسؤولين فقط."
        )
        return

    markup = types.InlineKeyboardMarkup(row_width=2)

    markup.add(
        types.InlineKeyboardButton(
            "➕ إضافة ملف",
            callback_data="admin:add"
        ),
        types.InlineKeyboardButton(
            "🗑 حذف ملف",
            callback_data="admin:delete"
        )
    )

    markup.add(
        types.InlineKeyboardButton(
            "📢 إرسال إعلان",
            callback_data="admin:broadcast"
        ),
        types.InlineKeyboardButton(
            "📊 الإحصائيات",
            callback_data="admin:stats"
        )
    )

    markup.add(
        types.InlineKeyboardButton(
            "🏠 القائمة الرئيسية",
            callback_data="home"
        )
    )

    bot.send_message(
        chat_id,
        "🛠 <b>لوحة إدارة رفيق الدفعة</b>\n"
        "اختر العملية:",
        reply_markup=markup
    )


def admin_choose_level(chat_id, action):

    markup = types.InlineKeyboardMarkup(row_width=1)

    for key, level in LEVELS.items():
        markup.add(
            types.InlineKeyboardButton(
                level["name"],
                callback_data=f"admin:{action}:level:{key}"
            )
        )

    markup.add(
        types.InlineKeyboardButton(
            "⬅️ لوحة المسؤولين",
            callback_data="admin"
        )
    )

    bot.send_message(
        chat_id,
        "اختر المستوى:",
        reply_markup=markup
    )


def admin_choose_subject(chat_id, action, level_key):

    level = LEVELS.get(level_key)

    if not level:
        return

    markup = types.InlineKeyboardMarkup(row_width=1)

    for index, subject in enumerate(level["subjects"]):
        markup.add(
            types.InlineKeyboardButton(
                subject,
                callback_data=(
                    f"admin:{action}:subject:{level_key}:{index}"
                )
            )
        )

    markup.add(
        types.InlineKeyboardButton(
            "⬅️ رجوع",
            callback_data=f"admin:{action}"
        )
    )

    bot.send_message(
        chat_id,
        "اختر المادة:",
        reply_markup=markup
    )


def admin_choose_category(chat_id, level_key, subject_index):

    level = LEVELS.get(level_key)

    if not level:
        return

    if subject_index < 0 or subject_index >= len(level["subjects"]):
        return

    subject = level["subjects"][subject_index]

    markup = types.InlineKeyboardMarkup(row_width=1)

    for index, category in enumerate(CATEGORIES):
        markup.add(
            types.InlineKeyboardButton(
                category,
                callback_data=(
                    f"admin:add:category:{level_key}:"
                    f"{subject_index}:{index}"
                )
            )
        )

    markup.add(
        types.InlineKeyboardButton(
            "⬅️ رجوع",
            callback_data=f"admin:add:level:{level_key}"
        )
    )

    bot.send_message(
        chat_id,
        f"اختر القسم للمادة: <b>{safe_html(subject)}</b>",
        reply_markup=markup
    )


# =========================================================
# 7. أوامر المستخدم
# =========================================================

@bot.message_handler(commands=["start"])
def start(message):
    register_user(message.from_user)
    main_menu(message.chat.id)


@bot.message_handler(commands=["admin"])
def admin_command(message):
    admin_menu(message.chat.id)


@bot.message_handler(commands=["cancel"])
def cancel(message):

    uid = message.from_user.id

    admin_upload_state.pop(uid, None)
    admin_broadcast_state.pop(uid, None)

    bot.reply_to(
        message,
        "تم إلغاء العملية."
    )


# =========================================================
# 8. معالجة الأزرار
# =========================================================

@bot.callback_query_handler(func=lambda call: True)
def callbacks(call):

    uid = call.from_user.id
    data = call.data or ""
    chat_id = call.message.chat.id if call.message else uid

    try:
        bot.answer_callback_query(call.id)

        parts = data.split(":")

        if data == "home":
            main_menu(chat_id)

        elif data == "levels":
            send_levels(chat_id)

        elif parts[0] == "level" and len(parts) == 2:
            send_subjects(chat_id, parts[1])

        elif parts[0] == "subject" and len(parts) == 3:
            level_key = parts[1]
            subject_index = int(parts[2])

            send_categories(
                chat_id,
                level_key,
                subject_index
            )

        elif parts[0] == "category" and len(parts) == 4:
            level_key = parts[1]
            category_index = int(parts[2])
            subject_index = int(parts[3])

            send_files(
                chat_id,
                level_key,
                subject_index,
                category_index
            )

        elif data == "about":
            bot.send_message(
                chat_id,
                "🎓 <b>رفيق الدفعة</b>\n"
                "مساعدك للوصول إلى المحتوى الدراسي.\n\n"
                "👨‍💻 المطوّر والمؤسس:\n"
                "<b>أحمد خالد الجبلي</b>",
                reply_markup=back_button()
            )

        elif data == "help":
            bot.send_message(
                chat_id,
                "اختر المواد الدراسية، ثم المادة، "
                "ثم نوع المحتوى.",
                reply_markup=back_button()
            )

        elif data == "announcements":

            with db() as conn:
                rows = conn.execute("""
                    SELECT message, sent_at
                    FROM announcements
                    ORDER BY id DESC
                    LIMIT 5
                """).fetchall()

            if not rows:
                bot.send_message(
                    chat_id,
                    "لا توجد إعلانات حاليًا.",
                    reply_markup=back_button()
                )

            else:
                for row in rows:
                    bot.send_message(
                        chat_id,
                        "📢 <b>إعلان</b>\n"
                        + safe_html(row["message"])
                    )

        elif data == "admin":
            admin_menu(chat_id)

        elif data == "admin:add":
            if is_admin(uid):
                admin_choose_level(uid, "add")

        elif data == "admin:delete":
            if is_admin(uid):
                admin_choose_level(uid, "delete")

        elif data.startswith("admin:add:level:"):
            if is_admin(uid) and len(parts) == 4:
                level_key = parts[3]

                admin_choose_subject(
                    uid,
                    "add",
                    level_key
                )

        elif data.startswith("admin:add:subject:"):
            if is_admin(uid) and len(parts) == 5:
                level_key = parts[3]
                subject_index = int(parts[4])

                admin_choose_category(
                    uid,
                    level_key,
                    subject_index
                )

        elif data.startswith("admin:add:category:"):
            if is_admin(uid) and len(parts) == 6:
                level_key = parts[3]
                subject_index = int(parts[4])
                category_index = int(parts[5])

                level = LEVELS.get(level_key)

                if not level:
                    return

                if not (0 <= subject_index < len(level["subjects"])):
                    return

                if not (0 <= category_index < len(CATEGORIES)):
                    return

                admin_upload_state[uid] = {
                    "level_key": level_key,
                    "subject": level["subjects"][subject_index],
                    "category": CATEGORIES[category_index]
                }

                bot.send_message(
                    uid,
                    "📤 أرسل الآن ملف PDF أو مستند.\n"
                    "يمكنك إلغاء العملية بإرسال /cancel."
                )

        elif data.startswith("admin:delete:level:"):
            if is_admin(uid) and len(parts) == 4:
                level_key = parts[3]

                admin_choose_subject(
                    uid,
                    "delete",
                    level_key
                )

        elif data.startswith("admin:delete:subject:"):
            if is_admin(uid) and len(parts) == 5:
                level_key = parts[3]
                subject_index = int(parts[4])

                level = LEVELS.get(level_key)

                if not level:
                    return

                if not (0 <= subject_index < len(level["subjects"])):
                    return

                subject = level["subjects"][subject_index]

                with db() as conn:
                    rows = conn.execute("""
                        SELECT id, file_name, category
                        FROM files
                        WHERE level_key=? AND subject=?
                        ORDER BY id DESC
                        LIMIT 30
                    """, (
                        level_key,
                        subject
                    )).fetchall()

                if not rows:
                    bot.send_message(
                        uid,
                        "لا توجد ملفات لهذه المادة.",
                        reply_markup=back_button("admin")
                    )

                else:
                    markup = types.InlineKeyboardMarkup(row_width=1)

                    for row in rows:
                        label = (
                            f"#{row['id']} "
                            f"{row['category']} — "
                            f"{row['file_name'][:25]}"
                        )

                        markup.add(
                            types.InlineKeyboardButton(
                                label,
                                callback_data=(
                                    f"admin:delete:file:{row['id']}"
                                )
                            )
                        )

                    markup.add(
                        types.InlineKeyboardButton(
                            "⬅️ لوحة المسؤولين",
                            callback_data="admin"
                        )
                    )

                    bot.send_message(
                        uid,
                        "اختر الملف الذي تريد حذفه:",
                        reply_markup=markup
                    )

        elif data.startswith("admin:delete:file:"):
            if is_admin(uid) and len(parts) == 4:
                file_id = int(parts[3])

                with db() as conn:
                    conn.execute(
                        "DELETE FROM files WHERE id=?",
                        (file_id,)
                    )
                    conn.commit()

                bot.send_message(
                    uid,
                    "✅ تم حذف سجل الملف من البوت.",
                    reply_markup=back_button("admin")
                )

        elif data == "admin:broadcast":
            if is_admin(uid):
                admin_broadcast_state[uid] = True

                bot.send_message(
                    uid,
                    "اكتب نص الإعلان الذي تريد إرساله لجميع الطلاب.\n"
                    "للإلغاء أرسل /cancel."
                )

        elif data == "admin:stats":
            if is_admin(uid):

                with db() as conn:
                    users_count = conn.execute(
                        "SELECT COUNT(*) FROM users"
                    ).fetchone()[0]

                    files_count = conn.execute(
                        "SELECT COUNT(*) FROM files"
                    ).fetchone()[0]

                    announcements_count = conn.execute(
                        "SELECT COUNT(*) FROM announcements"
                    ).fetchone()[0]

                bot.send_message(
                    uid,
                    "📊 <b>إحصائيات البوت</b>\n"
                    f"👥 عدد الطلاب المسجلين: <b>{users_count}</b>\n"
                    f"📁 عدد الملفات: <b>{files_count}</b>\n"
                    f"📢 عدد الإعلانات: <b>{announcements_count}</b>",
                    reply_markup=back_button("admin")
                )

        else:
            bot.send_message(
                chat_id,
                "لم أفهم هذا الاختيار. أرسل /start."
            )

    except Exception:
        logger.exception("Callback error: %s", data)

        try:
            bot.send_message(
                chat_id,
                "حدث خطأ غير متوقع. حاول مرة أخرى أو أرسل /start."
            )
        except Exception:
            logger.exception("Failed to send callback error message")


# =========================================================
# 9. استقبال الملفات من المسؤولين
# =========================================================

@bot.message_handler(content_types=["document"])
def receive_document(message):

    uid = message.from_user.id
    state = admin_upload_state.get(uid)

    if not state or not is_admin(uid):
        return

    doc = message.document
    size_mb = (doc.file_size or 0) / (1024 * 1024)

    if size_mb > MAX_FILE_MB:
        bot.reply_to(
            message,
            f"حجم الملف أكبر من الحد المسموح "
            f"({MAX_FILE_MB} ميجابايت)."
        )
        return

    file_name = doc.file_name or "ملف بدون اسم"

    with db() as conn:
        conn.execute("""
            INSERT INTO files (
                level_key,
                subject,
                category,
                file_id,
                file_name,
                added_by,
                added_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            state["level_key"],
            state["subject"],
            state["category"],
            doc.file_id,
            file_name,
            uid,
            utc_now()
        ))

        conn.commit()

    admin_upload_state.pop(uid, None)

    bot.reply_to(
        message,
        "✅ تمت إضافة الملف بنجاح.\n"
        f"📄 {safe_html(file_name)}\n"
        f"📚 {safe_html(state['subject'])}\n"
        f"📂 {safe_html(state['category'])}"
    )


# =========================================================
# 10. استقبال الإعلانات النصية
# =========================================================

@bot.message_handler(
    content_types=["text"],
    func=lambda message: True
)
def receive_text(message):

    uid = message.from_user.id

    if not admin_broadcast_state.get(uid) or not is_admin(uid):
        return

    announcement_text = (message.text or "").strip()

    if not announcement_text:
        bot.reply_to(
            message,
            "اكتب نص الإعلان أولًا."
        )
        return

    admin_broadcast_state.pop(uid, None)

    with db() as conn:
        users = conn.execute(
            "SELECT user_id FROM users"
        ).fetchall()

        conn.execute("""
            INSERT INTO announcements (
                admin_id,
                message,
                sent_at
            )
            VALUES (?, ?, ?)
        """, (
            uid,
            announcement_text,
            utc_now()
        ))

        conn.commit()

    sent = 0
    failed = 0

    for row in users:
        try:
            bot.send_message(
                row["user_id"],
                "📢 <b>إعلان جديد من إدارة رفيق الدفعة</b>\n\n"
                + safe_html(announcement_text)
            )

            sent += 1
            time.sleep(0.04)

        except Exception:
            failed += 1

            logger.exception(
                "Announcement failed for user %s",
                row["user_id"]
            )

    bot.reply_to(
        message,
        "✅ انتهى إرسال الإعلان.\n"
        f"وصل إلى: {sent}\n"
        f"تعذر الإرسال إلى: {failed}"
    )


# =========================================================
# 11. استقبال تحديثات Telegram عبر Webhook
# =========================================================

@app.post("/webhook")
def telegram_webhook():

    received_secret = request.headers.get(
        "X-Telegram-Bot-Api-Secret-Token",
        ""
    )

    if not hmac.compare_digest(
        received_secret,
        WEBHOOK_SECRET
    ):
        abort(403)

    update_data = request.get_json(silent=True)

    if not update_data:
        return jsonify({"ok": False, "error": "Invalid JSON"}), 400

    try:
        update = types.Update.de_json(update_data)
        bot.process_new_updates([update])

        return jsonify({"ok": True}), 200

    except Exception:
        logger.exception("Webhook update processing failed")
        return jsonify({"ok": False}), 500


# =========================================================
# 12. صفحات فحص Render
# =========================================================

@app.get("/")
def home():
    return "BatchMate is running with Webhook", 200


@app.get("/health")
def health():
    return jsonify({
        "status": "ok",
        "service": "batchmate-bot",
        "telegram_mode": "webhook"
    }), 200


# =========================================================
# 13. إعداد Webhook على Telegram
# =========================================================

def setup_webhook():

    logger.info("Checking Telegram connection...")

    bot_info = bot.get_me()

    logger.info(
        "Telegram connected successfully. Bot username: @%s",
        bot_info.username
    )

    logger.info("Setting Telegram webhook: %s", WEBHOOK_URL)

    result = bot.set_webhook(
        url=WEBHOOK_URL,
        secret_token=WEBHOOK_SECRET,
        allowed_updates=[
            "message",
            "callback_query"
        ],
        drop_pending_updates=False
    )

    if not result:
        raise RuntimeError("Telegram rejected the webhook setup")

    webhook_info = bot.get_webhook_info()

    logger.info(
        "Webhook configured. URL: %s",
        webhook_info.url
    )


# =========================================================
# 14. التشغيل الرئيسي
# =========================================================

if __name__ == "__main__":

    logger.info("BatchMate application starting...")

    init_db()

    setup_webhook()

    port = int(os.getenv("PORT", "10000"))

    logger.info(
        "Starting Flask server on port %s",
        port
    )

    app.run(
        host="0.0.0.0",
        port=port,
        threaded=True,
        use_reloader=False
      )
