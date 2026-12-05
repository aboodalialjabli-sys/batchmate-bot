
import os
import sqlite3
import threading
import logging
from contextlib import contextmanager
from datetime import datetime
from flask import Flask, jsonify
import telebot
from telebot import types

# =========================================================
# رفيق الدفعة | BatchMate
# =========================================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS_RAW = os.getenv("ADMIN_IDS", "").strip()

ADMIN_IDS = {
    int(x.strip()) for x in ADMIN_IDS_RAW.split(",")
    if x.strip().isdigit()
}

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN غير موجود في Render")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "batchmate.db")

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

# المستويات والمواد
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

MAX_FILE_MB = 50

admin_upload_state = {}
admin_broadcast_state = {}


@contextmanager
def db():
    conn = sqlite3.connect(
        DB_PATH,
        timeout=20,
        check_same_thread=False
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=20000")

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


def is_admin(user_id):
    return user_id in ADMIN_IDS


def register_user(user):
    with db() as conn:
        conn.execute("""
            INSERT INTO users (
                user_id, first_name, username, joined_at
            )
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                first_name=excluded.first_name,
                username=excluded.username
        """, (
            user.id,
            user.first_name or "",
            user.username or "",
            datetime.utcnow().isoformat(timespec="seconds")
        ))

        conn.commit()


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


def send_categories(chat_id, level_key, subject):
    markup = types.InlineKeyboardMarkup(row_width=2)

    for index, category in enumerate(CATEGORIES):
        markup.add(
            types.InlineKeyboardButton(
                category,
                callback_data=f"category:{level_key}:{index}:{subject}"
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
        f"📘 <b>{subject}</b>\n\nاختر نوع المحتوى:",
        reply_markup=markup
    )


def send_files(chat_id, level_key, subject, category):
    with db() as conn:
        rows = conn.execute("""
            SELECT id, file_id, file_name
            FROM files
            WHERE level_key=? AND subject=? AND category=?
            ORDER BY id DESC
            LIMIT 30
        """, (level_key, subject, category)).fetchall()

    if not rows:
        subject_index = LEVELS[level_key]["subjects"].index(subject)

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
        f"📂 ملفات {category} — {subject}"
    )

    for row in rows:
        try:
            bot.send_document(
                chat_id,
                row["file_id"],
                caption=f"📄 <b>{row['file_name']}</b>"
            )
        except Exception:
            logger.exception(
                "تعذر إرسال الملف رقم %s",
                row["id"]
            )
            bot.send_message(
                chat_id,
                f"تعذر إرسال الملف: {row['file_name']}"
            )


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
        "🛠 <b>لوحة إدارة رفيق الدفعة</b>\nاختر العملية:",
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
    markup = types.InlineKeyboardMarkup(row_width=1)

    for index, subject in enumerate(LEVELS[level_key]["subjects"]):
        markup.add(
            types.InlineKeyboardButton(
                subject,
                callback_data=f"admin:{action}:subject:{level_key}:{index}"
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
    subject = LEVELS[level_key]["subjects"][subject_index]

    markup = types.InlineKeyboardMarkup(row_width=1)

    for index, category in enumerate(CATEGORIES):
        markup.add(
            types.InlineKeyboardButton(
                category,
                callback_data=f"admin:add:category:{level_key}:{subject_index}:{index}"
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
        f"اختر القسم للمادة: <b>{subject}</b>",
        reply_markup=markup
    )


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


@bot.callback_query_handler(func=lambda call: True)
def callbacks(call):
    uid = call.from_user.id
    data = call.data or ""

    try:
        bot.answer_callback_query(call.id)

        if data == "home":
            main_menu(call.message.chat.id)

        elif data == "levels":
            send_levels(call.message.chat.id)

        elif data.startswith("level:"):
            _, level_key = data.split(":", 1)
            send_subjects(call.message.chat.id, level_key)

        elif data.startswith("subject:"):
            _, level_key, index = data.split(":", 2)
            subject = LEVELS[level_key]["subjects"][int(index)]
            send_categories(
                call.message.chat.id,
                level_key,
                subject
            )

        elif data.startswith("category:"):
            _, level_key, cat_index, subject = data.split(":", 3)

            send_files(
                call.message.chat.id,
                level_key,
                subject,
                CATEGORIES[int(cat_index)]
            )

        elif data == "about":
            bot.send_message(
                call.message.chat.id,
                "🎓 <b>رفيق الدفعة</b>\n"
                "مساعدك للوصول إلى المحتوى الدراسي.\n\n"
                "👨‍💻 المطوّر والمؤسس:\n"
                "<b>أحمد خالد الجبلي</b>",
                reply_markup=back_button()
            )

        elif data == "help":
            bot.send_message(
                call.message.chat.id,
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
                    call.message.chat.id,
                    "لا توجد إعلانات حاليًا.",
                    reply_markup=back_button()
                )
            else:
                for row in rows:
                    bot.send_message(
                        call.message.chat.id,
                        f"📢 <b>إعلان</b>\n{row['message']}"
                    )

        elif data == "admin":
            admin_menu(call.message.chat.id)

        elif data == "admin:add":
            if is_admin(uid):
                admin_choose_level(uid, "add")

        elif data.startswith("admin:add:level:"):
            if is_admin(uid):
                level_key = data.split(":")[-1]
                admin_choose_subject(uid, "add", level_key)

        elif data.startswith("admin:add:subject:"):
            if is_admin(uid):
                _, _, _, level_key, index = data.split(":")
                admin_choose_category(
                    uid,
                    level_key,
                    int(index)
                )

        elif data.startswith("admin:add:category:"):
            if is_admin(uid):
                _, _, _, level_key, subject_index, cat_index = data.split(":")

                subject = LEVELS[level_key]["subjects"][int(subject_index)]
                category = CATEGORIES[int(cat_index)]

                admin_upload_state[uid] = {
                    "level_key": level_key,
                    "subject": subject,
                    "category": category
                }

                bot.send_message(
                    uid,
                    f"📤 أرسل الآن ملف PDF أو مستند للمادة "
                    f"<b>{subject}</b> ضمن قسم <b>{category}</b>.\n"
                    "يمكنك إلغاء العملية بإرسال /cancel."
                )

        elif data == "admin:delete":
            if is_admin(uid):
                admin_choose_level(uid, "delete")

        elif data.startswith("admin:delete:level:"):
            if is_admin(uid):
                level_key = data.split(":")[-1]
                admin_choose_subject(uid, "delete", level_key)

        elif data.startswith("admin:delete:subject:"):
            if is_admin(uid):
                _, _, _, level_key, index = data.split(":")

                subject = LEVELS[level_key]["subjects"][int(index)]

                with db() as conn:
                    rows = conn.execute("""
                        SELECT id, file_name, category
                        FROM files
                        WHERE level_key=? AND subject=?
                        ORDER BY id DESC
                        LIMIT 30
                    """, (level_key, subject)).fetchall()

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
                            f"#{row['id']} {row['category']} — "
                            f"{row['file_name'][:35]}"
                        )

                        markup.add(
                            types.InlineKeyboardButton(
                                label,
                                callback_data=f"admin:delete:file:{row['id']}"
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
            if is_admin(uid):
                file_id = int(data.split(":")[-1])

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
                call.message.chat.id,
                "لم أفهم هذا الاختيار. أرسل /start."
            )

    except Exception:
        logger.exception(
            "خطأ في معالجة الزر: %s",
            data
        )

        try:
            bot.send_message(
                call.message.chat.id,
                "حدث خطأ غير متوقع. حاول مرة أخرى أو أرسل /start."
            )
        except Exception:
            pass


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
                level_key, subject, category,
                file_id, file_name, added_by, added_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            state["level_key"],
            state["subject"],
            state["category"],
            doc.file_id,
            file_name,
            uid,
            datetime.utcnow().isoformat(timespec="seconds")
        ))

        conn.commit()

    admin_upload_state.pop(uid, None)

    bot.reply_to(
        message,
        "✅ تمت إضافة الملف بنجاح.\n"
        f"📄 {file_name}\n"
        f"📚 {state['subject']}\n"
        f"📂 {state['category']}"
    )


@bot.message_handler(content_types=["text"], func=lambda m: True)
def receive_text(message):
    uid = message.from_user.id

    if admin_broadcast_state.get(uid) and is_admin(uid):
        text = (message.text or "").strip()

        if not text:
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
                    admin_id, message, sent_at
                )
                VALUES (?, ?, ?)
            """, (
                uid,
                text,
                datetime.utcnow().isoformat(timespec="seconds")
            ))

            conn.commit()

        sent = 0
        failed = 0

        for row in users:
            try:
                bot.send_message(
                    row["user_id"],
                    "📢 <b>إعلان جديد من إدارة رفيق الدفعة</b>\n\n"
                    + text
                )
                sent += 1
            except Exception:
                failed += 1

        bot.reply_to(
            message,
            "✅ انتهى إرسال الإعلان.\n"
            f"وصل إلى: {sent}\n"
            f"تعذر الإرسال إلى: {failed}"
        )


@app.get("/")
def home():
    return "BatchMate is running", 200


@app.get("/health")
def health():
    return jsonify({
        "status": "ok",
        "service": "batchmate-bot"
    }), 200


def run_web():
    port = int(os.getenv("PORT", "10000"))

    app.run(
        host="0.0.0.0",
        port=port,
        threaded=True,
        use_reloader=False
    )


if __name__ == "__main__":
    init_db()

    threading.Thread(
        target=run_web,
        daemon=True
    ).start()

    logger.info("BatchMate bot starting...")

    bot.infinity_polling(
        timeout=20,
        long_polling_timeout=20,
        skip_pending=True,
        allowed_updates=["message", "callback_query"]
    )
