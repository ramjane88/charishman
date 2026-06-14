import os, logging, shutil
from dotenv import load_dotenv
from groq import Groq
from docx import Document
from pypdf import PdfReader
import httpx
from telegram import Update
from telegram.ext import Application, MessageHandler, CommandHandler, filters, ContextTypes

load_dotenv('/data/data/com.termux/files/home/charishman/.env')
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
ADZUNA_ID = os.getenv("ADZUNA_APP_ID")
ADZUNA_KEY = os.getenv("ADZUNA_APP_KEY")
BASE = "/data/data/com.termux/files/home/charishman"
RESUME_DOCX = f"{BASE}/master_resume.docx"
RESUME_PDF = f"{BASE}/master_resume.pdf"
TAILORED = f"{BASE}/tailored_resume.docx"

groq_client = Groq(api_key=GROQ_API_KEY)
logging.basicConfig(level=logging.WARNING)
last_jobs = {}

def read_resume_text():
    if os.path.exists(RESUME_DOCX):
        return "\n".join(p.text for p in Document(RESUME_DOCX).paragraphs if p.text.strip())
    if os.path.exists(RESUME_PDF):
        return "\n".join(pg.extract_text() or "" for pg in PdfReader(RESUME_PDF).pages)
    return None

async def ask_groq(prompt, mx=2048):
    r = groq_client.chat.completions.create(model="llama-3.3-70b-versatile",
        messages=[{"role": "user", "content": prompt}], max_tokens=mx)
    return r.choices[0].message.content

async def auto(update, context):
    role = " ".join(context.args) if context.args else "SAP CPI"
    await update.message.reply_text(f"Fetching jobs (last 3 weeks): {role}...")
    try:
        async with httpx.AsyncClient() as c:
            r = await c.get("https://api.adzuna.com/v1/api/jobs/in/search/1",
                params={"app_id": ADZUNA_ID, "app_key": ADZUNA_KEY, "what": role,
                        "where": "Bangalore", "results_per_page": 8, "max_days_old": 21, "sort_by": "date"}, timeout=20)
            results = r.json().get("results", [])
        if not results:
            await update.message.reply_text("No jobs. Try /jobs for full market."); return
        last_jobs[update.message.chat_id] = results
        msg = f"{len(results)} jobs for {role}:\n\n"
        for i, j in enumerate(results, 1):
            msg += f"{i}. {j.get('title','Role')}\n   {j.get('company',{}).get('display_name','')}\n\n"
        msg += "Send /tailor <number> to tailor your resume + get a full report."
        await update.message.reply_text(msg)
    except Exception as e:
        await update.message.reply_text(f"Error: {e}")

async def edit_in_place(jd, title):
    shutil.copy(RESUME_DOCX, TAILORED)
    doc = Document(TAILORED)
    paras = [p for p in doc.paragraphs if p.text.strip()]
    numbered = "\n".join(f"{i}: {p.text.strip()[:90]}" for i, p in enumerate(paras))
    detect = await ask_groq(f"Numbered resume lines:\n{numbered}\n\nIdentify line numbers of the PROFESSIONAL SUMMARY content (descriptive paragraph) and the SKILLS list lines. Return strictly:\nSUMMARY: <indices>\nSKILLS: <indices>\nLeave blank if absent.", 400)
    def parse(label):
        for line in detect.split("\n"):
            if line.strip().upper().startswith(label):
                out = [int(t) for t in line.split(":",1)[1].replace(" ","").split(",") if t.isdigit()]
                return [n for n in out if 0 <= n < len(paras)]
        return []
    sum_idx, skill_idx = parse("SUMMARY"), parse("SKILLS")
    sc = kc = None
    if sum_idx:
        cur = "\n".join(paras[k].text for k in sum_idx)
        new = await ask_groq(f"Rewrite this summary to target the job. Real experience only, invent nothing, no em-dashes. Same number of lines ({len(sum_idx)}), one per input line.\n\nJOB: {title}\n{jd[:1500]}\n\nSUMMARY:\n{cur}", 1000)
        lines = [l for l in new.split("\n") if l.strip()]
        for n, k in enumerate(sum_idx):
            if n < len(lines) and lines[n].strip() and paras[k].runs:
                old_t = paras[k].text.strip(); paras[k].runs[0].text = lines[n].strip()
                for ex in paras[k].runs[1:]: ex.text = ""
                if not sc: sc = (old_t[:120], lines[n].strip()[:120])
    if skill_idx:
        cur = "\n".join(paras[k].text for k in skill_idx)
        new = await ask_groq(f"Reorder these skills so job-relevant ones lead. Keep all, remove none, no em-dashes. Same number of lines ({len(skill_idx)}).\n\nJOB: {title}\n{jd[:1200]}\n\nSKILLS:\n{cur}", 1200)
        lines = [l for l in new.split("\n") if l.strip()]
        for n, k in enumerate(skill_idx):
            if n < len(lines) and lines[n].strip() and paras[k].runs:
                old_t = paras[k].text.strip(); paras[k].runs[0].text = lines[n].strip()
                for ex in paras[k].runs[1:]: ex.text = ""
                if not kc: kc = (old_t[:120], lines[n].strip()[:120])
    if sum_idx or skill_idx:
        doc.save(TAILORED); return True, sc, kc
    return False, None, None

async def tailor(update, context):
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("Send /tailor <number> from the /auto list."); return
    idx = int(context.args[0]) - 1
    jl = last_jobs.get(update.message.chat_id, [])
    if idx < 0 or idx >= len(jl):
        await update.message.reply_text("Invalid number. Run /auto first."); return
    if not os.path.exists(RESUME_DOCX):
        await update.message.reply_text("In-place editing needs Word (.docx). Attach one."); return
    resume = read_resume_text()
    job = jl[idx]; jd = job.get("description",""); title = job.get("title","Role")
    await update.message.reply_text(f"Tailoring summary + skills for: {title} (format preserved)...")
    try:
        edited, sc, kc = await edit_in_place(jd, title)
    except Exception as e:
        edited, sc, kc = False, None, None
        await update.message.reply_text(f"In-place edit issue: {e}")
    if edited:
        with open(TAILORED, "rb") as f:
            await update.message.reply_document(f, filename="tailored_resume.docx")
        note = "Edited in place, format preserved. Only summary + skills changed.\n\n"
        if sc: note += f"SUMMARY\nWAS: {sc[0]}\nNOW: {sc[1]}\n\n"
        if kc: note += "SKILLS reordered toward the job.\n"
        await update.message.reply_text(note)
    else:
        await update.message.reply_text("Could not confidently find summary/skills, file left unchanged. Use advice below to edit manually.")
    advice = await ask_groq(f"You are a resume coach. Candidate applying to:\nJOB: {title}\n{jd[:1800]}\n\nRESUME:\n{resume[:4500]}\n\nReport with these exact headers:\nMATCH SCORE: <0-100> one line why\n\nMISSING KEYWORDS: keywords not in resume they could honestly add\n\nEMPHASIZE: 2-3 existing projects to highlight\n\nGAPS: real gaps and how to address them\n\nINTERVIEW TALKING POINTS: 3 points from their background\n\nCOVER NOTE OPENER: 2-sentence opener\n\nVERDICT: apply now / tailor more / likely skip, one line why\n\nNo em-dashes. Specific to THIS job. Invent nothing.", 2500)
    link = job.get("redirect_url","")
    full = f"TAILORING REPORT - {title}\n\n{advice}\n\nApply here:\n{link}"
    for s in range(0, len(full), 3800):
        await update.message.reply_text(full[s:s+3800])

async def jobs(update, context):
    role = " ".join(context.args) if context.args else "SAP CPI"
    qp = role.replace(" ", "+")
    await update.message.reply_text(f"Latest {role} jobs (newest first):\n\nLinkedIn:\nhttps://www.linkedin.com/jobs/search/?keywords={qp}&location=Bangalore&f_TPR=r604800&sortBy=DD\n\nNaukri:\nhttps://www.naukri.com/{qp}-jobs-in-bangalore?jobAge=3\n\nIndeed:\nhttps://in.indeed.com/jobs?q={qp}&l=Bangalore&fromage=7&sort=date\n\nFor tailoring use /auto {role}")

async def handle_document(update, context):
    doc = update.message.document; name = doc.file_name.lower()
    if not (name.endswith(".docx") or name.endswith(".pdf")):
        await update.message.reply_text("Send a .docx or .pdf resume."); return
    await update.message.reply_text("Saving your resume...")
    f = await doc.get_file()
    for p in (RESUME_DOCX, RESUME_PDF):
        if os.path.exists(p): os.remove(p)
    target = RESUME_DOCX if name.endswith(".docx") else RESUME_PDF
    await f.download_to_drive(target)
    txt = read_resume_text()
    if not txt:
        await update.message.reply_text("Could not read file."); return
    fmt = "Word - full in-place tailoring" if name.endswith(".docx") else "PDF - advice only (send Word for in-place edit)"
    await update.message.reply_text(f"Resume saved ({len(txt)} chars). {fmt}.\n\n/auto <role> - jobs\n/jobs <role> - market")

async def handle_message(update, context):
    await update.message.reply_text("Thinking...")
    await update.message.reply_text(await ask_groq(update.message.text))

async def start(update, context):
    await update.message.reply_text("Charishman Agent - Resume Coach\n\n1. Attach resume (.docx for full features)\n2. /auto <role> - find jobs\n3. /tailor <number> - edits summary+skills in place (format kept), sends file, plus full report\n4. /jobs <role> - full market\n\n/help")

async def help_cmd(update, context):
    await update.message.reply_text("Attach .docx - save resume\n/auto <role> - jobs\n/tailor <number> - tailor + report\n/jobs <role> - market\n/help")

app = Application.builder().token(TELEGRAM_TOKEN).build()
for h in [("start", start), ("jobs", jobs), ("auto", auto), ("tailor", tailor), ("help", help_cmd)]:
    app.add_handler(CommandHandler(h[0], h[1]))
app.add_handler(MessageHandler(filters.Document.ALL, handle_document))
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
print("Charishman Agent live.")
app.run_polling(drop_pending_updates=True)
