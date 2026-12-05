
import os
import sqlite3
import threading
from flask import Flask
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

# ==============================
# إعدادات البوت
# ==============================

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_IDS = [
    int(x.strip())
    for x in os.getenv("ADMIN_IDS", "").split(",")
    if x.strip().isdigit()
]

if not TOKEN:
    raise RuntimeError("يرجى إضافة BOT_TOKEN في إعدادات الاستضافة")

bot = telebot.TeleBot(TOKEN)
app = Flask(__name__)

DB_NAME = "batchmate.db"

SUBJECTS = [
    "الرياضيات (2)",
    "برمجة الحاسوب (2)",
    "الاحتمالات والإحصاء",
    "مقدمة في الأمن السيبراني",
    "التصميم المنطقي الرقمي",
    "مهارات اللغة العربية (2)",
    "مهارات اللغة الإنجليزية (2)"
]

KINDS = ["المحاضرات", "الملخصات", "الاختبارات", "المراجع والكتب", "الجداول"]

# حالة إضافة الملفات للمسؤولين
user_states = {}

# ==============================
# قاعدة البيانات
# ==============================

def db():
    return sqlite3.connect(DB_NAME)

def init_db():
    with db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                subject TEXT NOT NULL,
                kind TEXT NOT NULL,
                file_id TEXT NOT NULL,
                file_name TEXT NOT NULL,
                added_by INTEGER
            )
        """)

init_db()

# ==============================
# القوائم
# ==============================

def main_menu():
    kb = InlineKeyboardMarkup(row_width=2)
    buttons = [
        InlineKeyboardButton("📚 المحاضرات", callback_data="kind|0"),
        InlineKeyboardButton("📝 الملخصات", callback_data="kind|1"),
        InlineKeyboardButton("📋 الاختبارات", callback_data="kind|2"),
        InlineKeyboardButton("📖 المراجع والكتب", callback_data="kind|3"),
        InlineKeyboardButton("📅 الجداول", callback_data="kind|4"),
    ]
    kb.add(*buttons)
    kb.add(InlineKeyboardButton("📢 إعلانات الدفعة", callback_data="announcements"))
    return kb

def subjects_menu(kind_index):
    kb = InlineKeyboardMarkup(row_width=1)
    for i, subject in enumerate(SUBJECTS):
        kb.add(InlineKeyboardButton(
            subject, callback_data=f"subject|{kind_index}|{i}"
        ))
    kb.add(InlineKeyboardButton("🔙 القائمة الرئيسية", callback_data="home"))
    return kb

def is_admin(user_id):
    return user_id in ADMIN_IDS

def admin_menu():
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(InlineKeyboardButton("➕ إضافة ملف جديد", callback_data="admin_add"))
    kb.add(InlineKeyboardButton("🗂️ عدد الملفات", callback_data="admin_count"))
    kb.add(InlineKeyboardButton("📢 إرسال إعلان", callback_data="admin_announce"))
    kb.add(InlineKeyboardButton("🔙 القائمة الرئيسية", callback_data="home"))
    return kb

# ==============================
# بدء البوت
# ==============================

@bot.message_handler(commands=["start"])
def start(message):
    user_states.pop(message.from_user.id, None)

    text = (
        "🎓 أهلاً بك في رفيق الدفعة\n\n"
        "مساعدك الدراسي لطلاب الأمن السيبراني.\n\n"
        "اختر القسم الذي تريد الوصول إليه:"
    )

    bot.send_message(
        message.chat.id,
        text,
        reply_markup=main_menu()
    )

# ==============================
# لوحة الإدارة
# ==============================

@bot.message_handler(commands=["admin"])
def admin(message):
    if not is_admin(message.from_user.id):
        bot.reply_to(message, "عذراً، هذه اللوحة للمسؤولين فقط.")
        return

    bot.send_message(
        message.chat.id,
        "⚙️ لوحة إدارة رفيق الدفعة",
        reply_markup=admin_menu()
    )

# ==============================
# التعامل مع الأزرار
# ==============================

@bot.callback_query_handler(func=lambda call: True)
def callbacks(call):
    user_id = call.from_user.id
    data = call.data

    if data == "home":
        user_states.pop(user_id, None)
        bot.edit_message_text(
            "🎓 القائمة الرئيسية\nاختر القسم:",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=main_menu()
        )

    elif data.startswith("kind|"):
        index = int(data.split("|")[1])
        bot.edit_message_text(
            f"اختر المادة في قسم {KINDS[index]}:",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=subjects_menu(index)
        )

    elif data.startswith("subject|"):
        _, kind_index, subject_index = data.split("|")
        kind = KINDS[int(kind_index)]
        subject = SUBJECTS[int(subject_index)]

        with db() as con:
            rows = con.execute(
                "SELECT id, file_name FROM files WHERE kind=? AND subject=? ORDER BY id DESC",
                (kind, subject)
            ).fetchall()

        if not rows:
            bot.answer_callback_query(call.id, "لا توجد ملفات مضافة لهذه المادة حالياً.")
            return

        kb = InlineKeyboardMarkup(row_width=1)
        for file_id, file_name in rows:
            kb.add(InlineKeyboardButton(
                "📄 " + file_name[:45],
                callback_data=f"file|{file_id}"
            ))

        kb.add(InlineKeyboardButton("🔙 العودة", callback_data=f"kind|{int(kind_index)}"))

        bot.edit_message_text(
            f"📚 {subject}\n\nالملفات المتوفرة في قسم {kind}:",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=kb
        )

    elif data.startswith("file|"):
        file_number = int(data.split("|")[1])

        with db() as con:
            row = con.execute(
                "SELECT file_id, file_name FROM files WHERE id=?",
                (file_number,)
            ).fetchone()

        if row:
            bot.send_document(
                call.message.chat.id,
                row[0],
                caption="📚 " + row[1]
            )
        else:
            bot.answer_callback_query(call.id, "الملف غير موجود.")

    elif data == "admin_add":
        if not is_admin(user_id):
            return

        kb = InlineKeyboardMarkup(row_width=1)
        for i, kind in enumerate(KINDS):
            kb.add(InlineKeyboardButton(kind, callback_data=f"addkind|{i}"))

        bot.send_message(
            call.message.chat.id,
            "اختر نوع الملف الذي تريد إضافته:",
            reply_markup=kb
        )

    elif data.startswith("addkind|"):
        if not is_admin(user_id):
            return

        index = int(data.split("|")[1])
        user_states[user_id] = {
            "step": "upload",
            "kind": KINDS[index]
        }

        kb = InlineKeyboardMarkup(row_width=1)
        for i, subject in enumerate(SUBJECTS):
            kb.add(InlineKeyboardButton(
                subject, callback_data=f"addsubject|{i}"
            ))

        bot.send_message(
            call.message.chat.id,
            f"اختر المادة لإضافة ملف في قسم {KINDS[index]}:",
            reply_markup=kb
        )

    elif data.startswith("addsubject|"):
        if not is_admin(user_id):
            return

        state = user_states.get(user_id)
        if not state or state.get("step") != "upload":
            return

        index = int(data.split("|")[1])
        state["subject"] = SUBJECTS[index]
        state["step"] = "waiting_file"

        bot.send_message(
            call.message.chat.id,
            "📎 أرسل الآن ملف المحاضرة أو الملخص بصيغة PDF أو مستند."
        )

    elif data == "admin_count":
        if not is_admin(user_id):
            return

        with db() as con:
            count = con.execute("SELECT COUNT(*) FROM files").fetchone()[0]

        bot.send_message(
            call.message.chat.id,
            f"📊 عدد الملفات الموجودة في البوت: {count}"
        )

    elif data == "admin_announce":
        if not is_admin(user_id):
            return

        user_states[user_id] = {"step": "announcement"}
        bot.send_message(call.message.chat.id, "✍️ أرسل نص الإعلان الآن.")

    elif data == "announcements":
        bot.send_message(
            call.message.chat.id,
            "📢 لا توجد إعلانات جديدة حالياً."
        )

    bot.answer_callback_query(call.id)

# ==============================
# استقبال الملفات من المسؤولين
# ==============================

@bot.message_handler(content_types=["document"])
def receive_document(message):
    user_id = message.from_user.id
    state = user_states.get(user_id)

    if not is_admin(user_id) or not state:
        return

    if state.get("step") != "waiting_file":
        return

    document = message.document

    if document.file_size > 50 * 1024 * 1024:
        bot.reply_to(message, "حجم الملف أكبر من الحد المسموح (50 ميجابايت).")
        return

    file_name = document.file_name or "ملف بدون اسم"

    with db() as con:
        con.execute(
            """INSERT INTO files
            (subject, kind, file_id, file_name, added_by)
            VALUES (?, ?, ?, ?, ?)""",
            (
                state["subject"],
                state["kind"],
                document.file_id,
                file_name,
                user_id
            )
        )

    user_states.pop(user_id, None)

    bot.reply_to(
        message,
        "✅ تمت إضافة الملف بنجاح!\n\n"
        f"📚 المادة: {state['subject']}\n"
        f"📂 القسم: {state['kind']}\n"
        f"📄 الملف: {file_name}"
    )

# ==============================
# إرسال الإعلانات
# ==============================

@bot.message_handler(
    func=lambda m: user_states.get(m.from_user.id, {}).get("step") == "announcement"
)
def send_announcement(message):
    if not is_admin(message.from_user.id):
        return

    user_states.pop(message.from_user.id, None)

    bot.reply_to(
        message,
        "تم استلام الإعلان. سيتم تفعيل الإرسال الجماعي بعد تجهيز نظام تسجيل الطلاب."
    )

# ==============================
# صفحة فحص الاستضافة
# ==============================

@app.route("/")
def home():
    return "BatchMate Bot is running!"

@app.route("/health")
def health():
    return {"status": "ok"}

# ==============================
# تشغيل البوت
# ==============================

def run_web():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

if __name__ == "__main__":
    threading.Thread(target=run_web, daemon=True).start()
    print("BatchMate Bot started")
    bot.infinity_polling(
        timeout=30,
        long_polling_timeout=30,
        skip_pending=True
    )
