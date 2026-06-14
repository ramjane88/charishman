import os
import logging
from dotenv import load_dotenv
from groq import Groq
from telegram import Update
from telegram.ext import Application, MessageHandler, CommandHandler, filters, ContextTypes

load_dotenv('/data/data/com.termux/files/home/charishman/.env')

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

groq_client = Groq(api_key=GROQ_API_KEY)
logging.basicConfig(level=logging.WARNING)

async def ask_groq(prompt, model="llama-3.3-70b-versatile"):
    r = groq_client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=1024
    )
    return r.choices[0].message.content

async def smart_route(prompt):
    p = prompt.lower()
    code_keywords = ["code", "debug", "python", "sap", "error", "write", "function", "script", "fix", "build"]
    if any(x in p for x in code_keywords):
        return await ask_groq(prompt, "llama-3.3-70b-versatile"), "qwen-coder"
    return await ask_groq(prompt, "llama-3.3-70b-versatile"), "llama"

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message.text
    await update.message.reply_text("⟳ Thinking...")
    reply, model = await smart_route(msg)
    await update.message.reply_text(f"{reply}\n\n— via {model}")

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "⬡ Charishman Agent v2\n\nLlama: general chat\nQwen-Coder: code, SAP, debug\n\nSend any message."
    )

app = Application.builder().token(TELEGRAM_TOKEN).build()
app.add_handler(CommandHandler("start", start))
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
print("Charishman Agent v2 live.")
app.run_polling(drop_pending_updates=True)
