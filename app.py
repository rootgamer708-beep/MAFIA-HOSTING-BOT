import asyncio
import os
import sys
import logging
import subprocess
import re
import importlib.util
import psutil
import sqlite3
import hashlib
import json
import zipfile
import shutil
import html as html_lib
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile
from aiogram.fsm.storage.memory import MemoryStorage
from aiohttp import web
import aiohttp
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

TOKEN = os.getenv('BOT_TOKEN')
OWNER_ID_STR = os.getenv('OWNER_ID')
ADMIN_ID_STR = os.getenv('ADMIN_ID')
YOUR_USERNAME = os.getenv('YOUR_USERNAME')
UPDATE_CHANNEL = os.getenv('UPDATE_CHANNEL')

if not TOKEN:
    logger.error("BOT_TOKEN not found in environment variables!")
    raise ValueError("BOT_TOKEN is required. Please set it in .env file or environment variables.")

if not OWNER_ID_STR or not ADMIN_ID_STR:
    logger.error("OWNER_ID or ADMIN_ID not found in environment variables!")
    raise ValueError("OWNER_ID and ADMIN_ID are required. Please set them in .env file.")

try:
    OWNER_ID = int(OWNER_ID_STR)
    ADMIN_ID = int(ADMIN_ID_STR)
except ValueError:
    logger.error("OWNER_ID or ADMIN_ID must be valid integers!")
    raise

# ▼▼ PUT YOUR LINKS HERE ▼▼
UPDATE_CHANNEL = 'https://t.me/geniushackertools'   # Updates button link
YOUR_USERNAME = '@Hackerwibes9'   # default support username (or set in /admin)
YOUTUBE_CHANNEL = 'https://youtube.com/@geniushacker29'
CHANNEL_USERNAME = '@' + UPDATE_CHANNEL.rstrip('/').split('/')[-1]

BASE_DIR = Path(__file__).parent.absolute()
UPLOAD_BOTS_DIR = BASE_DIR / 'upload_bots'
IROTECH_DIR = BASE_DIR / 'inf'
DATABASE_PATH = IROTECH_DIR / 'bot_data.db'

FREE_USER_LIMIT = float('inf')
SUBSCRIBED_USER_LIMIT = float('inf')
ADMIN_LIMIT = 999
OWNER_LIMIT = float('inf')

UPLOAD_BOTS_DIR.mkdir(parents=True, exist_ok=True)
IROTECH_DIR.mkdir(exist_ok=True)

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())
BOT_START_TIME = datetime.now()

bot_scripts = {}
user_subscriptions = {}
user_files = {}
user_favorites = {}
banned_users = set()
active_users = set()
admin_ids = {ADMIN_ID, OWNER_ID}
bot_locked = False
bot_stats = {'total_uploads': 0, 'total_downloads': 0, 'total_runs': 0}

def migrate_db():
    logger.info("Running database migrations...")
    try:
        conn = sqlite3.connect(DATABASE_PATH)
        c = conn.cursor()
        
        c.execute("PRAGMA table_info(user_files)")
        columns = [row[1] for row in c.fetchall()]
        if 'upload_date' not in columns:
            logger.info("Adding upload_date column to user_files table...")
            c.execute('ALTER TABLE user_files ADD COLUMN upload_date TEXT')
            logger.info("upload_date column added successfully.")
        
        c.execute("PRAGMA table_info(active_users)")
        columns = [row[1] for row in c.fetchall()]
        if 'join_date' not in columns:
            logger.info("Adding join_date column to active_users table...")
            c.execute('ALTER TABLE active_users ADD COLUMN join_date TEXT')
            logger.info("join_date column added successfully.")
        if 'last_active' not in columns:
            logger.info("Adding last_active column to active_users table...")
            c.execute('ALTER TABLE active_users ADD COLUMN last_active TEXT')
            logger.info("last_active column added successfully.")
        
        conn.commit()
        conn.close()
        logger.info("Database migrations completed successfully.")
    except Exception as e:
        logger.error(f"Database migration error: {e}", exc_info=True)

def init_db():
    logger.info(f"Initializing database at: {DATABASE_PATH}")
    try:
        conn = sqlite3.connect(DATABASE_PATH)
        c = conn.cursor()
        c.execute('''CREATE TABLE IF NOT EXISTS subscriptions
                     (user_id INTEGER PRIMARY KEY, expiry TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS user_files
                     (user_id INTEGER, file_name TEXT, file_type TEXT, upload_date TEXT,
                      PRIMARY KEY (user_id, file_name))''')
        c.execute('''CREATE TABLE IF NOT EXISTS active_users
                     (user_id INTEGER PRIMARY KEY, join_date TEXT, last_active TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS admins
                     (user_id INTEGER PRIMARY KEY)''')
        c.execute('''CREATE TABLE IF NOT EXISTS banned_users
                     (user_id INTEGER PRIMARY KEY, banned_date TEXT, reason TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS favorites
                     (user_id INTEGER, file_name TEXT, PRIMARY KEY (user_id, file_name))''')
        c.execute('''CREATE TABLE IF NOT EXISTS bot_stats
                     (stat_name TEXT PRIMARY KEY, stat_value INTEGER)''')
        
        c.execute('INSERT OR IGNORE INTO admins (user_id) VALUES (?)', (OWNER_ID,))
        if ADMIN_ID != OWNER_ID:
            c.execute('INSERT OR IGNORE INTO admins (user_id) VALUES (?)', (ADMIN_ID,))
        
        for stat in ['total_uploads', 'total_downloads', 'total_runs']:
            c.execute('INSERT OR IGNORE INTO bot_stats (stat_name, stat_value) VALUES (?, 0)', (stat,))
        
        conn.commit()
        conn.close()
        logger.info("Database initialized successfully.")
    except Exception as e:
        logger.error(f"Database initialization error: {e}", exc_info=True)

def load_data():
    logger.info("Loading data from database...")
    try:
        conn = sqlite3.connect(DATABASE_PATH)
        c = conn.cursor()
        
        c.execute('SELECT user_id, expiry FROM subscriptions')
        for user_id, expiry in c.fetchall():
            try:
                user_subscriptions[user_id] = {'expiry': datetime.fromisoformat(expiry)}
            except ValueError:
                logger.warning(f"Invalid expiry date for user {user_id}")
        
        c.execute('SELECT user_id, file_name, file_type FROM user_files')
        for user_id, file_name, file_type in c.fetchall():
            if user_id not in user_files:
                user_files[user_id] = []
            user_files[user_id].append((file_name, file_type))
        
        c.execute('SELECT user_id FROM active_users')
        active_users.update(user_id for (user_id,) in c.fetchall())
        
        c.execute('SELECT user_id FROM admins')
        admin_ids.update(user_id for (user_id,) in c.fetchall())
        
        c.execute('SELECT user_id FROM banned_users')
        banned_users.update(user_id for (user_id,) in c.fetchall())
        
        c.execute('SELECT user_id, file_name FROM favorites')
        for user_id, file_name in c.fetchall():
            if user_id not in user_favorites:
                user_favorites[user_id] = []
            user_favorites[user_id].append(file_name)
        
        c.execute('SELECT stat_name, stat_value FROM bot_stats')
        for stat_name, stat_value in c.fetchall():
            bot_stats[stat_name] = stat_value
        
        conn.close()
        logger.info(f"Data loaded: {len(active_users)} users, {len(banned_users)} banned, {len(admin_ids)} admins.")
    except Exception as e:
        logger.error(f"Error loading data: {e}", exc_info=True)

init_db()
migrate_db()
load_data()

# ── AUTO DEPENDENCY INSTALLER ────────────────────────
# Import name → actual pip package name (jab dono alag hote hain)
IMPORT_TO_PIP = {
    'telebot': 'pyTelegramBotAPI',
    'telegram': 'python-telegram-bot',
    'pyrogram': 'pyrogram',
    'tgcrypto': 'TgCrypto',
    'PIL': 'Pillow',
    'cv2': 'opencv-python-headless',
    'bs4': 'beautifulsoup4',
    'yaml': 'PyYAML',
    'dotenv': 'python-dotenv',
    'Crypto': 'pycryptodome',
    'Cryptodome': 'pycryptodomex',
    'jwt': 'PyJWT',
    'dateutil': 'python-dateutil',
    'discord': 'discord.py',
    'yt_dlp': 'yt-dlp',
    'youtube_dl': 'youtube-dl',
    'sklearn': 'scikit-learn',
    'websocket': 'websocket-client',
    'serial': 'pyserial',
}

# Python built-in modules — inhe kabhi install karne ki koshish nahi karni
STDLIB_MODULES = set(sys.stdlib_module_names) if hasattr(sys, 'stdlib_module_names') else {
    'os', 'sys', 'time', 'json', 're', 'math', 'random', 'datetime', 'collections',
    'itertools', 'functools', 'subprocess', 'threading', 'asyncio', 'socket', 'io',
    'sqlite3', 'hashlib', 'base64', 'logging', 'pathlib', 'shutil', 'zipfile',
    'urllib', 'http', 'email', 'csv', 'string', 'copy', 'typing', 'traceback',
    'signal', 'struct', 'queue', 'multiprocessing', 'abc', 'enum', 'uuid', 'glob'
}

def extract_imports(file_path):
    """File ke andar se saare top-level 'import X' / 'from X import Y' nikalta hai"""
    modules = set()
    try:
        content = Path(file_path).read_text(errors='ignore')
        for match in re.finditer(r'^\s*(?:import|from)\s+([a-zA-Z0-9_\.]+)', content, re.MULTILINE):
            top_module = match.group(1).split('.')[0]
            modules.add(top_module)
    except Exception as e:
        logger.error(f"Import extraction error: {e}")
    return modules

def install_missing_dependencies(file_path, timeout=90):
    """Script mein use ho rahi libraries check karke jo missing hain unhe pip se install karta hai.
    Returns: (installed_list, failed_list)"""
    modules = extract_imports(file_path)
    installed, failed = [], []

    for mod in modules:
        if mod in STDLIB_MODULES or mod in ('__future__',):
            continue
        if importlib.util.find_spec(mod) is not None:
            continue  # already installed

        pip_name = IMPORT_TO_PIP.get(mod, mod)
        try:
            result = subprocess.run(
                [sys.executable, '-m', 'pip', 'install', pip_name, '--break-system-packages', '--quiet'],
                capture_output=True, text=True, timeout=timeout
            )
            if result.returncode == 0:
                installed.append(pip_name)
            else:
                failed.append(pip_name)
        except Exception as e:
            logger.error(f"pip install error for {pip_name}: {e}")
            failed.append(pip_name)

    return installed, failed


# ── MENUS, BUILDS, PLANS, PAYMENTS, ADMIN ─────────────
FREE_SLOTS = 1
FREE_RAM_MB = 256
E = html_lib.escape
starting = set()

def q(sql, params=()):
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.execute(sql, params)
        rows = cur.fetchall()
        conn.commit()
        return rows if sql.lstrip().upper().startswith('SELECT') else cur.lastrowid
    finally:
        conn.close()

def one(sql, params=()):
    r = q(sql, params)
    return r[0] if r else None

for _s in (
    'CREATE TABLE IF NOT EXISTS plans(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, days INTEGER, price INTEGER, ram INTEGER, slots INTEGER)',
    'CREATE TABLE IF NOT EXISTS premium(user_id INTEGER PRIMARY KEY, plan TEXT, expiry TEXT, slots INTEGER, ram INTEGER, warned INTEGER DEFAULT 0)',
    'CREATE TABLE IF NOT EXISTS bots(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, name TEXT, path TEXT, kind TEXT, status TEXT, running INTEGER DEFAULT 0)',
    'CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, plan_id INTEGER, status TEXT, created TEXT)',
    'CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)',
):
    q(_s)

if not one('SELECT value FROM settings WHERE key="seeded"'):
    for p in (('Trial', 3, 39, 256, 1), ('Basic', 10, 89, 512, 2), ('Elite', 30, 159, 1024, 5)):
        q('INSERT INTO plans(name,days,price,ram,slots) VALUES(?,?,?,?,?)', p)
    q('INSERT INTO settings VALUES("seeded","1")')

def setting(key, default=''):
    r = one('SELECT value FROM settings WHERE key=?', (key,))
    return r['value'] if r else default

def set_setting(key, value):
    q('INSERT OR REPLACE INTO settings VALUES(?,?)', (key, value))

# All buttons green, Back buttons blue
class ButtonColors(BaseRequestMiddleware):
    async def __call__(self, make_request, bot_, method):
        m = getattr(method, 'reply_markup', None)
        if isinstance(m, InlineKeyboardMarkup):
            method.reply_markup = InlineKeyboardMarkup(inline_keyboard=[[
                b.model_copy(update={'style': 'primary' if 'Back' in b.text else 'success'})
                for b in row] for row in m.inline_keyboard])
        return await make_request(bot_, method)

bot.session.middleware(ButtonColors())

async def ban_guard(handler, event, data):
    u = event.from_user
    if u and u.id not in admin_ids:
        if u.id in banned_users:
            return await event.answer("🚫 You are banned from using this bot.")
        if bot_locked:
            return await event.answer("🔒 The bot is under maintenance. Please try again later.")
    return await handler(event, data)

dp.message.outer_middleware(ban_guard)
dp.callback_query.outer_middleware(ban_guard)

def B(text, data=None, url=None):
    return InlineKeyboardButton(text=text, url=url) if url else InlineKeyboardButton(text=text, callback_data=data)

def KB(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows])

BACK = [B("🔙 Back", "home")]
ABACK = [B("🔙 Back", "adm")]

async def say(target, text, kb=None):
    """Edit the current message for button taps, otherwise send a new one."""
    if isinstance(target, types.CallbackQuery):
        try:
            await target.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        except Exception:
            await target.message.answer(text, reply_markup=kb, parse_mode="HTML")
        await target.answer()
    else:
        await target.answer(text, reply_markup=kb, parse_mode="HTML")

async def notify(uid, text, kb=None):
    try:
        await bot.send_message(uid, text, reply_markup=kb, parse_mode="HTML")
    except Exception as e:
        logger.warning(f"Cannot message {uid}: {e}")

def premium(uid):
    r = one('SELECT * FROM premium WHERE user_id=?', (uid,))
    return r if r and datetime.fromisoformat(r['expiry']) > datetime.now() else None

def slots(uid):
    p = premium(uid)
    return p['slots'] if p else FREE_SLOTS

def bot_count(uid):
    return one("SELECT COUNT(*) n FROM bots WHERE user_id=? AND status!='rejected'", (uid,))['n']

def key_of(b):
    return f"{b['user_id']}_{b['name']}"

def alive(b):
    i = bot_scripts.get(key_of(b))
    return bool(i and i['process'].poll() is None)

# ── PROCESS CONTROL ──
def child_env():
    # Never pass BOT_TOKEN / ADMIN_PASSWORD to hosted bots
    return {k: os.environ[k] for k in ('PATH', 'HOME', 'LANG', 'TMPDIR', 'SYSTEMROOT') if k in os.environ}

async def start_bot(b):
    if b['id'] in starting:
        return False, "This bot is already starting."
    starting.add(b['id'])
    try:
        return await _launch(b)
    except Exception as e:
        logger.error(f"Start failed for bot {b['id']}: {e}")
        return False, "The bot could not be started. Check the code and try again."
    finally:
        starting.discard(b['id'])

async def _launch(b):
    path = Path(b['path'])
    if not path.exists():
        return False, "File not found. Please upload it again."
    if alive(b):
        return False, "This bot is already running."
    if b['status'] != 'approved':
        return False, "This bot is not approved yet."
    if b['kind'] == 'paid' and not premium(b['user_id']):
        return False, "Your plan has expired. Please buy a new plan."
    running = sum(1 for x in q('SELECT * FROM bots WHERE user_id=?', (b['user_id'],)) if alive(x))
    if running >= slots(b['user_id']):
        return False, "All your slots are in use. Stop another bot first."
    log = open(path.parent / 'bot.log', 'w')
    req = path.parent / 'requirements.txt'
    if path.suffix == '.py':
        if req.exists():
            await asyncio.to_thread(subprocess.run, [sys.executable, '-m', 'pip', 'install', '-r', str(req), '--quiet'],
                                    stdout=log, stderr=log, env=child_env(), timeout=300)
        else:
            await asyncio.to_thread(install_missing_dependencies, path)
    cmd = [sys.executable, '-u', str(path)] if path.suffix == '.py' else ['node', str(path)]
    proc = subprocess.Popen(cmd, cwd=str(path.parent), stdout=log, stderr=log, env=child_env())
    bot_scripts[key_of(b)] = {'process': proc, 'file_name': b['name'], 'script_owner_id': b['user_id'],
                              'start_time': datetime.now(), 'type': path.suffix[1:], 'log_file': log,
                              'bot_id': b['id'], 'restarts': 0}
    q('UPDATE bots SET running=1 WHERE id=?', (b['id'],))
    q("UPDATE bot_stats SET stat_value=stat_value+1 WHERE stat_name='total_runs'")
    return True, "Bot started."

def _stop_script(key):
    info = bot_scripts.pop(key, None)
    if not info:
        return False
    q('UPDATE bots SET running=0 WHERE id=?', (info['bot_id'],))
    try:
        parent = psutil.Process(info['process'].pid)
        for p in parent.children(recursive=True) + [parent]:
            p.kill()
    except psutil.Error:
        pass
    info['log_file'].close()
    return True

def delete_bot(b):
    _stop_script(key_of(b))
    q('DELETE FROM bots WHERE id=?', (b['id'],))
    q('DELETE FROM user_files WHERE user_id=? AND file_name=?', (b['user_id'], b['name']))
    user_files[b['user_id']] = [f for f in user_files.get(b['user_id'], []) if f[0] != b['name']]
    shutil.rmtree(UPLOAD_BOTS_DIR / str(b['user_id']) / str(b['id']), ignore_errors=True)

# ── MAIN MENU ──
class S(StatesGroup):
    code = State(); proof = State(); admin = State()

def register_user(uid):
    now = datetime.now().isoformat()
    active_users.add(uid)
    q('INSERT OR IGNORE INTO active_users(user_id,join_date,last_active) VALUES(?,?,?)', (uid, now, now))
    q('UPDATE active_users SET last_active=? WHERE user_id=?', (now, uid))

def profile_block(u):
    p = premium(u.id)
    r = one('SELECT join_date FROM active_users WHERE user_id=?', (u.id,))
    joined = datetime.fromisoformat(r['join_date']).strftime('%d-%m-%Y %H:%M') if r and r['join_date'] else '-'
    plan = f"{E(p['plan'])} (until {datetime.fromisoformat(p['expiry']):%d-%m-%Y %H:%M})" if p else "Free User"
    uname = f"@{u.username}" if u.username else "No username"
    return f"<blockquote>👤 <b>YOUR PROFILE</b>\n🆔 <code>{u.id}</code>\n📛 {uname}\n🏆 {plan}\n📅 Joined: {joined}</blockquote>"

def main_text(u):
    bots = [b for b in q('SELECT * FROM bots WHERE user_id=?', (u.id,)) if b['status'] == 'approved']
    run = sum(alive(b) for b in bots)
    line = "━━━━━━━━━━━━━━━━━━"
    return (f"{line}\n\n👋 Hello, <b>{E(u.full_name)}</b>!\n\n{profile_block(u)}\n\n"
            f"<blockquote>📊 <b>LIVE STATS</b>\n▶️ Running: <b>{run}</b>\n⏹️ Stopped: <b>{len(bots) - run}</b>\n"
            f"💎 Slots: <b>{bot_count(u.id)} / {slots(u.id)}</b></blockquote>\n\n"
            "<blockquote>⚡ <b>WHAT I CAN DO</b>\n🤖 Host your own Telegram bot\n📤 Upload code &amp; deploy instantly\n"
            f"💳 Easy payment via UPI QR\n✅ 24/7 uptime with auto-restart</blockquote>\n\n{line}")

def main_kb():
    return KB([B("🤖 Build Bot", "build"), B("👤 My Profile", "profile")],
              [B("💰 Premium", "premium"), B("📁 My Bots", "mybots")],
              [B("📢 Updates", url=UPDATE_CHANNEL), B("📞 Support", "support")])

@dp.message(Command("start"))
async def cmd_start(m: types.Message, state: FSMContext):
    await state.clear()
    register_user(m.from_user.id)
    await say(m, main_text(m.from_user), main_kb())

@dp.callback_query(F.data == "home")
async def home(c, state: FSMContext):
    await state.clear()
    register_user(c.from_user.id)
    await say(c, main_text(c.from_user), main_kb())

@dp.callback_query(F.data == "profile")
async def profile(c):
    await say(c, profile_block(c.from_user), KB(BACK))

@dp.callback_query(F.data == "support")
async def support(c):
    await say(c, f"📩 Contact support: {E(setting('support', YOUR_USERNAME))}", KB(BACK))

# ── BUILD BOT ──
@dp.callback_query(F.data == "build")
async def build(c, state: FSMContext):
    await state.clear()
    await say(c, "🤖 <b>BUILD BOT</b>\n\n🆓 <b>Free Build</b>: goes live after admin approval.\n"
                 "💎 <b>Paid Build</b>: premium only, goes live automatically.",
              KB([B("🆓 Free Build", "bld:free")], [B("💎 Paid Build", "bld:paid")], BACK))

@dp.callback_query(F.data.startswith("bld:"))
async def build_kind(c, state: FSMContext):
    kind = c.data.split(':')[1]
    if kind == 'paid' and not premium(c.from_user.id):
        return await c.answer("💎 Paid Build needs a premium plan. Open Premium to buy one.", show_alert=True)
    if bot_count(c.from_user.id) >= slots(c.from_user.id):
        return await c.answer("All slots are used. Delete a bot or upgrade your plan.", show_alert=True)
    await state.set_state(S.code)
    await state.update_data(kind=kind)
    await say(c, "📤 <b>Send your bot code now</b>\n\nSend a <code>.py</code>, <code>.js</code> or <code>.zip</code> file (max 20 MB).\n"
                 "For a ZIP, name the start file <code>main.py</code>, <code>bot.py</code>, <code>app.py</code> or <code>index.js</code>.",
              KB([B("🔙 Back", "build")]))

def find_main(folder):
    for n in ('main.py', 'bot.py', 'app.py', 'index.js', 'main.js', 'bot.js'):
        hits = sorted(folder.rglob(n), key=lambda p: len(p.parts))
        if hits:
            return hits[0]
    code = [p for p in folder.rglob('*') if p.suffix in ('.py', '.js')]
    return code[0] if len(code) == 1 else None

@dp.message(S.code, F.document)
async def receive_code(m: types.Message, state: FSMContext):
    uid, doc = m.from_user.id, m.document
    kind = (await state.get_data())['kind']
    fname = re.sub(r'[^A-Za-z0-9._-]', '_', Path(doc.file_name or 'bot.py').name)[-30:]
    ext = Path(fname).suffix.lower()
    if ext not in ('.py', '.js', '.zip') or doc.file_size > 20 * 1024 * 1024:
        return await m.answer("❌ Only .py, .js or .zip files up to 20 MB are supported.")
    if bot_count(uid) >= slots(uid) or (kind == 'paid' and not premium(uid)):
        await state.clear()
        return await say(m, "❌ No free slot or no active plan.", KB(BACK))
    await state.clear()
    bid = q('INSERT INTO bots(user_id,kind,status) VALUES(?,?,?)', (uid, kind, 'approved' if kind == 'paid' else 'pending'))
    folder = UPLOAD_BOTS_DIR / str(uid) / str(bid)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        path = folder / fname
        await bot.download(doc, destination=path)
        if ext == '.zip':
            with zipfile.ZipFile(path) as z:
                if sum(i.file_size for i in z.infolist()) > 100 * 1024 * 1024:
                    raise ValueError("ZIP is too large after extraction.")
                z.extractall(folder)
            path = find_main(folder)
            if not path:
                raise ValueError("No start file found in the ZIP.")
    except Exception as e:
        q('DELETE FROM bots WHERE id=?', (bid,))
        shutil.rmtree(folder, ignore_errors=True)
        return await say(m, f"❌ Upload failed: {E(str(e))}", KB(BACK))
    name = f"{bid}_{fname}"
    q('UPDATE bots SET name=?, path=? WHERE id=?', (name, str(path), bid))
    q('INSERT OR REPLACE INTO user_files VALUES(?,?,?,?)', (uid, name, path.suffix[1:], datetime.now().isoformat()))
    user_files.setdefault(uid, []).append((name, path.suffix[1:]))
    q("UPDATE bot_stats SET stat_value=stat_value+1 WHERE stat_name='total_uploads'")
    b = one('SELECT * FROM bots WHERE id=?', (bid,))
    if kind == 'paid':
        await m.answer("⏳ Deploying your bot...")
        ok, msg = await start_bot(b)
        return await say(m, f"{'✅' if ok else '❌'} {msg}", KB([B("📁 My Bots", "mybots")], BACK))
    for a in admin_ids:
        try:
            await bot.send_document(a, doc.file_id, parse_mode="HTML",
                caption=f"🆓 <b>Free Build request #{bid}</b>\nUser: {E(m.from_user.full_name)} (<code>{uid}</code>)\nFile: {E(fname)}",
                reply_markup=KB([B("✅ Approve", f"bok:{bid}"), B("❌ Reject", f"bno:{bid}")]))
        except Exception as e:
            logger.warning(f"Cannot reach admin {a}: {e}")
    await say(m, "✅ Code received. It will go live after admin approval.", KB(BACK))

@dp.callback_query(F.data.regexp(r"^(bok|bno):\d+$"))
async def build_review(c):
    if c.from_user.id not in admin_ids:
        return await c.answer("Admins only.", show_alert=True)
    act, bid = c.data.split(':')
    b = one("SELECT * FROM bots WHERE id=? AND status='pending'", (int(bid),))
    if not b:
        return await c.answer("This request was already handled.", show_alert=True)
    status = 'approved' if act == 'bok' else 'rejected'
    q('UPDATE bots SET status=? WHERE id=?', (status, b['id']))
    await c.answer(status.title())
    await c.message.edit_caption(caption=f"Build #{b['id']}: {status.upper()}")
    if status == 'rejected':
        await notify(b['user_id'], f"❌ Your bot <b>{E(b['name'])}</b> was rejected by the admin.")
        return delete_bot(b)
    ok, msg = await start_bot(one('SELECT * FROM bots WHERE id=?', (b['id'],)))
    await notify(b['user_id'], f"✅ Your bot <b>{E(b['name'])}</b> was approved.\n{msg}", KB([B("📁 My Bots", "mybots")]))

# ── MY BOTS ──
@dp.callback_query(F.data == "mybots")
async def mybots(c):
    rows = [[B(f"{'▶️' if alive(b) else '⏳' if b['status'] == 'pending' else '⏹️'} {b['name']}", f"bot:{b['id']}")]
            for b in q('SELECT * FROM bots WHERE user_id=?', (c.from_user.id,))]
    await say(c, "📁 <b>MY BOTS</b>" + ("" if rows else "\n\nYou have no bots yet."), KB(*rows, BACK))

@dp.callback_query(F.data.regexp(r"^(bot|run|stop|log|del):\d+$"))
async def bot_action(c):
    act, bid = c.data.split(':')
    b = one('SELECT * FROM bots WHERE id=? AND user_id=?', (int(bid), c.from_user.id))
    if not b:
        return await c.answer("Bot not found.", show_alert=True)
    if act == 'log':
        f = Path(b['path']).parent / 'bot.log'
        text = f.read_text(errors='ignore')[-3000:] if f.exists() else ''
        await c.answer()
        return await c.message.answer(f"<pre>{E(text or 'No output yet.')}</pre>", parse_mode="HTML",
                                      reply_markup=KB([B("🔙 Back", f"bot:{bid}")]))
    if act == 'del':
        delete_bot(b)
        return await mybots(c)
    if act == 'run':
        await c.answer("Starting...")
        ok, msg = await start_bot(b)
        await c.message.answer(f"{'✅' if ok else '❌'} {msg}")
    if act == 'stop':
        _stop_script(key_of(b))
    state = 'Waiting for approval' if b['status'] == 'pending' else 'Running' if alive(b) else 'Stopped'
    toggle = B("⏹️ Stop", f"stop:{bid}") if alive(b) else B("▶️ Start", f"run:{bid}")
    text = f"🤖 <b>{E(b['name'])}</b>\nStatus: {state}\nType: {b['kind'].title()} Build"
    kb = KB([toggle, B("📜 Logs", f"log:{bid}")], [B("🗑️ Delete", f"del:{bid}")], [B("🔙 Back", "mybots")])
    if act == 'run':
        return await c.message.answer(text, reply_markup=kb, parse_mode="HTML")
    await say(c, text, kb)

# ── PREMIUM & PAYMENT ──
MEDALS = ['🥉', '🥈', '🥇']

@dp.callback_query(F.data == "premium")
async def premium_menu(c, state: FSMContext):
    await state.clear()
    plans = q('SELECT * FROM plans ORDER BY price')
    p = premium(c.from_user.id)
    body, rows = [], []
    for i, x in enumerate(plans):
        icon = MEDALS[min(i, 2)]
        body.append(f"{icon} <b>{E(x['name'])}</b> — {x['days']} Days\n₹{x['price']}  |  {x['ram']}MB RAM\n{x['slots']} bot(s) included")
        rows.append([B(f"{icon} Buy {x['name']} — ₹{x['price']}", f"buy:{x['id']}")])
    await say(c, "💰 <b>PREMIUM PLANS</b>\n━━━━━━━━━━━━━━━━━━\n\n"
                 f"<blockquote>Your current plan: {E(p['plan']) if p else 'Free'}\nBot slots: {bot_count(c.from_user.id)} / {slots(c.from_user.id)}</blockquote>\n\n"
                 f"<blockquote>{chr(10).join(chr(10) + t for t in body).strip() or 'No plans available right now.'}</blockquote>",
              KB(*rows, BACK))

@dp.callback_query(F.data.startswith("buy:"))
async def buy(c, state: FSMContext):
    x = one('SELECT * FROM plans WHERE id=?', (int(c.data[4:]),))
    qr = setting('qr')
    if not x or not qr:
        return await c.answer("Payment is not available right now. Please contact support.", show_alert=True)
    await c.answer()
    note = setting('pay_text', 'Scan the QR code, pay the exact amount, then tap Verify Payment.')
    await c.message.answer_photo(qr, parse_mode="HTML",
        caption=f"💳 <b>{E(x['name'])} Plan</b>\nAmount: <b>₹{x['price']}</b> | {x['days']} Days\n\n{E(note)}",
        reply_markup=KB([B("✅ Verify Payment", f"verify:{x['id']}")], [B("❌ Cancel", "cancel")]))

@dp.callback_query(F.data == "cancel")
async def cancel(c, state: FSMContext):
    await state.clear()
    await c.message.delete()
    await c.answer("Cancelled.")

@dp.callback_query(F.data.startswith("verify:"))
async def verify(c, state: FSMContext):
    await state.set_state(S.proof)
    await state.update_data(plan=int(c.data[7:]))
    await c.answer()
    await c.message.answer("📸 Please send your payment screenshot.", reply_markup=KB([B("❌ Cancel", "cancel")]))

@dp.message(S.proof, F.photo)
async def proof(m: types.Message, state: FSMContext):
    x = one('SELECT * FROM plans WHERE id=?', ((await state.get_data())['plan'],))
    await state.clear()
    if not x:
        return await say(m, "❌ This plan is no longer available.", KB(BACK))
    pid = q('INSERT INTO payments(user_id,plan_id,status,created) VALUES(?,?,?,?)',
            (m.from_user.id, x['id'], 'pending', datetime.now().isoformat()))
    for a in admin_ids:
        try:
            await bot.send_photo(a, m.photo[-1].file_id, parse_mode="HTML",
                caption=f"💰 <b>Payment #{pid}</b>\nUser: {E(m.from_user.full_name)} (<code>{m.from_user.id}</code>)\nPlan: {E(x['name'])} | ₹{x['price']} | {x['days']} days",
                reply_markup=KB([B("✅ Approve", f"pok:{pid}"), B("❌ Reject", f"pno:{pid}")]))
        except Exception as e:
            logger.warning(f"Cannot reach admin {a}: {e}")
    await say(m, "⏳ Screenshot sent to the admin. You will be notified after review.", KB(BACK))

async def activate(uid, name, days, slot_count, ram):
    old = premium(uid)
    base = datetime.fromisoformat(old['expiry']) if old else datetime.now()
    expiry = base + timedelta(days=days)
    q('INSERT OR REPLACE INTO premium VALUES(?,?,?,?,?,0)', (uid, name, expiry.isoformat(), slot_count, ram))
    q('INSERT OR REPLACE INTO subscriptions VALUES(?,?)', (uid, expiry.isoformat()))
    user_subscriptions[uid] = {'expiry': expiry}
    rows = [[B(f"▶️ Start {b['name']}", f"run:{b['id']}")]
            for b in q("SELECT * FROM bots WHERE user_id=? AND status='approved'", (uid,)) if not alive(b)]
    await notify(uid, f"🎉 <b>Your {E(name)} plan is active!</b>\nValid until: {expiry:%d-%m-%Y %H:%M}\nSlots: {slot_count}",
                 KB(*rows, [B("🤖 Build Bot", "build")]))

@dp.callback_query(F.data.regexp(r"^(pok|pno):\d+$"))
async def pay_review(c):
    if c.from_user.id not in admin_ids:
        return await c.answer("Admins only.", show_alert=True)
    act, pid = c.data.split(':')
    r = one("SELECT * FROM payments WHERE id=? AND status='pending'", (int(pid),))
    if not r:
        return await c.answer("This payment was already handled.", show_alert=True)
    x = one('SELECT * FROM plans WHERE id=?', (r['plan_id'],))
    if act == 'pok' and not x:
        return await c.answer("Plan was deleted. Use Gift Premium instead.", show_alert=True)
    status = 'approved' if act == 'pok' else 'rejected'
    q('UPDATE payments SET status=? WHERE id=?', (status, r['id']))
    await c.answer(status.title())
    await c.message.edit_caption(caption=f"Payment #{r['id']} from {r['user_id']}: {status.upper()}")
    if act == 'pok':
        await activate(r['user_id'], x['name'], x['days'], x['slots'], x['ram'])
    else:
        await notify(r['user_id'], "❌ <b>Your payment was rejected.</b>\nPlease contact support if you have paid.",
                     KB([B("📞 Support", "support")]))

# ── ADMIN PANEL (only via /admin) ──
ASK = {
    'addplan': "Send: <code>Name | days | price | RAM MB | bot slots</code>\nExample: <code>Pro | 15 | 99 | 512 | 2</code>",
    'qr': "Send the QR code as a photo.",
    'paytext': "Send the text to show below the QR code.",
    'support': "Send the support username, e.g. <code>@yourname</code>",
    'gift': "Send: <code>user_id days [slots] [RAM MB]</code>\nExample: <code>123456789 30 2 512</code>",
    'remove': "Send the user ID whose premium you want to remove.",
    'ban': "Send the user ID to ban.",
    'unban': "Send the user ID to unban.",
    'cast': "Send the message to broadcast to all users.",
}

def admin_kb():
    return KB([B("➕ Add Plan", "a:addplan"), B("🗂 Manage Plans", "a:plans")],
              [B("🖼 Upload QR", "a:qr"), B("📝 Payment Text", "a:paytext")],
              [B("📞 Support Username", "a:support")],
              [B("🎁 Gift Premium", "a:gift"), B("🚫 Remove Premium", "a:remove")],
              [B("🔨 Ban", "a:ban"), B("♻️ Unban", "a:unban")],
              [B("📢 Broadcast", "a:cast"), B("📊 Stats", "a:stats")],
              [B("🔒 Lock / Unlock", "a:lock"), B("💾 Backup", "a:backup")], BACK)

@dp.message(Command("admin"))
async def cmd_admin(m: types.Message, state: FSMContext):
    await state.clear()
    if m.from_user.id in admin_ids:
        await say(m, "👑 <b>ADMIN PANEL</b>", admin_kb())

@dp.callback_query(F.data.regexp(r"^(adm$|a:|delplan:)"))
async def admin_buttons(c, state: FSMContext):
    global bot_locked
    if c.from_user.id not in admin_ids:
        return await c.answer("Admins only.", show_alert=True)
    await state.clear()
    act = c.data.split(':')[-1]
    if c.data.startswith('delplan:'):
        q('DELETE FROM plans WHERE id=?', (int(act),))
        act = 'plans'
    if act == 'plans':
        rows = [[B(f"🗑️ {x['name']} | {x['days']}d | ₹{x['price']}", f"delplan:{x['id']}")] for x in q('SELECT * FROM plans ORDER BY price')]
        return await say(c, "Tap a plan to delete it.", KB(*rows, ABACK))
    if act in ASK:
        await state.set_state(S.admin)
        await state.update_data(act=act)
        return await say(c, ASK[act], KB(ABACK))
    if act == 'lock':
        bot_locked = not bot_locked
        return await c.answer("Bot locked." if bot_locked else "Bot unlocked.", show_alert=True)
    if act == 'stats':
        prem = one('SELECT COUNT(*) n FROM premium')['n']
        return await say(c, f"📊 Users: {len(active_users)}\nPremium: {prem}\nBots: {one('SELECT COUNT(*) n FROM bots')['n']}\n"
                            f"Running: {len(_running_list())}\nBanned: {len(banned_users)}", KB(ABACK))
    if act == 'backup':
        p = IROTECH_DIR / 'backup.db'
        src, dst = sqlite3.connect(DATABASE_PATH), sqlite3.connect(p)
        src.backup(dst); src.close(); dst.close()
        await c.message.answer_document(FSInputFile(p), caption="Database backup")
        p.unlink()
        return await c.answer()
    await say(c, "👑 <b>ADMIN PANEL</b>", admin_kb())

@dp.message(S.admin)
async def admin_input(m: types.Message, state: FSMContext):
    if m.from_user.id not in admin_ids:
        return
    act, text = (await state.get_data())['act'], (m.text or '').strip()
    try:
        if act == 'qr':
            set_setting('qr', m.photo[-1].file_id)
        elif act == 'addplan':
            name, *nums = [s.strip() for s in text.split('|')]
            days, price, ram, sl = map(int, nums)
            assert name and len(name) <= 20 and min(days, price, ram, sl) > 0
            q('INSERT INTO plans(name,days,price,ram,slots) VALUES(?,?,?,?,?)', (name, days, price, ram, sl))
        elif act == 'gift':
            v = [int(n) for n in text.split()]
            uid, days, sl, ram = v + [1, 512][len(v) - 2:]
            assert min(uid, days, sl, ram) > 0
            await activate(uid, 'Gift', days, sl, ram)
        elif act == 'remove':
            assert premium(int(text))
            await expire(int(text), "🚫 Your premium plan was removed by the admin.")
        elif act == 'ban':
            uid = int(text)
            assert uid not in admin_ids
            banned_users.add(uid)
            q('INSERT OR REPLACE INTO banned_users VALUES(?,?,?)', (uid, datetime.now().isoformat(), 'Banned'))
            for b in q('SELECT * FROM bots WHERE user_id=?', (uid,)):
                _stop_script(key_of(b))
        elif act == 'unban':
            banned_users.discard(int(text))
            q('DELETE FROM banned_users WHERE user_id=?', (int(text),))
        elif act == 'cast':
            assert text
            asyncio.create_task(_broadcast(text))
        else:
            assert text
            if act == 'support':
                text = '@' + text.lstrip('@')
            set_setting('pay_text' if act == 'paytext' else act, text)
    except Exception:
        return await m.answer("❌ Invalid input. Please try again.", reply_markup=KB(ABACK))
    await state.clear()
    await say(m, "✅ Done.", admin_kb())

@dp.message(Command("addadmin", "removeadmin"))
async def manage_admins(m: types.Message):
    parts = (m.text or '').split()
    if m.from_user.id != OWNER_ID or len(parts) != 2 or not parts[1].isdigit():
        return
    uid = int(parts[1])
    if parts[0].startswith('/add'):
        admin_ids.add(uid); q('INSERT OR IGNORE INTO admins VALUES(?)', (uid,))
    elif uid != OWNER_ID:
        admin_ids.discard(uid); q('DELETE FROM admins WHERE user_id=?', (uid,))
    await m.answer("✅ Done.")

# ── EXPIRY, AUTO-RESTART, RAM LIMIT ──
async def expire(uid, text):
    q('DELETE FROM premium WHERE user_id=?', (uid,))
    q('DELETE FROM subscriptions WHERE user_id=?', (uid,))
    user_subscriptions.pop(uid, None)
    for b in q('SELECT * FROM bots WHERE user_id=?', (uid,)):
        _stop_script(key_of(b))
    await notify(uid, text, KB([B("💰 Premium", "premium")]))

async def check_plans():
    for p in q('SELECT * FROM premium'):
        left = datetime.fromisoformat(p['expiry']) - datetime.now()
        if left <= timedelta(0):
            await expire(p['user_id'], "⌛ <b>Your plan has expired.</b>\nYour bots have been stopped. Buy a new plan, then tap Start.")
        elif left <= timedelta(days=1) and not p['warned']:
            q('UPDATE premium SET warned=1 WHERE user_id=?', (p['user_id'],))
            await notify(p['user_id'], f"⚠️ <b>Your plan expires soon</b> ({datetime.fromisoformat(p['expiry']):%d-%m-%Y %H:%M}).\nPlease buy a new plan.",
                         KB([B("💰 Premium", "premium")]))

async def watch_bots():
    for key, info in list(bot_scripts.items()):
        uid, proc = info['script_owner_id'], info['process']
        b = one('SELECT * FROM bots WHERE id=?', (info['bot_id'],))
        if proc.poll() is None:
            p = premium(uid)
            try:
                main = psutil.Process(proc.pid)
                used = sum(x.memory_info().rss for x in [main] + main.children(recursive=True)) / 1048576
            except psutil.Error:
                continue
            if used > (p['ram'] if p else FREE_RAM_MB):
                _stop_script(key)
                await notify(uid, f"⚠️ <b>{E(info['file_name'])}</b> was stopped: RAM limit exceeded.")
            continue
        tries = info['restarts']
        bot_scripts.pop(key)
        info['log_file'].close()
        if b and tries < 3 and (await start_bot(b))[0]:
            bot_scripts[key]['restarts'] = tries + 1
        elif b:
            q('UPDATE bots SET running=0 WHERE id=?', (b['id'],))
            await notify(uid, f"⏹️ <b>{E(b['name'])}</b> stopped. Check its logs.")

async def scheduler():
    await check_plans()
    for b in q('SELECT * FROM bots WHERE running=1'):
        await start_bot(b)
    while True:
        try:
            await check_plans()
            await watch_bots()
        except Exception as e:
            logger.error(f"Scheduler error: {e}")
        await asyncio.sleep(30)

# ── WEBSITE: LANDING PAGE + ADMIN PANEL ──────────────
import base64
import hmac
import html as html_lib

ADMIN_PASSWORD = os.getenv('ADMIN_PASSWORD', '')
_BOT_USERNAME = None

def _auth_ok(request):
    if not ADMIN_PASSWORD:
        return False
    h = request.headers.get('Authorization', '')
    if not h.startswith('Basic '):
        return False
    try:
        pwd = base64.b64decode(h[6:]).decode('utf-8').partition(':')[2]
    except Exception:
        return False
    return hmac.compare_digest(pwd.encode(), ADMIN_PASSWORD.encode())

def _deny():
    if not ADMIN_PASSWORD:
        return web.Response(text="Panel is off. Set ADMIN_PASSWORD in the environment.", status=503)
    return web.Response(status=401, headers={'WWW-Authenticate': 'Basic realm="Admin"'}, text="Login required")

def _running_list():
    out = []
    for key, info in list(bot_scripts.items()):
        try:
            if info['process'].poll() is None:
                out.append({'key': key, 'owner': info['script_owner_id'], 'file': info['file_name'],
                            'type': info['type'], 'since': info['start_time'].strftime('%d %b %H:%M')})
        except Exception:
            pass
    return out

def _collect():
    now = datetime.now()
    running = _running_list()
    users = []
    try:
        conn = sqlite3.connect(DATABASE_PATH)
        c = conn.cursor()
        c.execute('SELECT user_id, join_date, last_active FROM active_users ORDER BY COALESCE(last_active, join_date) DESC LIMIT 300')
        for uid, jd, la in c.fetchall():
            users.append({'id': uid, 'joined': (jd or '-')[:16].replace('T', ' '), 'last': (la or '-')[:16].replace('T', ' '),
                          'files': len(user_files.get(uid, [])), 'banned': uid in banned_users, 'admin': uid in admin_ids,
                          'sub': uid in user_subscriptions and user_subscriptions[uid]['expiry'] > now,
                          'running': sum(1 for r in running if r['owner'] == uid)})
        conn.close()
    except Exception as e:
        logger.error(f"Panel user fetch error: {e}")
    extra = {'joins7': [], 'new_today': 0, 'active24': 0}
    try:
        conn = sqlite3.connect(DATABASE_PATH)
        c = conn.cursor()
        d6 = (now - timedelta(days=6)).strftime('%Y-%m-%d')
        c.execute("SELECT substr(join_date,1,10), COUNT(*) FROM active_users WHERE join_date >= ? GROUP BY 1", (d6,))
        cnt = dict(c.fetchall())
        days = [now - timedelta(days=i) for i in range(6, -1, -1)]
        extra['joins7'] = [[x.strftime('%d %b'), cnt.get(x.strftime('%Y-%m-%d'), 0)] for x in days]
        extra['new_today'] = cnt.get(now.strftime('%Y-%m-%d'), 0)
        c.execute("SELECT COUNT(*) FROM active_users WHERE last_active >= ?", ((now - timedelta(hours=24)).isoformat(),))
        extra['active24'] = c.fetchone()[0]
        conn.close()
    except Exception as e:
        logger.error(f"Panel stats error: {e}")
    types = {}
    for fl in user_files.values():
        for f in fl:
            types[f[1]] = types.get(f[1], 0) + 1
    top = sorted(((u, len(fl)) for u, fl in user_files.items()), key=lambda x: -x[1])[:5]
    try:
        ram = round(psutil.Process().memory_info().rss / 1024 / 1024, 1)
    except Exception:
        ram = 0
    up = now - BOT_START_TIME
    return {'total_users': len(active_users), 'banned': len(banned_users), 'admins': len(admin_ids),
            'total_files': sum(len(f) for f in user_files.values()), 'running_now': len(running),
            'uploads': bot_stats.get('total_uploads', 0), 'downloads': bot_stats.get('total_downloads', 0),
            'runs': bot_stats.get('total_runs', 0), 'locked': bot_locked,
            'uptime': f"{up.days}d {up.seconds // 3600}h {(up.seconds % 3600) // 60}m",
            'files_list': [{'owner': u, 'name': f[0], 'type': f[1], 'on': f'{u}_{f[0]}' in bot_scripts and bot_scripts[f'{u}_{f[0]}']['process'].poll() is None} for u, fl in user_files.items() for f in fl][:500], 'ram_mb': ram, 'cpu': psutil.cpu_percent(interval=None), 'running': running, 'users': users, 'types': types, 'top': top, **extra}

def _db(sql, params=()):
    conn = sqlite3.connect(DATABASE_PATH)
    conn.execute(sql, params)
    conn.commit()
    conn.close()

async def _broadcast(text):
    sent = 0
    for uid in list(active_users):
        if uid in banned_users:
            continue
        try:
            await bot.send_message(uid, text)
            sent += 1
        except Exception:
            pass
        await asyncio.sleep(0.06)
    logger.info(f"Broadcast finished: {sent} users")

async def panel_action(request):
    global bot_locked
    if not _auth_ok(request):
        return _deny()
    if request.headers.get('X-Panel') != '1':
        return web.json_response({'ok': False, 'msg': 'Bad request'}, status=400)
    try:
        d = await request.json()
        act = d.get('action')
        uid = int(d['user_id']) if d.get('user_id') not in (None, '') else None
    except Exception:
        return web.json_response({'ok': False, 'msg': 'Invalid data'}, status=400)

    if act in ('ban', 'unban', 'stop_user') and uid is None:
        return web.json_response({'ok': False, 'msg': 'User ID is required'})
    if act == 'ban':
        if uid in admin_ids:
            return web.json_response({'ok': False, 'msg': 'You cannot ban an admin'})
        banned_users.add(uid)
        _db('INSERT OR REPLACE INTO banned_users (user_id, banned_date, reason) VALUES (?, ?, ?)',
            (uid, datetime.now().isoformat(), 'Banned from web panel'))
        for r in _running_list():
            if r['owner'] == uid:
                _stop_script(r['key'])
        return web.json_response({'ok': True, 'msg': f'{uid} banned'})
    if act == 'unban':
        banned_users.discard(uid)
        _db('DELETE FROM banned_users WHERE user_id = ?', (uid,))
        return web.json_response({'ok': True, 'msg': f'{uid} unbanned'})
    if act == 'stop_user':
        n = sum(1 for r in _running_list() if r['owner'] == uid and _stop_script(r['key']))
        return web.json_response({'ok': True, 'msg': f'{n} bot(s) stopped'})
    if act == 'stop_script':
        return web.json_response({'ok': _stop_script(d.get('key')), 'msg': 'Script stopped'})
    if act == 'stop_all':
        n = sum(1 for r in _running_list() if _stop_script(r['key']))
        return web.json_response({'ok': True, 'msg': f'{n} bot(s) stopped'})
    if act == 'lock':
        bot_locked = not bot_locked
        return web.json_response({'ok': True, 'msg': 'Bot LOCKED' if bot_locked else 'Bot UNLOCKED'})
    if act == 'broadcast':
        text = (d.get('text') or '').strip()
        if not text or len(text) > 3500:
            return web.json_response({'ok': False, 'msg': 'Message is empty or too long'})
        asyncio.create_task(_broadcast(text))
        return web.json_response({'ok': True, 'msg': f'Broadcast started for {len(active_users)} users'})
    return web.json_response({'ok': False, 'msg': 'Unknown action'})

async def panel_api(request):
    if not _auth_ok(request):
        return _deny()
    return web.json_response(_collect())

ADMIN_HTML = """<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Genius HostBot - Dashboard</title><style>
*{box-sizing:border-box}body{margin:0;font-family:system-ui,sans-serif;background:#0b0f17;color:#e6edf3;display:flex;min-height:100vh}
#side{width:220px;background:#111826;border-right:1px solid #1f2a3d;padding:16px 10px;position:fixed;top:0;bottom:0;left:0;z-index:20;transition:.2s}
.logo{font-weight:800;font-size:17px;padding:4px 10px 16px}.logo span{color:#58a6ff}
.nav{display:block;width:100%;text-align:left;background:none;border:0;color:#9aa7b5;padding:11px 12px;border-radius:8px;font-size:14px;cursor:pointer;margin-bottom:3px}
.nav:hover{background:#1a2438}.nav.on{background:#1f6feb;color:#fff}
.side-foot{position:absolute;bottom:14px;left:14px;font-size:11px;color:#6b7785}
#main{margin-left:220px;flex:1;padding:18px;min-width:0}
#top{display:none;align-items:center;gap:10px;margin-bottom:12px}
h2{margin:0 0 4px;font-size:20px}.sub{color:#8b949e;font-size:12px;margin-bottom:16px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:10px;margin-bottom:18px}
.card{background:#111826;border:1px solid #1f2a3d;border-radius:12px;padding:14px}.n{font-size:22px;font-weight:700}.l{font-size:12px;color:#8b949e;margin-top:3px}
.box{background:#111826;border:1px solid #1f2a3d;border-radius:12px;padding:14px;margin-bottom:14px}
.wrap{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:13px}th,td{text-align:left;padding:8px;border-bottom:1px solid #1f2a3d;white-space:nowrap}th{color:#8b949e;font-weight:600}
button.a{background:#21262d;color:#e6edf3;border:1px solid #30363d;border-radius:6px;padding:6px 10px;font-size:12px;cursor:pointer}
.r{background:#da3633!important;border-color:#da3633!important}.g{background:#238636!important;border-color:#238636!important}.b{background:#1f6feb!important;border-color:#1f6feb!important}
input,textarea{background:#0b0f17;color:#e6edf3;border:1px solid #30363d;border-radius:8px;padding:9px;font-size:13px;width:100%}
.row{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px}.row input{flex:1;min-width:120px}
.tag{padding:2px 8px;border-radius:20px;font-size:11px}.on{}.t-on{background:#12361f;color:#3fb950}.t-off{background:#2a2f38;color:#8b949e}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:14px}.bars{display:flex;align-items:flex-end;gap:8px;height:130px;margin-top:12px}
.bc{flex:1;text-align:center;display:flex;flex-direction:column;justify-content:flex-end;align-items:center}.bc i{font-style:normal;font-size:11px;color:#9aa7b5}.bc small{font-size:10px;color:#6b7785}
.bar{width:100%;background:linear-gradient(#58a6ff,#1f6feb);border-radius:5px 5px 0 0}.hb{display:flex;align-items:center;gap:8px;margin-top:8px;font-size:12px}.hb span{width:56px;overflow:hidden;text-overflow:ellipsis}
.hb div{flex:1;background:#1a2438;border-radius:4px;height:8px}.hb div div{background:#1f6feb;height:8px}.hb em{font-style:normal;color:#9aa7b5;width:28px;text-align:right}
#toast{position:fixed;bottom:16px;left:50%;transform:translateX(-50%);padding:10px 18px;border-radius:8px;display:none;font-size:13px;z-index:99}
@media(max-width:760px){#side{left:-230px}#side.open{left:0}#main{margin-left:0}#top{display:flex}}
</style></head><body>
<div id="side"><div class="logo">🚀 Genius <span>HostBot</span></div>
<button class="nav on" data-p="over">📊 Overview</button><button class="nav" data-p="bots">🤖 Running Bots</button>
<button class="nav" data-p="files">📁 All Files</button><button class="nav" data-p="users">👥 Users</button>
<button class="nav" data-p="cast">📢 Broadcast</button><button class="nav" data-p="set">⚙️ Settings</button>
<a class="nav" href="/" style="text-decoration:none">🌐 Website</a><div class="side-foot">Developed by Aditya</div></div>
<div id="main"><div id="top"><button class="a b" onclick="$('side').classList.toggle('open')">☰ Menu</button><b>Genius HostBot</b></div>
<h2 id="ttl"></h2><div class="sub" id="st"></div><div id="view"></div></div><div id="toast"></div>
<script>
const $=id=>document.getElementById(id);let D=null,P='over',Q='';
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function toast(m,ok=true){const t=$('toast');t.textContent=m;t.style.background=ok?'#238636':'#da3633';t.style.display='block';setTimeout(()=>t.style.display='none',2600)}
async function act(b){try{const r=await fetch('/admin/action',{method:'POST',headers:{'Content-Type':'application/json','X-Panel':'1'},body:JSON.stringify(b)});const j=await r.json();toast(j.msg||'Done',j.ok);load()}catch(e){toast('Error',false)}}
document.querySelectorAll('button.nav').forEach(b=>b.onclick=()=>{P=b.dataset.p;document.querySelectorAll('button.nav').forEach(x=>x.classList.toggle('on',x==b));$('side').classList.remove('open');render()});
const card=(l,n)=>`<div class="card"><div class="n">${esc(n)}</div><div class="l">${l}</div></div>`;
function bots(){return `<div class="box wrap"><table><tr><th>User</th><th>File</th><th>Type</th><th>Start</th><th></th></tr>`+(D.running.map(r=>`<tr><td>${r.owner}</td><td>${esc(r.file)}</td><td>${esc(r.type)}</td><td>${esc(r.since)}</td><td><button class="a r" onclick='act({action:"stop_script",key:${JSON.stringify(r.key)}})'>Stop</button></td></tr>`).join('')||'<tr><td colspan=5>Koi bot nahi chal raha</td></tr>')+`</table></div>`}
function render(){if(!D)return;const T={over:'Overview',bots:'Running Bots',files:'All Files',users:'Users',cast:'Broadcast',set:'Settings'};$('ttl').textContent=T[P];
$('st').textContent=(D.locked?'🔒 Maintenance mode':'✅ Bot active')+' • uptime '+D.uptime+' • auto-refresh 15s';let h='';
if(P=='over'){const mx=Math.max(1,...D.joins7.map(x=>x[1])),tt=Math.max(1,...Object.values(D.types));
h=`<div class="grid">${card('👥 Total Members',D.total_users)}${card('🆕 New today',D.new_today)}${card('🔥 Active 24h',D.active24)}${card('🟢 Bots running',D.running_now)}${card('📁 Files',D.total_files)}${card('🚫 Banned',D.banned)}${card('👑 Admins',D.admins)}${card('📤 Uploads',D.uploads)}${card('📥 Downloads',D.downloads)}${card('▶️ Script runs',D.runs)}${card('🧠 RAM MB',D.ram_mb)}${card('⚙️ CPU %',D.cpu)}</div>
<div class="two"><div class="box"><b>📈 New members (7 days)</b><div class="bars">${D.joins7.map(x=>`<div class="bc"><i>${x[1]}</i><div class="bar" style="height:${8+x[1]/mx*80}px"></div><small>${x[0]}</small></div>`).join('')}</div></div>
<div class="box"><b>🗂 File types</b>${Object.entries(D.types).map(([k,v])=>`<div class="hb"><span>${esc(k)}</span><div><div style="width:${v/tt*100}%"></div></div><em>${v}</em></div>`).join('')||'<p class="sub">Abhi koi file nahi</p>'}
<b style="display:block;margin-top:14px">🏆 Top users (files)</b>${D.top.map(t=>`<div class="hb"><span>${t[0]}</span><div><div style="width:${t[1]/Math.max(1,D.top[0][1])*100}%"></div></div><em>${t[1]}</em></div>`).join('')||'<p class="sub">-</p>'}</div></div>
<h3>🤖 Abhi chal rahe bots</h3>`+bots()}
if(P=='bots')h=bots();
if(P=='files')h=`<input placeholder="🔍 Search file or user ID..." value="${esc(Q)}" oninput="Q=this.value;render()" style="margin-bottom:10px"><div class="box wrap"><table><tr><th>User</th><th>File</th><th>Type</th><th>Status</th></tr>`+(D.files_list.filter(f=>(f.name+f.owner).toLowerCase().includes(Q.toLowerCase())).map(f=>`<tr><td>${f.owner}</td><td>${esc(f.name)}</td><td>${esc(f.type)}</td><td><span class="tag ${f.on?'t-on':'t-off'}">${f.on?'Running':'Stopped'}</span></td></tr>`).join('')||'<tr><td colspan=4>Koi file nahi</td></tr>')+`</table></div>`;
if(P=='users')h=`<input placeholder="🔍 User ID search..." value="${esc(Q)}" oninput="Q=this.value;render()" style="margin-bottom:10px"><div class="box wrap"><table><tr><th>User ID</th><th>Joined</th><th>Last active</th><th>Files</th><th>Run</th><th>Tags</th><th></th></tr>`+(D.users.filter(u=>String(u.id).includes(Q)).map(u=>`<tr><td>${u.id}</td><td>${esc(u.joined)}</td><td>${esc(u.last)}</td><td>${u.files}</td><td>${u.running}</td><td>${u.banned?'🚫':''}${u.admin?'👑':''}</td><td>${u.banned?`<button class="a g" onclick="act({action:'unban',user_id:${u.id}})">Unban</button>`:`<button class="a r" onclick="act({action:'ban',user_id:${u.id}})">Ban</button>`} <button class="a" onclick="act({action:'stop_user',user_id:${u.id}})">Stop bots</button></td></tr>`).join('')||'<tr><td colspan=7>Koi user nahi</td></tr>')+`</table></div>`;
if(P=='cast')h=`<div class="box"><b>📢 Message all users</b><textarea id="bc" rows="5" placeholder="Write a message..." style="margin:10px 0"></textarea><button class="a b" onclick="cast()">Send to all users</button></div>`;
if(P=='set')h=`<div class="box"><b>Bot control</b><div class="row" style="margin-top:10px"><button class="a b" onclick="act({action:'lock'})">🔒 Lock / Unlock bot</button><button class="a r" onclick="if(confirm('Saare bots stop karein?'))act({action:'stop_all'})">🛑 Stop ALL bots</button></div></div><div class="box"><b>Manual ban / unban</b><div class="row" style="margin-top:10px"><input id="uid" placeholder="User ID" inputmode="numeric"><button class="a r" onclick="m('ban')">Ban</button><button class="a g" onclick="m('unban')">Unban</button></div></div>`;
$('view').innerHTML=h;const i=document.querySelector('#view input[oninput]');if(i&&Q){i.focus();i.setSelectionRange(Q.length,Q.length)}}
function m(a){const u=$('uid').value.trim();if(!u)return toast('User ID daalo',false);act({action:a,user_id:u})}
function cast(){const t=$('bc').value.trim();if(!t)return toast('Message likho',false);if(confirm('Sabko bhejein?')){act({action:'broadcast',text:t});$('bc').value=''}}
async function load(){try{D=await (await fetch('/admin/api')).json();const a=document.activeElement;if(a&&(a.tagName=='TEXTAREA'||a.id=='uid'))return;render()}catch(e){$('st').textContent='Load error'}}
load();setInterval(load,15000);
</script></body></html>"""

async def admin_page(request):
    if not _auth_ok(request):
        return _deny()
    return web.Response(text=ADMIN_HTML, content_type='text/html')

LANDING_HTML = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Bot Hosting</title>
<style>body{font-family:sans-serif;background:#0f1621;color:#fff;text-align:center;padding:48px 16px}a{display:inline-block;margin:6px;padding:12px 22px;border-radius:8px;background:#2e9e4f;color:#fff;text-decoration:none}</style></head>
<body><h1>Host your Telegram bot 24/7</h1><p>Upload Python or Node.js code from Telegram.</p><a href="__BOTLINK__">Open Bot</a><a href="__CHANNEL__">Updates</a></body></html>"""

async def landing_page(request):
    global _BOT_USERNAME
    if not _BOT_USERNAME:
        try:
            _BOT_USERNAME = (await bot.get_me()).username
        except Exception:
            _BOT_USERNAME = ''
    ch = UPDATE_CHANNEL if UPDATE_CHANNEL.startswith('http') else 'https://t.me/' + UPDATE_CHANNEL.lstrip('@')
    page = (LANDING_HTML.replace('__BOTLINK__', f'https://t.me/{_BOT_USERNAME}' if _BOT_USERNAME else ch)
            .replace('__CHANNEL__', html_lib.escape(ch)).replace('__YT__', html_lib.escape(YOUTUBE_CHANNEL))
            .replace('__OWNER__', html_lib.escape(YOUR_USERNAME.lstrip('@')))
            .replace('__USERS__', str(len(active_users))).replace('__RUNNING__', str(len(_running_list())))
            .replace('__FILES__', str(sum(len(f) for f in user_files.values()))))
    return web.Response(text=page, content_type='text/html')

async def keep_alive():
    """Render free service ko sone se bachane ke liye khud ko ping karta hai"""
    url = os.getenv('RENDER_EXTERNAL_URL')
    if not url:
        return
    await asyncio.sleep(60)
    while True:
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url + '/health', timeout=aiohttp.ClientTimeout(total=20)) as r:
                    logger.info(f"Keep-alive ping: {r.status}")
        except Exception as e:
            logger.warning(f"Keep-alive failed: {e}")
        await asyncio.sleep(600)  # har 10 minute

async def web_server():
    app = web.Application()
    
    async def health(request):
        return web.Response(text="ok")
    
    app.router.add_get('/', landing_page)
    app.router.add_get('/health', health)
    app.router.add_get('/admin', admin_page)
    app.router.add_get('/admin/api', panel_api)
    app.router.add_post('/admin/action', panel_action)
    
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv('PORT', 5000))
    site = web.TCPSite(runner, '0.0.0.0', port)
    await site.start()
    logger.info(f"🌐 Web server started on port {port}")

async def main():
    logger.info("🚀 Starting Advanced File Host Bot...")
    
    asyncio.create_task(web_server())
    asyncio.create_task(keep_alive())
    asyncio.create_task(scheduler())
    
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
