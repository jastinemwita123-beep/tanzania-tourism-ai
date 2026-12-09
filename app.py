# -*- coding: utf-8 -*-
# ==================================================
# TANZANIA TOURISM AI v7.0 — COMPLETE
# Home + Chat + About + Contact + Privacy
# ==================================================

import os, re, sys, html, time, json, socket, threading, sqlite3, uuid
import urllib.parse
from datetime import datetime

import requests
from requests.adapters import HTTPAdapter
try:
    from urllib3.util.retry import Retry
except ImportError:
    from requests.packages.urllib3.util.retry import Retry

from flask import Flask, request, jsonify, render_template_string, redirect, url_for

# ---------- Load .env ----------
try:
    from dotenv import load_dotenv
    load_dotenv()
    print("[DEBUG] dotenv imepakiwa")
except ImportError:
    print("[DEBUG] dotenv HAIJAPAKIWA - install: pip install python-dotenv")

# ==================================================
# 1. API KEYS
# ==================================================
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GROQ_API_KEY   = os.environ.get("GROQ_API_KEY", "")

print(f"[DEBUG] GEMINI: {'YES' if GEMINI_API_KEY else 'NO'}")
print(f"[DEBUG] GROQ: {'YES' if GROQ_API_KEY else 'NO'}")

GEMINI_MODEL = "gemini-2.0-flash"
GROQ_MODEL   = "openai/gpt-oss-120b"
GEMINI_URL = ("https://generativelanguage.googleapis.com/v1beta/models/"
              + GEMINI_MODEL + ":generateContent")
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

LANGS = ["sw","en","fr","es","de","it","pt","zh","ar","ru","ja","ko","hi"]

# ==================================================
# 2. SITE INFO
# ==================================================
SITE_NAME     = "Tanzania Tourism AI"
OWNER_NAME    = "Jastine Mwita"
OWNER_CITY    = "Dar es Salaam"
OWNER_COUNTRY = "Tanzania"
CONTACT_EMAIL = "jastinemwita@gmail.com"
SITE_YEAR     = datetime.now().year

def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)

# ==================================================
# 3. PATHS
# ==================================================
def app_dir():
    try:
        d = os.path.dirname(os.path.abspath(__file__))
        if os.path.isdir(d) and os.access(d, os.W_OK):
            return d
    except Exception:
        pass
    return os.getcwd()

BASE_DIR = app_dir()
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(BASE_DIR, "tanzania_ai.db")
PRICES_PATH = os.path.join(DATA_DIR, "prices.json")

def ensure_data():
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        if not os.path.exists(PRICES_PATH):
            with open(PRICES_PATH, "w", encoding="utf-8") as f:
                json.dump({}, f)
    except Exception as e:
        log(f"data init warning: {e}")

ensure_data()

# ==================================================
# 4. DATABASE
# ==================================================
def db_init():
    con = sqlite3.connect(DB_PATH, check_same_thread=False)
    cur = con.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS conversations(
        id TEXT PRIMARY KEY, title TEXT NOT NULL, lang TEXT,
        created INTEGER NOT NULL, updated INTEGER NOT NULL)""")
    cur.execute("""CREATE TABLE IF NOT EXISTS messages(
        id INTEGER PRIMARY KEY AUTOINCREMENT, conv_id TEXT NOT NULL,
        role TEXT NOT NULL, content TEXT NOT NULL, lang TEXT, ts INTEGER NOT NULL,
        FOREIGN KEY(conv_id) REFERENCES conversations(id))""")
    cur.execute("""CREATE TABLE IF NOT EXISTS favorites(
        id INTEGER PRIMARY KEY AUTOINCREMENT, content TEXT NOT NULL,
        source TEXT, ts INTEGER NOT NULL)""")
    try:
        cur.execute("PRAGMA table_info(messages)")
        cols = [row[1] for row in cur.fetchall()]
        if "conv_id" not in cols:
            cid = uuid.uuid4().hex[:12]; now = int(time.time())
            cur.execute("INSERT INTO conversations(id,title,lang,created,updated) VALUES(?,?,?,?,?)",
                        (cid, "Old chat", "en", now, now))
            cur.execute("ALTER TABLE messages ADD COLUMN conv_id TEXT")
            cur.execute("UPDATE messages SET conv_id=? WHERE conv_id IS NULL", (cid,))
    except Exception as e:
        log(f"migration warning: {e}")
    con.commit()
    return con

DB = db_init()

def conv_new(title="New chat", lang="en"):
    cid = uuid.uuid4().hex[:12]; now = int(time.time())
    cur = DB.cursor()
    cur.execute("INSERT INTO conversations(id,title,lang,created,updated) VALUES(?,?,?,?,?)",
                (cid, title, lang, now, now))
    DB.commit(); return cid

def conv_list(limit=50):
    cur = DB.cursor()
    cur.execute("SELECT id,title,lang,created,updated FROM conversations ORDER BY updated DESC LIMIT ?",(limit,))
    return cur.fetchall()

def conv_get(cid):
    cur = DB.cursor()
    cur.execute("SELECT id,title,lang,created,updated FROM conversations WHERE id=?", (cid,))
    return cur.fetchone()

def conv_update_title(cid, title):
    cur = DB.cursor()
    cur.execute("UPDATE conversations SET title=?, updated=? WHERE id=?",(title,int(time.time()),cid)); DB.commit()

def conv_touch(cid):
    cur = DB.cursor()
    cur.execute("UPDATE conversations SET updated=? WHERE id=?",(int(time.time()),cid)); DB.commit()

def conv_delete(cid):
    cur = DB.cursor()
    cur.execute("DELETE FROM messages WHERE conv_id=?", (cid,))
    cur.execute("DELETE FROM conversations WHERE id=?", (cid,)); DB.commit()

def msg_add(cid, role, content, lang=None):
    cur = DB.cursor()
    cur.execute("INSERT INTO messages(conv_id,role,content,lang,ts) VALUES(?,?,?,?,?)",
                (cid, role, content, lang, int(time.time())))
    DB.commit(); conv_touch(cid); return cur.lastrowid

def msg_list(cid, limit=200):
    cur = DB.cursor()
    cur.execute("SELECT role,content,lang,ts FROM messages WHERE conv_id=? ORDER BY id ASC LIMIT ?",(cid,limit))
    return cur.fetchall()

def msg_count(cid):
    cur = DB.cursor()
    cur.execute("SELECT COUNT(*) FROM messages WHERE conv_id=?", (cid,))
    return cur.fetchone()[0]

def db_add_favorite(content, source=None):
    cur = DB.cursor()
    cur.execute("INSERT INTO favorites(content,source,ts) VALUES(?,?,?)",
                (content, source, int(time.time()))); DB.commit()

def db_get_favorites():
    cur = DB.cursor()
    cur.execute("SELECT id,content,source,ts FROM favorites ORDER BY id DESC")
    return cur.fetchall()

def db_delete_favorite(fid):
    cur = DB.cursor()
    cur.execute("DELETE FROM favorites WHERE id=?", (fid,)); DB.commit()

# ==================================================
# 5. PRICES
# ==================================================
def load_prices():
    ensure_data()
    try:
        with open(PRICES_PATH, "r", encoding="utf-8") as f: return json.load(f)
    except Exception as e:
        log(f"prices load: {e}"); return {}

def search_prices(query):
    data = load_prices()
    if not data: return None
    words = [w for w in query.lower().split() if len(w) > 2]
    if not words: return None
    matches = []
    def walk(obj, path=""):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if isinstance(v, (dict, list)): walk(v, path + "/" + str(k))
                else:
                    label = (path + "/" + str(k)).lower()
                    if any(w in label for w in words): matches.append(f"{path}/{k}: {v}")
        elif isinstance(obj, list):
            for i, v in enumerate(obj): walk(v, path + f"[{i}]")
    walk(data)
    return matches if matches else None

# ==================================================
# 6. LANGUAGE
# ==================================================
def normalize_lang(raw, text=""):
    if raw is None: raw = ""
    s = str(raw).strip().lower()
    if s in ("", "none", "null", "auto"): return detect_lang(text) or "en"
    if s in LANGS: return s
    return detect_lang(text) or "en"

def detect_lang(text):
    if not text: return None
    if re.search(r"[\u0600-\u06FF]", text): return "ar"
    if re.search(r"[\u4E00-\u9FFF]", text): return "zh"
    if re.search(r"[\u0900-\u097F]", text): return "hi"
    if re.search(r"[\u3040-\u30FF]", text): return "ja"
    if re.search(r"[\uAC00-\uD7AF]", text): return "ko"
    if re.search(r"[\u0400-\u04FF]", text): return "ru"
    banks = {
        "sw": ["na","ya","kwa","ni","nini","vipi","wapi","bei","safari","asante","habari","karibu","taarifa"],
        "en": ["the","and","what","how","where","price","safari","please","thanks","hello","info"],
        "fr": ["le","la","les","et","quel","comment","prix","merci","bonjour"],
        "es": ["el","la","los","y","qué","cómo","precio","gracias","hola"],
        "de": ["der","die","das","und","was","wie","preis","danke","hallo"],
        "it": ["il","e","che","come","dove","prezzo","grazie","ciao"],
        "pt": ["o","a","e","que","como","preço","obrigado","olá"]
    }
    scores = {k: sum(1 for w in v if re.search(r"\b"+re.escape(w)+r"\b", text.lower()))
              for k, v in banks.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else None

def lang_name(code):
    return {"sw":"Swahili","en":"English","fr":"French","es":"Spanish","de":"German",
            "it":"Italian","pt":"Portuguese","zh":"Chinese","ar":"Arabic","ru":"Russian",
            "ja":"Japanese","ko":"Korean","hi":"Hindi"}.get(code, "English")

# ==================================================
# 7. HTTP SESSION
# ==================================================
session = requests.Session()
session.headers.update({"User-Agent": "TanzaniaTourismAI/7.0 (https://tanzania-tourism-ai.onrender.com)"})
_retry = Retry(total=1, connect=1, read=1, backoff_factor=0.5,
               status_forcelist=[500,502,503,504], allowed_methods=["GET","POST"])
session.mount("https://", HTTPAdapter(max_retries=_retry))
session.mount("http://",  HTTPAdapter(max_retries=_retry))

# ==================================================
# 8. EXTERNAL SOURCES
# ==================================================
def wikipedia_summary(query, lang="en"):
    if not lang or lang not in LANGS: lang = "en"
    try:
        r = session.get(f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(query), timeout=6)
        if r.ok:
            j = r.json()
            if j.get("extract"): return j["extract"]
    except Exception as e: log(f"wiki {lang} fail: {e}")
    if lang != "en":
        try:
            r = session.get("https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(query), timeout=6)
            if r.ok:
                j = r.json()
                if j.get("extract"): return j["extract"]
        except Exception as e: log(f"wiki en fallback fail: {e}")
    return None

def currency_rates(base="usd"):
    try:
        r = session.get(f"https://latest.currency-api.pages.dev/v1/currencies/{base}.min.json", timeout=6)
        if r.ok: return r.json().get(base, {})
    except Exception as e: log(f"currency fail: {e}")
    return None

def geocode(place):
    try:
        r = session.get("https://nominatim.openstreetmap.org/search",
                        params={"q": place + ", Tanzania","format":"json","limit":1}, timeout=8)
        if r.ok and r.json():
            i = r.json()[0]; return float(i["lat"]), float(i["lon"])
    except Exception as e: log(f"geocode: {e}")
    return None

def get_weather(place):
    loc = geocode(place)
    if not loc: return {"error":"location_not_found"}
    lat, lon = loc
    try:
        r = session.get("https://api.open-meteo.com/v1/forecast",
            params={"latitude":lat,"longitude":lon,
                    "current":"temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,wind_speed_10m",
                    "daily":"temperature_2m_max,temperature_2m_min,precipitation_sum,weathercode",
                    "forecast_days":5, "timezone":"Africa/Dar_es_Salaam"}, timeout=8)
        if r.ok:
            j = r.json()
            return {"place":place, "weather": j.get("current", {}), "daily": j.get("daily", {})}
    except Exception as e: log(f"weather: {e}")
    return {"error":"weather_unavailable"}

def get_places(place, category):
    loc = geocode(place)
    if not loc: return {"error":"location_not_found"}
    lat, lon = loc
    if category == "hotels":
        sel = '"tourism"~"hotel|guest_house|hostel|motel"'; rad = 15000
    else:
        sel = '"tourism"~"attraction|museum|viewpoint"'; rad = 20000
    q = (f"[out:json][timeout:15];("
         f"node[{sel}](around:{rad},{lat},{lon});"
         f"way[{sel}](around:{rad},{lat},{lon});"
         f");out center tags;")
    for srv in ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]:
        try:
            r = session.post(srv, data={"data":q}, timeout=15)
            if r.ok:
                out = []
                for item in r.json().get("elements",[])[:30]:
                    tags = item.get("tags",{}); c = item.get("center",{})
                    out.append({"name":tags.get("name","Unnamed"),
                                "type":tags.get("tourism",""),
                                "lat":item.get("lat",c.get("lat")),
                                "lon":item.get("lon",c.get("lon"))})
                return {"results":out}
        except Exception as e: log(f"overpass: {e}"); continue
    return {"error":"overpass_unavailable"}

def get_route(start, dest):
    a, b = geocode(start), geocode(dest)
    if not a or not b: return {"error":"location_not_found"}
    try:
        url = f"https://router.project-osrm.org/route/v1/driving/{a[1]},{a[0]};{b[1]},{b[0]}"
        r = session.get(url, params={"overview":"false","steps":"false"}, timeout=10)
        if r.ok:
            d = r.json()
            if d.get("routes"):
                rt = d["routes"][0]
                gm = ("https://www.google.com/maps/dir/?api=1"
                      + "&origin=" + urllib.parse.quote(start)
                      + "&destination=" + urllib.parse.quote(dest) + "&travelmode=driving")
                return {"distance_km":round(rt["distance"]/1000,2),
                        "duration_minutes":round(rt["duration"]/60,1), "google_maps":gm}
    except Exception as e: log(f"route: {e}")
    return {"error":"route_unavailable"}

# ==================================================
# 9. SYSTEM PROMPT
# ==================================================
SYSTEM_PROMPT = """
You are TANZANIA TOURISM AI — a warm expert local guide.
LANGUAGE RULE:
- ALWAYS reply in the EXACT same language the user wrote in.
You know Tanzania deeply: Serengeti, Ngorongoro, Kilimanjaro, Zanzibar,
Tarangire, Mikumi, Ruaha, Manyara, Mahale, Pemba, Mafia, Stone Town,
culture, food, history, wildlife, weather, transport, safari planning.
STRICT RULES:
1. NEVER invent prices, hotels, or operators.
2. If real data is provided, use it exactly.
3. If no real price data, say: "I don't have that information in my data."
4. Budget ranges only when asked — say "prices vary".
5. Never show sources or citations.
6. Be warm and natural.
"""

# ==================================================
# 10. AI
# ==================================================
def ask_groq(question, context="", lang=None, history=None, timeout=15):
    if not GROQ_API_KEY: return None, "no key"
    system = SYSTEM_PROMPT
    if lang: system += f"\n\nUSER LANGUAGE: {lang_name(lang)}. Reply in {lang_name(lang)}."
    messages = [{"role": "system", "content": system}]
    if history:
        for h_role, h_content in history[-8:]:
            messages.append({"role": h_role, "content": h_content})
    user = question
    if context: user += "\n\nREAL DATA (use if relevant):\n" + context
    messages.append({"role": "user", "content": user})
    payload = {"model": GROQ_MODEL, "messages": messages, "temperature":0.6,"max_tokens":1000}
    try:
        r = session.post(GROQ_URL, headers={"Authorization":"Bearer "+GROQ_API_KEY,"Content-Type":"application/json"},
            json=payload, timeout=timeout)
        log(f"Groq HTTP {r.status_code}")
        if r.ok:
            ans = r.json()["choices"][0]["message"]["content"]
            if ans.strip(): return ans.strip(), None
    except Exception as e: log(f"Groq err: {e}")
    return None, "groq failed"

def ask_gemini(question, context="", lang=None, history=None, timeout=15):
    if not GEMINI_API_KEY: return None, "no key"
    system = SYSTEM_PROMPT
    if lang: system += f"\n\nUSER LANGUAGE: {lang_name(lang)}. Reply in {lang_name(lang)}."
    user = question
    if context: user += "\n\nREAL DATA (use if relevant):\n" + context
    contents = []
    if history:
        for h_role, h_content in history[-8:]:
            contents.append({"role": "user" if h_role == "user" else "model",
                             "parts": [{"text": h_content}]})
    contents.append({"role": "user", "parts": [{"text": user}]})
    payload = {"systemInstruction": {"parts":[{"text":system}]},
        "contents": contents,
        "generationConfig": {"temperature":0.6,"maxOutputTokens":1000,"topP":0.9}}
    try:
        r = session.post(GEMINI_URL, headers={"x-goog-api-key":GEMINI_API_KEY,"Content-Type":"application/json"},
            json=payload, timeout=timeout)
        log(f"Gemini HTTP {r.status_code}")
        if r.ok:
            parts = r.json().get("candidates",[{}])[0].get("content",{}).get("parts",[])
            ans = "\n".join(p.get("text","") for p in parts if p.get("text"))
            if ans.strip(): return ans.strip(), None
    except Exception as e: log(f"Gemini err: {e}")
    return None, "gemini failed"

def build_options():
    return [
        {"key":"wiki","icon":"📖","label":"General info"},
        {"key":"budget","icon":"💡","label":"Budget ranges"},
        {"key":"hotels","icon":"🏨","label":"Hotels nearby"},
        {"key":"weather","icon":"🌤️","label":"Current weather"},
        {"key":"add","icon":"✍️","label":"Add real prices"}
    ]

def build_context(question, lang):
    parts = []
    prices = search_prices(question)
    if prices: parts.append("LOCAL PRICES:\n" + "\n".join(prices[:8]))
    safe_lang = lang if lang in LANGS else "en"
    wiki = wikipedia_summary(question, safe_lang)
    if wiki: parts.append("WIKIPEDIA:\n" + wiki[:800])
    if re.search(r"(price|bei|cost|money|usd|tzs|exchange|sarafu|budget)", question, re.I):
        rates = currency_rates("usd")
        if rates and rates.get("tzs"):
            parts.append(f"EXCHANGE: 1 USD = {rates['tzs']:.0f} TZS (today)")
    return "\n\n".join(parts), bool(prices)

def tourism_ai(cid, question, lang=None):
    lang = normalize_lang(lang, question)
    conv = conv_get(cid)
    if not conv: cid = conv_new("New chat", lang)
    history_rows = msg_list(cid, 50)
    history = [(r[0], r[1]) for r in history_rows]
    msg_add(cid, "user", question, lang)
    if msg_count(cid) == 1:
        title = question.strip()
        if len(title) > 40: title = title[:40] + "..."
        conv_update_title(cid, title)
    context, has_real_price = build_context(question, lang)
    answer, _ = ask_groq(question, context, lang, history, timeout=15)
    if not answer: answer, _ = ask_gemini(question, context, lang, history, timeout=20)
    if not answer: answer = "I'm having trouble connecting right now. Please try again."
    show_options = False
    price_intent = bool(re.search(r"(price|bei|cost|how much|ngapi|budget|bajeti)", question, re.I))
    if price_intent and not has_real_price:
        show_options = True
        answer = "I don't have that information in my current data. Here are other options:"
    msg_add(cid, "assistant", answer, lang)
    return {"answer": answer, "options": build_options() if show_options else [],
            "lang": lang, "conv_id": cid}

# ==================================================
# 11. FLASK APP
# ==================================================
app = Flask(__name__)

@app.route("/favicon.ico")
def favicon(): return "", 204

BASE_CSS = r"""
*{box-sizing:border-box;margin:0;padding:0;-webkit-tap-highlight-color:transparent}
:root{--bg:#fff;--bg2:#f7f9fb;--bg3:#eef2f5;--border:#dce3e8;
--text:#1a2332;--text2:#6b7785;--accent:#0a7a4e;--accent2:#086340;
--accent-light:#e6f4ee;--shadow:0 1px 3px rgba(0,0,0,.06);
--shadow-lg:0 10px 30px rgba(0,0,0,.08)}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;
background:var(--bg);color:var(--text);line-height:1.6}
a{color:var(--accent);text-decoration:none}
a:hover{text-decoration:underline}
.nav{position:sticky;top:0;background:#fff;border-bottom:1px solid var(--border);z-index:50;box-shadow:var(--shadow)}
.nav-in{max-width:1100px;margin:0 auto;padding:14px 20px;display:flex;align-items:center;gap:16px;flex-wrap:wrap}
.nav-logo{display:flex;align-items:center;gap:10px;font-weight:700;font-size:16px;color:var(--text)}
.nav-logo .logo-box{width:36px;height:36px;background:linear-gradient(135deg,#0a7a4e,#10a37f);
border-radius:10px;display:flex;align-items:center;justify-content:center;font-size:20px}
.nav-links{display:flex;gap:6px;margin-left:auto;flex-wrap:wrap}
.nav-links a{color:var(--text2);font-size:14px;font-weight:500;padding:8px 12px;border-radius:8px}
.nav-links a:hover{background:var(--bg2);color:var(--text);text-decoration:none}
.nav-links a.active{background:var(--accent-light);color:var(--accent)}
.container{max-width:1100px;margin:0 auto;padding:0 20px}
.section{padding:60px 0}.section-sm{padding:40px 0}
.hero{padding:80px 0 60px;text-align:center;background:linear-gradient(180deg,#f7f9fb,#fff)}
.hero-logo{width:90px;height:90px;background:linear-gradient(135deg,#0a7a4e,#10a37f);
border-radius:24px;display:flex;align-items:center;justify-content:center;
font-size:48px;margin:0 auto 24px;box-shadow:0 15px 40px rgba(10,122,78,.25)}
.hero h1{font-size:42px;font-weight:800;letter-spacing:-1px;margin-bottom:16px;line-height:1.15}
.hero .tagline{font-size:18px;color:var(--text2);max-width:600px;margin:0 auto 32px}
.btn{display:inline-flex;align-items:center;gap:8px;background:var(--accent);color:#fff;
padding:14px 28px;border-radius:12px;font-weight:600;font-size:15px;border:none;
cursor:pointer;font-family:inherit;box-shadow:0 6px 20px rgba(10,122,78,.25)}
.btn:hover{background:var(--accent2);text-decoration:none;transform:translateY(-1px)}
.btn-outline{background:#fff;color:var(--accent);border:2px solid var(--accent);box-shadow:none;padding:12px 26px}
.btn-outline:hover{background:var(--accent-light);color:var(--accent)}
.btn-row{display:flex;gap:12px;justify-content:center;flex-wrap:wrap}
.feature-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:20px;margin-top:40px}
.card{background:#fff;border:1px solid var(--border);border-radius:16px;padding:26px;box-shadow:var(--shadow)}
.card .ico{font-size:34px;margin-bottom:14px;display:block}
.card h3{font-size:17px;margin-bottom:8px;font-weight:700}
.card p{font-size:14px;color:var(--text2);line-height:1.6}
.page-head{padding:60px 0 20px;text-align:center}
.page-head h1{font-size:34px;font-weight:800;margin-bottom:12px}
.page-head p{font-size:16px;color:var(--text2);max-width:600px;margin:0 auto}
.prose{max-width:780px;margin:0 auto;font-size:15.5px;line-height:1.8;color:#333}
.prose h2{font-size:22px;margin:32px 0 12px;font-weight:700;color:var(--text)}
.prose h3{font-size:17px;margin:22px 0 8px;font-weight:600;color:var(--text)}
.prose p{margin-bottom:14px}.prose ul{margin:8px 0 16px 22px}.prose li{margin-bottom:6px}
.prose a{color:var(--accent);font-weight:500}
.form-grid{display:flex;flex-direction:column;gap:16px;max-width:560px;margin:0 auto;
background:#fff;border:1px solid var(--border);border-radius:16px;padding:28px;box-shadow:var(--shadow-lg)}
.form-grid label{font-size:13px;font-weight:600;color:var(--text);margin-bottom:-10px}
.form-grid input,.form-grid textarea{padding:13px 15px;border:1.5px solid var(--border);
border-radius:10px;font-size:14.5px;font-family:inherit;outline:none;width:100%}
.form-grid input:focus,.form-grid textarea:focus{border-color:var(--accent);box-shadow:0 0 0 3px rgba(10,122,78,.15)}
.form-grid textarea{min-height:140px;resize:vertical}
.form-grid .btn{width:100%;justify-content:center;margin-top:6px}
.alert{padding:14px;border-radius:10px;font-size:14px;margin-bottom:10px}
.alert-ok{background:#dcfce7;color:#166534;border:1px solid #86efac}
.alert-err{background:#fee2e2;color:#991b1b;border:1px solid #fca5a5}
.footer{background:var(--bg2);border-top:1px solid var(--border);padding:36px 0 26px;margin-top:60px}
.footer-in{max-width:1100px;margin:0 auto;padding:0 20px;display:flex;justify-content:space-between;flex-wrap:wrap;gap:20px}
.footer-brand{max-width:280px}
.footer-brand .name{font-weight:700;margin-bottom:6px;display:flex;align-items:center;gap:8px}
.footer-brand p{font-size:13px;color:var(--text2)}
.footer-links{display:flex;gap:40px;flex-wrap:wrap}
.footer-links h4{font-size:13px;margin-bottom:10px;color:var(--text)}
.footer-links a{display:block;font-size:13px;color:var(--text2);margin-bottom:6px}
.footer-bottom{max-width:1100px;margin:24px auto 0;padding:20px 20px 0;
border-top:1px solid var(--border);font-size:12px;color:var(--text2);text-align:center}
@media(max-width:640px){
.hero{padding:50px 0 40px}.hero h1{font-size:30px}.hero .tagline{font-size:16px}
.nav-links{width:100%;justify-content:center;margin-left:0}
.section{padding:40px 0}.page-head h1{font-size:26px}.prose{font-size:15px}
}
"""

def _nav(active):
    links = [
        ("home","/","Home"), ("chat","/chat","Chat"),
        ("about","/about","About"), ("contact","/contact","Contact"),
        ("privacy","/privacy","Privacy")
    ]
    links_html = "".join(
        f'<a href="{href}" class="{"active" if key==active else ""}">{label}</a>'
        for key, href, label in links
    )
    return f"""<nav class="nav"><div class="nav-in">
    <a href="/" class="nav-logo"><span class="logo-box">🇹🇿</span>{SITE_NAME}</a>
    <div class="nav-links">{links_html}</div>
    </div></nav>"""

def _footer():
    return f"""<footer class="footer"><div class="footer-in">
    <div class="footer-brand">
      <div class="name"><span>🇹🇿</span> {SITE_NAME}</div>
      <p>Your AI guide to Tanzania — safaris, parks, weather, maps, and real info only.</p>
    </div>
    <div class="footer-links">
      <div><h4>Product</h4><a href="/chat">Chat</a><a href="/about">About</a></div>
      <div><h4>Company</h4><a href="/contact">Contact</a><a href="/privacy">Privacy</a></div>
      <div><h4>Contact</h4><a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a>
      <span style="font-size:13px;color:var(--text2)">{OWNER_CITY}, {OWNER_COUNTRY}</span></div>
    </div>
  </div>
  <div class="footer-bottom">© {SITE_YEAR} {SITE_NAME} · Owned by {OWNER_NAME} · Made in Tanzania 🇹🇿</div>
</footer>"""

def _page(title, active, body, desc=""):
    full_desc = desc or f"{SITE_NAME} — your AI guide to Tanzania tourism, safaris, weather, and travel info."
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#0a7a4e">
<title>{title}</title>
<meta name="description" content="{full_desc}">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{full_desc}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{SITE_NAME}">
<meta name="twitter:card" content="summary_large_image">
<style>{BASE_CSS}</style><meta name="google-site-verification" content="3ZkASbUkaqR8DZVfCnQ9LX0C3vtWQjgTukFl5CofiGY" />
</head>
<body>
{_nav(active)}
{body}
{_footer()}
</body></html>"""

HOME_BODY = """
<section class="hero"><div class="container">
  <div class="hero-logo">🇹🇿</div>
  <h1>Discover Tanzania with AI</h1>
  <p class="tagline">Your intelligent guide to safaris, national parks, beaches, weather, and travel — with real information only.</p>
  <div class="btn-row">
    <a href="/chat" class="btn">💬 Start Chat</a>
    <a href="/about" class="btn btn-outline">Learn more</a>
  </div>
</div></section>
<section class="section"><div class="container">
  <div style="text-align:center;margin-bottom:10px">
    <h2 style="font-size:28px;font-weight:800">Everything you need</h2>
    <p style="color:var(--text2);margin-top:8px">Powered by live data and AI</p>
  </div>
  <div class="feature-grid">
    <div class="card"><span class="ico">🌦️</span><h3>Live Weather</h3>
      <p>Current conditions and 5-day forecast for any city or park in Tanzania.</p></div>
    <div class="card"><span class="ico">💱</span><h3>Exchange Rates</h3>
      <p>Real-time TZS rates — USD, EUR, GBP, KES and more. Updated daily.</p></div>
    <div class="card"><span class="ico">🗺️</span><h3>Google Maps</h3>
      <p>Open any place, hotel, or park directly in Google Maps with one click.</p></div>
    <div class="card"><span class="ico">🤖</span><h3>AI Assistant</h3>
      <p>Ask anything about Tanzania in 12 languages — parks, safaris, culture, food.</p></div>
  </div>
</div></section>
<section class="section-sm" style="background:var(--bg2)"><div class="container" style="text-align:center">
  <h2 style="font-size:24px;font-weight:800;margin-bottom:12px">Ready to explore?</h2>
  <p style="color:var(--text2);margin-bottom:24px">Start a chat — it's free, fast, and in your language.</p>
  <a href="/chat" class="btn">💬 Open Chat</a>
</div></section>
"""

ABOUT_BODY = f"""
<section class="page-head"><div class="container">
  <h1>About Us</h1>
  <p>Learn about {SITE_NAME} — who we are and why we built it.</p>
</div></section>
<section class="section-sm"><div class="container prose">
  <h2>Our Mission</h2>
  <p>{SITE_NAME} is an AI-powered travel assistant built to help visitors and locals explore Tanzania with confidence. We combine artificial intelligence with real, live data — weather, exchange rates, maps, and place information — to give you useful answers, not guesses.</p>
  <h2>What We Offer</h2>
  <ul>
    <li><strong>AI Chat</strong> — ask anything about Tanzania in 12 languages.</li>
    <li><strong>Live Weather</strong> — current conditions and 5-day forecast via Open-Meteo.</li>
    <li><strong>Exchange Rates</strong> — real-time currency data for travel budgeting.</li>
    <li><strong>Places & Maps</strong> — find hotels, attractions, and open them in Google Maps.</li>
    <li><strong>Route Planner</strong> — estimate driving distance and time between towns.</li>
  </ul>
  <h2>Our Principles</h2>
  <p>We do not invent prices, hotels, or operators. If we don't have data, we say so. We only surface real information, and we tell you when something is a budget range or an estimate.</p>
  <h2>Who We Are</h2>
  <p>{SITE_NAME} is owned and operated by <strong>{OWNER_NAME}</strong>, based in {OWNER_CITY}, {OWNER_COUNTRY}. We're passionate about making Tanzania's tourism information accessible to everyone.</p>
  <h2>Contact</h2>
  <p>Questions, feedback, or partnership ideas? Email us at <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a> or visit our <a href="/contact">Contact page</a>.</p>
</div></section>
"""

def render_contact_page(sent=False, error=None):
    alert = ""
    if sent:
        alert = '<div class="alert alert-ok">✅ Message received! We\'ll reply soon.</div>'
    elif error:
        alert = f'<div class="alert alert-err">⚠️ {html.escape(error)}</div>'
    body = f"""
<section class="page-head"><div class="container">
  <h1>Contact Us</h1>
  <p>We'd love to hear from you. Send a message and we'll reply soon.</p>
</div></section>
<section class="section-sm"><div class="container">
  <form method="POST" class="form-grid" action="/contact">
    {alert}
    <label for="name">Your Name</label>
    <input id="name" name="name" placeholder="Jina lako" required maxlength="100">
    <label for="email">Email</label>
    <input id="email" name="email" type="email" placeholder="you@example.com" required maxlength="150">
    <label for="message">Message</label>
    <textarea id="message" name="message" placeholder="Ujumbe wako..." required maxlength="2000"></textarea>
    <button type="submit" class="btn">📨 Send Message</button>
    <p style="font-size:12px;color:var(--text2);text-align:center;margin-top:4px">
      Or email us directly: <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a>
    </p>
  </form>
</div></section>
"""
    return _page(f"Contact — {SITE_NAME}", "contact", body,
                 f"Contact {SITE_NAME}. Email {CONTACT_EMAIL}.")

PRIVACY_BODY = f"""
<section class="page-head"><div class="container">
  <h1>Privacy Policy</h1><p>Last updated: {SITE_YEAR}</p>
</div></section>
<section class="section-sm"><div class="container prose">
  <p>{SITE_NAME} ("we", "our", "us") respects your privacy. This policy explains what data we collect, how we use it, and your rights. By using our website, you agree to this policy.</p>
  <h2>1. Who We Are</h2>
  <p>{SITE_NAME} is owned and operated by {OWNER_NAME}, based in {OWNER_CITY}, {OWNER_COUNTRY}. For privacy questions, contact us at <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a>.</p>
  <h2>2. Information We Collect</h2>
  <h3>Information you provide</h3>
  <ul>
    <li><strong>Chat messages</strong> — questions you type are processed to generate answers.</li>
    <li><strong>Contact form</strong> — your name, email, and message when you contact us.</li>
    <li><strong>Favorites</strong> — answers you save are stored on our server.</li>
  </ul>
  <h3>Information collected automatically</h3>
  <ul>
    <li><strong>Log data</strong> — IP address, browser type, pages visited, time of visit.</li>
    <li><strong>Cookies</strong> — small files used to remember preferences (language, chat session).</li>
  </ul>
  <h2>3. How We Use Your Information</h2>
  <ul>
    <li>To provide and improve the AI chat service.</li>
    <li>To respond to your messages and support requests.</li>
    <li>To detect abuse, fraud, or technical issues.</li>
    <li>To display relevant advertising (see section 6).</li>
  </ul>
  <h2>4. Third-Party Services</h2>
  <p>We use trusted third-party services to power the website. These may receive limited data:</p>
  <ul>
    <li><strong>Groq</strong> and <strong>Google Gemini</strong> — AI providers processing your questions.</li>
    <li><strong>Wikipedia</strong> — public summaries used as reference.</li>
    <li><strong>Open-Meteo</strong> — weather data (location name only).</li>
    <li><strong>OpenStreetMap / Nominatim</strong> — geocoding place names.</li>
    <li><strong>Currency API</strong> — exchange rate data (no personal data).</li>
    <li><strong>Google Maps</strong> — when you click "Open Map", you are redirected to Google Maps (Google's privacy policy applies).</li>
  </ul>
  <h2>5. Data Retention</h2>
  <p>Chat messages and favorites are stored on our server. You can delete any conversation at any time from the chat sidebar. Contact form messages are kept only as long as needed to respond. Server logs are rotated periodically.</p>
  <h2>6. Advertising (Google AdSense)</h2>
  <p>We may display ads from Google AdSense. Google and its partners may use cookies to serve ads based on your prior visits to this and other websites. You can opt out of personalized advertising by visiting <a href="https://www.google.com/settings/ads" target="_blank" rel="noopener">Google Ads Settings</a> or <a href="https://www.aboutads.info/choices/" target="_blank" rel="noopener">aboutads.info</a>.</p>
  <h2>7. Cookies</h2>
  <p>We use minimal cookies for session state and preferences. Third-party ad providers (like Google) may set their own cookies. You can disable cookies in your browser settings, though some features may not work.</p>
  <h2>8. Your Rights</h2>
  <p>Depending on your location (e.g. GDPR or Tanzania's laws), you may have the right to access, correct, or delete your data, object to processing, or withdraw consent. To exercise these rights, email <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a>.</p>
  <h2>9. Children's Privacy</h2>
  <p>Our service is not directed to children under 13. We do not knowingly collect data from children. If you believe a child has provided us information, contact us and we'll delete it.</p>
  <h2>10. Security</h2>
  <p>We use HTTPS, secure API keys stored in environment variables, and reasonable safeguards. However, no system is 100% secure. Use the service at your own risk.</p>
  <h2>11. International Transfers</h2>
  <p>Our servers and third-party providers may process data outside Tanzania. By using the service, you consent to such transfers.</p>
  <h2>12. Changes to This Policy</h2>
  <p>We may update this policy from time to time. The "Last updated" date at the top will reflect changes. Continued use means you accept the updated policy.</p>
  <h2>13. Contact Us</h2>
  <p>Questions about this policy? Email <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a> or visit our <a href="/contact">Contact page</a>.</p>
</div></section>
"""

@app.route("/")
def home(): return _page(f"{SITE_NAME} — AI Guide to Tanzania Tourism", "home", HOME_BODY,
    "Discover Tanzania with AI: safaris, national parks, weather, exchange rates, and travel info. Real data, 12 languages.")

@app.route("/about")
def about_page(): return _page(f"About — {SITE_NAME}", "about", ABOUT_BODY,
    f"Learn about {SITE_NAME}, an AI travel assistant for Tanzania. Built by {OWNER_NAME} in {OWNER_CITY}.")

@app.route("/contact", methods=["GET","POST"])
def contact_page():
    sent = False; error = None
    if request.method == "POST":
        name = request.form.get("name","").strip()
        email = request.form.get("email","").strip()
        message = request.form.get("message","").strip()
        if not name or not email or not message: error = "Please fill all fields."
        elif "@" not in email: error = "Please enter a valid email."
        else:
            log(f"CONTACT: {name} <{email}> :: {message[:200]}"); sent = True
    return render_contact_page(sent, error)

@app.route("/privacy")
def privacy_page(): return _page(f"Privacy Policy — {SITE_NAME}", "privacy", PRIVACY_BODY,
    f"Privacy Policy for {SITE_NAME}. Learn how we handle your data, cookies, and advertising.")

@app.route("/api/conversations", methods=["GET","POST"])
def conv_api():
    if request.method == "GET":
        rows = conv_list(50)
        return jsonify([{"id":r[0],"title":r[1],"lang":r[2],"created":r[3],"updated":r[4]} for r in rows])
    d = request.get_json(silent=True) or {}
    title = str(d.get("title","New chat")).strip() or "New chat"
    lang = normalize_lang(d.get("lang"), title)
    cid = conv_new(title, lang)
    return jsonify({"id": cid, "title": title, "lang": lang})

@app.route("/api/conversations/<cid>", methods=["GET","DELETE"])
def conv_detail(cid):
    if request.method == "DELETE":
        conv_delete(cid); return jsonify({"ok": True})
    conv = conv_get(cid)
    if not conv: return jsonify({"error": "not_found"}), 404
    msgs = msg_list(cid, 200)
    return jsonify({"id": conv[0], "title": conv[1], "lang": conv[2],
                    "created": conv[3], "updated": conv[4],
                    "messages": [{"role":m[0],"content":m[1],"lang":m[2],"ts":m[3]} for m in msgs]})

@app.route("/api/chat", methods=["POST"])
def chat_api():
    d = request.get_json(silent=True) or {}
    q = str(d.get("question","")).strip()
    if not q: return jsonify({"answer":"Write a message first.","options":[]})
    cid = str(d.get("conv_id","")).strip()
    if not cid or not conv_get(cid): cid = conv_new("New chat", "en")
    lang = normalize_lang(d.get("lang"), q)
    try: return jsonify(tourism_ai(cid, q, lang))
    except Exception as e:
        log(f"chat error: {e}")
        return jsonify({"answer":f"Error: {e}","options":[],"conv_id":cid})

@app.route("/api/options", methods=["POST"])
def options_api():
    d = request.get_json(silent=True) or {}
    key = str(d.get("key",""))
    question = str(d.get("question","")).strip()
    lang = normalize_lang(d.get("lang"), question)
    cid = str(d.get("conv_id","")).strip()
    if key == "wiki":
        w = wikipedia_summary(question, lang)
        ans = w or "I couldn't find that on Wikipedia."
    elif key == "budget":
        ans, _ = ask_groq(f"Give typical 2026 budget ranges (USD and TZS) for: {question}. Say 'prices vary'. No specific hotels.", "", lang)
        ans = ans or "Budget info unavailable."
    elif key == "hotels":
        place = "Arusha"
        for c in ["Arusha","Zanzibar","Moshi","Serengeti","Dar es Salaam","Mwanza","Dodoma"]:
            if c.lower() in question.lower(): place = c; break
        res = get_places(place, "hotels")
        if res.get("results"):
            names = [r["name"] for r in res["results"][:10] if r.get("name")]
            ans = "Hotels in " + place + ":\n• " + "\n• ".join(names)
        else: ans = "No hotels found."
    elif key == "weather":
        place = "Arusha"
        for c in ["Arusha","Zanzibar","Moshi","Serengeti","Dar es Salaam","Mwanza"]:
            if c.lower() in question.lower(): place = c; break
        w = get_weather(place)
        if w.get("weather"):
            ww = w["weather"]
            ans = f"Weather in {place}: {ww.get('temperature_2m','?')}°C, feels {ww.get('apparent_temperature','?')}°C."
        else: ans = "Weather unavailable."
    elif key == "add":
        ans = ('Open data/prices.json and add entries. Example:\n'
               '{\n  "safari": [{"name":"Serengeti 3 days","price_usd":850}]\n}\n'
               "Restart the app. I'll use only real prices.")
    else: ans = "Unknown option."
    if cid and conv_get(cid):
        msg_add(cid, "user", f"→ {key}", lang)
        msg_add(cid, "assistant", ans, lang)
    return jsonify({"answer": ans})

@app.route("/api/favorites", methods=["GET","POST","DELETE"])
def favorites_api():
    if request.method == "GET":
        rows = db_get_favorites()
        return jsonify([{"id":r[0],"content":r[1],"source":r[2],"ts":r[3]} for r in rows])
    if request.method == "POST":
        d = request.get_json(silent=True) or {}
        db_add_favorite(d.get("content",""), d.get("source")); return jsonify({"ok":True})
    d = request.get_json(silent=True) or {}
    db_delete_favorite(d.get("id",0)); return jsonify({"ok":True})

@app.route("/api/weather", methods=["POST"])
def weather_route():
    d = request.get_json(silent=True) or {}
    p = str(d.get("place","")).strip()
    if not p: return jsonify({"error":"missing_place"})
    return jsonify(get_weather(p))

@app.route("/api/places", methods=["POST"])
def places_route():
    d = request.get_json(silent=True) or {}
    p = str(d.get("place","")).strip()
    c = str(d.get("category","attractions"))
    if not p: return jsonify({"error":"missing_place"})
    return jsonify(get_places(p, c if c in ("hotels","attractions") else "attractions"))

@app.route("/api/route", methods=["POST"])
def route_route():
    d = request.get_json(silent=True) or {}
    s = str(d.get("start","")).strip(); t = str(d.get("destination","")).strip()
    if not s or not t: return jsonify({"error":"missing_location"})
    return jsonify(get_route(s, t))

@app.route("/api/rates", methods=["GET"])
def rates_route():
    base = (request.args.get("base") or "usd").lower()
    if base not in ("usd","eur","gbp","tzs","kes","ugx","zar"): base = "usd"
    r = currency_rates(base)
    if not r: return jsonify({"error":"rates_unavailable"}), 503
    keys = ["tzs","usd","eur","gbp","kes","ugx","zar","cny","inr","jpy","aed"]
    out = {k: r.get(k) for k in keys if k in r}
    return jsonify({"base": base.upper(), "rates": out,
                    "updated": datetime.utcnow().isoformat()+"Z"})

@app.route("/api/status")
def status():
    return jsonify({"version":"7.0","gemini": bool(GEMINI_API_KEY),
                    "groq": bool(GROQ_API_KEY), "prices": bool(load_prices()),
                    "conversations": len(conv_list(9999))})

@app.route("/health")
def health_check():
    return jsonify({"status": "ok", "version": "7.0"}), 200

@app.route("/robots.txt")
def robots_txt():
    host = request.host_url.rstrip("/")
    txt = f"User-agent: *\nAllow: /\nDisallow: /api/\n\nSitemap: {host}/sitemap.xml\n"
    return app.response_class(txt, mimetype="text/plain")

@app.route("/sitemap.xml")
def sitemap_xml():
    host = request.host_url.rstrip("/")
    pages = ["/", "/chat", "/about", "/contact", "/privacy"]
    urls = "".join(
        f"<url><loc>{host}{p}</loc><changefreq>weekly</changefreq>"
        f"<priority>{'1.0' if p=='/' else '0.7'}</priority></url>" for p in pages)
    xml = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
    return app.response_class(xml, mimetype="application/xml")

# ==================================================
# 12. CHAT APP PAGE
# ==================================================
PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<meta name="theme-color" content="#ffffff">
<title>Tanzania Tourism AI</title><meta name="google-site-verification" content="3ZkASbUkaqR8DZVfCnQ9LX0C3vtWQjgTukFl5CofiGY" />
<style>
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent;margin:0;padding:0}
:root{--bg:#fff;--bg2:#f7f9fb;--bg3:#eef2f5;--bg4:#e2e8ed;
--border:#dce3e8;--text:#1a2332;--text2:#6b7785;
--accent:#0a7a4e;--accent2:#086340;--accent-light:#e6f4ee;
--accent-glow:rgba(10,122,78,.15);--user:#e8f5ef;--bot:#f7f9fb;
--danger:#dc2626;--shadow:0 1px 3px rgba(0,0,0,.06)}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;
background:var(--bg);color:var(--text);height:100vh;height:100dvh;
overflow:hidden;display:flex;flex-direction:column;overscroll-behavior:none}
.sidebar{position:fixed;top:0;left:-100%;width:85%;max-width:340px;height:100%;
background:#fff;border-right:1px solid var(--border);z-index:100;
display:flex;flex-direction:column;transition:left .3s ease;box-shadow:8px 0 30px rgba(0,0,0,.15)}
.sidebar.open{left:0}
.sidebar-head{padding:calc(env(safe-area-inset-top) + 16px) 16px 16px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center}
.sidebar-head h3{font-size:15px;font-weight:600}
.sidebar-close{background:none;border:none;color:var(--text2);font-size:22px;cursor:pointer;padding:4px 8px;border-radius:6px}
.sidebar-close:active{background:var(--bg3)}
.conv-list{flex:1;overflow-y:auto;padding:8px}
.conv-item{display:flex;align-items:center;gap:10px;padding:12px 14px;border-radius:10px;cursor:pointer;margin-bottom:4px;font-size:13px;transition:background .15s}
.conv-item:active{background:var(--bg3)}
.conv-item.active{background:var(--accent-light);border-left:3px solid var(--accent)}
.conv-item .icon{font-size:16px;flex-shrink:0}
.conv-item .text{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:500}
.conv-item .del{background:none;border:none;color:var(--text2);font-size:16px;padding:4px;cursor:pointer;border-radius:4px;flex-shrink:0}
.conv-item .del:active{color:var(--danger);background:var(--bg3)}
.sidebar-foot{padding:14px;border-top:1px solid var(--border)}
.sidebar-foot button{width:100%;background:var(--accent);color:#fff;border:none;padding:12px;border-radius:10px;font-weight:600;cursor:pointer;font-family:inherit;font-size:14px}
.sidebar-foot button:active{background:var(--accent2)}
.overlay{position:fixed;top:0;left:0;right:0;bottom:0;background:rgba(0,0,0,.4);z-index:99;display:none;backdrop-filter:blur(2px)}
.overlay.show{display:block;animation:fadeIn .2s}
@keyframes fadeIn{from{opacity:0}to{opacity:1}}
.app-header{background:#fff;padding:calc(env(safe-area-inset-top) + 12px) 16px 14px;border-bottom:1px solid var(--border);flex-shrink:0;box-shadow:var(--shadow);z-index:20}
.header-top{display:flex;align-items:center;gap:12px}
.icon-btn{background:var(--bg2);border:1px solid var(--border);color:var(--text);width:38px;height:38px;border-radius:10px;display:flex;align-items:center;justify-content:center;font-size:18px;cursor:pointer;flex-shrink:0}
.icon-btn:active{transform:scale(.92);background:var(--bg3)}
.header-logo{width:44px;height:44px;background:linear-gradient(135deg,#0a7a4e,#10a37f);border-radius:12px;display:flex;align-items:center;justify-content:center;font-size:24px;box-shadow:0 4px 12px var(--accent-glow);flex-shrink:0}
.header-info{flex:1;min-width:0}
.header-title{font-size:16px;font-weight:700;display:flex;align-items:center;gap:6px}
.header-title .dot{width:7px;height:7px;background:#22c55e;border-radius:50%;box-shadow:0 0 6px #22c55e;animation:pulse 2s infinite}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.5}}
.header-subtitle{font-size:11px;color:var(--text2);margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.header-actions{display:flex;gap:6px;align-items:center}
.lang-picker{background:var(--bg2);border:1px solid var(--border);color:var(--text);padding:6px 10px;border-radius:10px;font-size:12px;font-weight:600;cursor:pointer;font-family:inherit;outline:none;max-width:110px}
.chat-wrap{flex:1;display:flex;flex-direction:column;overflow:hidden;position:relative}
.tab-content{display:flex;flex-direction:column;flex:1;overflow:hidden}
.tab-content.hidden{display:none}
.chat-area{flex:1;overflow-y:auto;padding:16px 12px 20px;scroll-behavior:smooth;-webkit-overflow-scrolling:touch}
.chat-area::-webkit-scrollbar{width:6px}
.chat-area::-webkit-scrollbar-thumb{background:var(--bg4);border-radius:3px}
.msg{max-width:88%;margin:0 auto 16px;display:flex;gap:10px;align-items:flex-start;animation:msgIn .3s ease-out}
@keyframes msgIn{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:translateY(0)}}
.msg.user{flex-direction:row-reverse}
.avatar{width:34px;height:34px;border-radius:10px;display:flex;align-items:center;justify-content:center;font-size:17px;flex-shrink:0;box-shadow:var(--shadow)}
.user .avatar{background:linear-gradient(135deg,#7c3aed,#a855f7);color:#fff}
.bot .avatar{background:linear-gradient(135deg,#0a7a4e,#10a37f);color:#fff}
.bubble{background:var(--user);padding:12px 16px;border-radius:16px;font-size:14.5px;line-height:1.65;white-space:pre-wrap;overflow-wrap:anywhere;border:1px solid var(--border);color:var(--text)}
.user .bubble{border-top-right-radius:4px}
.bot .bubble{border-top-left-radius:4px;background:var(--bot)}
.bubble .meta{display:flex;gap:6px;margin-top:10px;padding-top:10px;border-top:1px solid var(--border);flex-wrap:wrap}
.bubble .meta button{background:#fff;border:1px solid var(--border);color:var(--text2);font-size:11px;padding:5px 10px;border-radius:7px;cursor:pointer;font-weight:500}
.bubble .meta button:active{background:var(--bg3);color:var(--text)}
.options-box{max-width:88%;margin:0 auto 16px;display:flex;flex-direction:column;gap:8px}
.options-box .option-btn{background:#fff;border:1.5px solid var(--border);color:var(--text);padding:12px 14px;border-radius:12px;font-size:13.5px;text-align:left;cursor:pointer;font-family:inherit;font-weight:500;display:flex;align-items:center;gap:10px;box-shadow:var(--shadow)}
.options-box .option-btn:active{background:var(--accent-light);border-color:var(--accent);transform:scale(.98)}
.options-box .opt-icon{font-size:20px}
.typing-wrap{display:flex;gap:10px;align-items:flex-start;max-width:88%;margin:0 auto 16px}
.typing{display:flex;gap:5px;padding:14px 18px;background:var(--bot);border:1px solid var(--border);border-radius:16px;border-top-left-radius:4px}
.typing span{width:7px;height:7px;background:var(--accent);border-radius:50%;animation:bounce 1.2s infinite}
.typing span:nth-child(2){animation-delay:.15s}
.typing span:nth-child(3){animation-delay:.3s}
@keyframes bounce{0%,60%,100%{transform:translateY(0);opacity:.4}30%{transform:translateY(-7px);opacity:1}}
.welcome{text-align:center;padding:30px 16px}
.welcome-logo{width:72px;height:72px;background:linear-gradient(135deg,#0a7a4e,#10a37f);border-radius:20px;display:flex;align-items:center;justify-content:center;font-size:38px;margin:0 auto 18px;box-shadow:0 8px 24px var(--accent-glow)}
.welcome h1{font-size:22px;margin-bottom:8px;font-weight:700}
.welcome p{font-size:13.5px;color:var(--text2);margin-bottom:26px;max-width:400px;margin-left:auto;margin-right:auto;line-height:1.5}
.suggestions{display:grid;grid-template-columns:1fr 1fr;gap:10px;max-width:480px;margin:0 auto}
.sugg-card{background:#fff;border:1px solid var(--border);color:var(--text);padding:14px 12px;border-radius:12px;font-size:12.5px;text-align:left;cursor:pointer;line-height:1.4;display:flex;flex-direction:column;gap:4px;font-family:inherit;box-shadow:var(--shadow)}
.sugg-card:active{background:var(--accent-light);border-color:var(--accent);transform:scale(.97)}
.sugg-icon{font-size:20px}.sugg-title{font-weight:600}.sugg-sub{color:var(--text2);font-size:11px}
.input-area{padding:10px 12px calc(env(safe-area-inset-bottom) + 12px);background:#fff;border-top:1px solid var(--border);flex-shrink:0;z-index:10}
.input-wrap{max-width:900px;margin:0 auto;display:flex;align-items:flex-end;gap:8px;background:var(--bg2);border:1.5px solid var(--border);border-radius:16px;padding:6px 6px 6px 16px;transition:border-color .2s,box-shadow .2s}
.input-wrap:focus-within{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-glow)}
.input-wrap textarea{flex:1;background:transparent;border:none;color:var(--text);font-size:15px;font-family:inherit;padding:10px 0;resize:none;outline:none;max-height:140px;min-height:24px;line-height:1.4}
.input-wrap textarea::placeholder{color:var(--text2)}
.voice-btn,.send-btn{width:40px;height:40px;border-radius:12px;cursor:pointer;font-size:18px;flex-shrink:0;display:flex;align-items:center;justify-content:center}
.voice-btn{background:var(--bg2);border:1px solid var(--border);color:var(--text)}
.voice-btn.recording{background:var(--danger);border-color:var(--danger);color:#fff;animation:recording 1s infinite}
@keyframes recording{0%,100%{box-shadow:0 0 0 0 rgba(220,38,38,.6)}50%{box-shadow:0 0 0 8px rgba(220,38,38,0)}}
.send-btn{background:var(--accent);border:none;color:#fff;font-weight:600}
.send-btn:disabled{background:var(--bg4);cursor:not-allowed;opacity:.5}
.hint-text{text-align:center;font-size:10px;color:var(--text2);margin-top:6px}
.tab-bar{display:flex;background:#fff;border-top:1px solid var(--border);flex-shrink:0;padding-bottom:env(safe-area-inset-bottom);overflow-x:auto}
.tab-bar button{flex:1;min-width:56px;background:none;border:none;color:var(--text2);padding:10px 4px;font-size:10px;cursor:pointer;display:flex;flex-direction:column;align-items:center;gap:3px;font-weight:500;position:relative}
.tab-bar button .tab-icon{font-size:19px}
.tab-bar button.active{color:var(--accent)}
.tab-bar button.active::after{content:'';position:absolute;top:0;left:50%;transform:translateX(-50%);width:24px;height:3px;background:var(--accent);border-radius:0 0 3px 3px}
.panel-wrap{flex:1;overflow-y:auto;padding:16px 12px;background:var(--bg)}
.panel{max-width:900px;margin:0 auto;width:100%}
.panel h2{font-size:18px;margin-bottom:16px;display:flex;align-items:center;gap:8px}
.panel input,.panel select{width:100%;background:#fff;border:1.5px solid var(--border);color:var(--text);padding:14px;border-radius:12px;font-size:15px;margin-bottom:10px;outline:none;font-family:inherit}
.panel input:focus,.panel select:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-glow)}
.panel button.go{width:100%;background:var(--accent);border:none;color:#fff;padding:14px;border-radius:12px;font-size:14.5px;font-weight:600;cursor:pointer;margin-top:4px;box-shadow:0 4px 16px var(--accent-glow)}
.panel button.go:active{transform:scale(.98);background:var(--accent2)}
.result-box{margin-top:14px;background:#fff;border:1px solid var(--border);border-radius:12px;padding:14px;font-size:13.5px;line-height:1.8;box-shadow:var(--shadow)}
.result-box .item{padding:12px 0;border-bottom:1px solid var(--border)}
.result-box .item:last-child{border:none;padding-bottom:0}
.result-box .item b{color:var(--accent);display:block;margin-bottom:3px}
.result-box .item small{color:var(--text2)}
.result-box .item a{color:var(--accent);font-size:12.5px;text-decoration:none;display:inline-block;margin-top:4px;font-weight:500}
.result-box .error{color:var(--danger);padding:8px}
.forecast-row{display:grid;grid-template-columns:repeat(5,1fr);gap:6px;margin-top:14px}
.forecast-day{background:var(--bg2);border-radius:10px;padding:10px 6px;text-align:center;font-size:11.5px}
.forecast-day .day{font-weight:700;font-size:12px;color:var(--text)}
.forecast-day .temp{font-size:15px;font-weight:700;color:var(--accent);margin:4px 0}
.forecast-day .min{color:var(--text2);font-size:11px}
.forecast-day .rain{color:#2563eb;font-size:10.5px;margin-top:2px}
.rate-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:8px;margin-top:14px}
.rate-item{background:var(--bg2);border-radius:10px;padding:12px;text-align:center}
.rate-item .cur{font-weight:700;font-size:12px;color:var(--text2)}
.rate-item .val{font-size:16px;font-weight:700;color:var(--accent);margin-top:2px}
.toast{position:fixed;bottom:calc(80px + env(safe-area-inset-bottom));left:50%;transform:translateX(-50%);background:var(--text);color:#fff;padding:12px 20px;border-radius:12px;font-size:13px;z-index:200;opacity:0;transition:opacity .3s;pointer-events:none;font-weight:500;box-shadow:0 8px 24px rgba(0,0,0,.2)}
.toast.show{opacity:1}
.hidden{display:none !important}
</style>
</head>
<body>

<div class="overlay" id="overlay" onclick="closeSidebar()"></div>
<aside class="sidebar" id="sidebar">
  <div class="sidebar-head">
    <h3>💬 Conversations</h3>
    <button class="sidebar-close" onclick="closeSidebar()">✕</button>
  </div>
  <div class="conv-list" id="convList"></div>
  <div class="sidebar-foot">
    <button onclick="newConversation()">＋ New chat</button>
  </div>
</aside>

<header class="app-header">
  <div class="header-top">
    <button class="icon-btn" onclick="openSidebar()">☰</button>
    <div class="header-logo">🇹🇿</div>
    <div class="header-info">
      <div class="header-title"><span>Tanzania Tourism AI</span><span class="dot"></span></div>
      <div class="header-subtitle" id="headerSub">Real info only · 12 languages</div>
    </div>
    <div class="header-actions">
      <select class="lang-picker" id="langSelect" onchange="changeLang(this.value)">
        <option value="auto">🌐 Auto</option>
        <option value="sw">🇹🇿 SW</option><option value="en">🇬🇧 EN</option>
        <option value="fr">🇫🇷 FR</option><option value="es">🇪🇸 ES</option>
        <option value="de">🇩🇪 DE</option><option value="it">🇮🇹 IT</option>
        <option value="pt">🇵🇹 PT</option><option value="zh">🇨🇳 ZH</option>
        <option value="ar">🇸🇦 AR</option><option value="ru">🇷🇺 RU</option>
        <option value="ja">🇯🇵 JA</option><option value="ko">🇰🇷 KO</option>
        <option value="hi">🇮🇳 HI</option>
      </select>
    </div>
  </div>
</header>

<div class="chat-wrap">
  <div id="tabChat" class="tab-content">
    <div class="chat-area" id="chatArea"></div>
    <div class="input-area">
      <div class="input-wrap">
        <textarea id="msgInput" placeholder="Ask anything about Tanzania tourism..." rows="1" oninput="autoGrow(this)" onkeydown="onKeyDown(event)"></textarea>
        <button class="voice-btn" id="voiceBtn" onclick="toggleVoice()">🎤</button>
        <button class="send-btn" id="sendBtn" onclick="sendMessage()">➤</button>
      </div>
      <div class="hint-text">Enter to send · Shift+Enter for new line</div>
    </div>
  </div>

  <div id="tabPlaces" class="tab-content hidden">
    <div class="panel-wrap"><div class="panel">
      <h2>🏨 Hotels & Attractions</h2>
      <input id="placeName" placeholder="e.g. Arusha, Zanzibar">
      <select id="placeCat">
        <option value="attractions">Attractions</option>
        <option value="hotels">Hotels & Lodging</option>
      </select>
      <button class="go" onclick="findPlaces()">SEARCH</button>
      <div class="result-box" id="placesResult" style="display:none"></div>
    </div></div>
  </div>

  <div id="tabWeather" class="tab-content hidden">
    <div class="panel-wrap"><div class="panel">
      <h2>🌦️ Weather & 5-Day Forecast</h2>
      <input id="weatherPlace" placeholder="e.g. Moshi, Dar es Salaam">
      <button class="go" onclick="getWeather()">CHECK</button>
      <div class="result-box" id="weatherResult" style="display:none"></div>
    </div></div>
  </div>

  <div id="tabRoute" class="tab-content hidden">
    <div class="panel-wrap"><div class="panel">
      <h2>🚙 Plan Safari Route</h2>
      <input id="routeStart" placeholder="From where?">
      <input id="routeDest" placeholder="To where?">
      <button class="go" onclick="getRoute()">FIND ROUTE</button>
      <div class="result-box" id="routeResult" style="display:none"></div>
    </div></div>
  </div>

  <div id="tabRates" class="tab-content hidden">
    <div class="panel-wrap"><div class="panel">
      <h2>💱 Exchange Rates (to TZS)</h2>
      <select id="rateBase" onchange="getRates()">
        <option value="usd">USD → TZS</option>
        <option value="eur">EUR → TZS</option>
        <option value="gbp">GBP → TZS</option>
        <option value="kes">KES → TZS</option>
        <option value="zar">ZAR → TZS</option>
        <option value="cny">CNY → TZS</option>
      </select>
      <button class="go" onclick="getRates()">REFRESH</button>
      <div class="result-box" id="ratesResult" style="display:none"></div>
    </div></div>
  </div>

  <div id="tabMap" class="tab-content hidden">
    <div class="panel-wrap"><div class="panel">
      <h2>🗺️ Open in Google Maps</h2>
      <input id="mapSearch" placeholder="Search a place, e.g. Serengeti">
      <button class="go" onclick="openMap()">OPEN GOOGLE MAPS ↗</button>
      <div class="result-box">
        <p style="font-size:13.5px;color:var(--text2);line-height:1.7;padding:8px">
          Type any place in Tanzania (e.g. <em>Serengeti</em>, <em>Ngorongoro Crater</em>, <em>Stone Town</em>) and tap the button — Google Maps opens in a new tab with directions and search results.
        </p>
      </div>
    </div></div>
  </div>

  <div id="tabFav" class="tab-content hidden">
    <div class="panel-wrap"><div class="panel">
      <h2>⭐ Favorites</h2>
      <div id="favContent"></div>
    </div></div>
  </div>
</div>

<div class="tab-bar">
  <button class="active" onclick="switchTab('chat',this)"><span class="tab-icon">💬</span>Chat</button>
  <button onclick="switchTab('places',this)"><span class="tab-icon">🏨</span>Places</button>
  <button onclick="switchTab('weather',this)"><span class="tab-icon">🌦️</span>Weather</button>
  <button onclick="switchTab('route',this)"><span class="tab-icon">🚙</span>Safari</button>
  <button onclick="switchTab('rates',this)"><span class="tab-icon">💱</span>Rates</button>
  <button onclick="switchTab('map',this)"><span class="tab-icon">🗺️</span>Map</button>
  <button onclick="switchTab('fav',this)"><span class="tab-icon">⭐</span>Fav</button>
</div>

<div class="toast" id="toast"></div>

<script>
let currentLang = localStorage.getItem("ttai_lang") || "auto";
let currentConvId = localStorage.getItem("ttai_conv") || null;
let isSending = false;

document.addEventListener("DOMContentLoaded", async () => {
  document.getElementById("langSelect").value = currentLang;
  await loadConversations();
  if (currentConvId) await loadConversation(currentConvId);
  else renderWelcome();
});

function changeLang(l){ currentLang = l; localStorage.setItem("ttai_lang", l);
  showToast("🌐 " + (l === "auto" ? "Auto" : l.toUpperCase())); }
function autoGrow(el){ el.style.height = "24px"; el.style.height = Math.min(el.scrollHeight, 140) + "px"; }
function onKeyDown(e){ if (e.key === "Enter" && !e.shiftKey){ e.preventDefault(); sendMessage(); } }
function openSidebar(){ document.getElementById("sidebar").classList.add("open"); document.getElementById("overlay").classList.add("show"); }
function closeSidebar(){ document.getElementById("sidebar").classList.remove("open"); document.getElementById("overlay").classList.remove("show"); }

async function loadConversations(){
  try {
    const r = await fetch("/api/conversations");
    const rows = await r.json();
    const list = document.getElementById("convList");
    list.innerHTML = "";
    if (!rows.length){ list.innerHTML = '<div style="text-align:center;padding:20px;color:var(--text2);font-size:12px">No chats yet</div>'; return; }
    rows.forEach(c => {
      const item = document.createElement("div");
      item.className = "conv-item" + (c.id === currentConvId ? " active" : "");
      item.onclick = (e) => { if (e.target.classList.contains("del")) return; switchConversation(c.id); };
      const icon = document.createElement("span"); icon.className = "icon"; icon.textContent = "💬";
      const text = document.createElement("span"); text.className = "text"; text.textContent = c.title || "Untitled";
      const del = document.createElement("button"); del.className = "del"; del.textContent = "🗑";
      del.onclick = (e) => { e.stopPropagation(); deleteConversation(c.id); };
      item.appendChild(icon); item.appendChild(text); item.appendChild(del);
      list.appendChild(item);
    });
  } catch (e) { console.error(e); }
}

async function switchConversation(id){
  currentConvId = id; localStorage.setItem("ttai_conv", id);
  closeSidebar(); await loadConversation(id); await loadConversations();
}

async function loadConversation(id){
  try {
    const r = await fetch("/api/conversations/" + id);
    if (!r.ok){ currentConvId = null; localStorage.removeItem("ttai_conv"); renderWelcome(); return; }
    const d = await r.json();
    currentConvId = d.id; localStorage.setItem("ttai_conv", d.id);
    const area = document.getElementById("chatArea"); area.innerHTML = "";
    if (!d.messages || !d.messages.length){ renderWelcome(); return; }
    d.messages.forEach(m => appendMsg(m.role, m.content, false));
    area.scrollTop = area.scrollHeight;
  } catch (e){ console.error(e); currentConvId = null; localStorage.removeItem("ttai_conv"); renderWelcome(); }
}

async function newConversation(){
  try {
    const r = await fetch("/api/conversations", { method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({title: "New chat", lang: currentLang === "auto" ? "en" : currentLang}) });
    const d = await r.json();
    currentConvId = d.id; localStorage.setItem("ttai_conv", d.id);
    closeSidebar(); document.getElementById("chatArea").innerHTML = "";
    renderWelcome(); await loadConversations(); showToast("New chat started");
  } catch (e) { showToast("Failed to create chat"); }
}

async function deleteConversation(id){
  if (!confirm("Delete this chat?")) return;
  try {
    await fetch("/api/conversations/" + id, { method: "DELETE" });
    if (currentConvId === id){ currentConvId = null; localStorage.removeItem("ttai_conv"); document.getElementById("chatArea").innerHTML = ""; renderWelcome(); }
    await loadConversations(); showToast("Deleted");
  } catch (e) { showToast("Failed to delete"); }
}

function renderWelcome(){
  document.getElementById("chatArea").innerHTML = `
    <div class="welcome">
      <div class="welcome-logo">🇹🇿</div>
      <h1>Welcome to Tanzania Tourism AI</h1>
      <p>Ask me anything about Tanzania — parks, safaris, hotels, weather, routes. I only give real information.</p>
      <div class="suggestions">
        <button class="sugg-card" onclick="quickAsk('Tell me about Serengeti')"><span class="sugg-icon">🦁</span><span class="sugg-title">Serengeti</span><span class="sugg-sub">Wildlife & scenery</span></button>
        <button class="sugg-card" onclick="quickAsk('What is Ngorongoro Crater?')"><span class="sugg-icon">🦒</span><span class="sugg-title">Ngorongoro</span><span class="sugg-sub">Crater & wildlife</span></button>
        <button class="sugg-card" onclick="quickAsk('Tell me about Zanzibar')"><span class="sugg-icon">🏖️</span><span class="sugg-title">Zanzibar</span><span class="sugg-sub">Beaches & history</span></button>
        <button class="sugg-card" onclick="quickAsk('Best time to visit Tanzania')"><span class="sugg-icon">🌤️</span><span class="sugg-title">Best time</span><span class="sugg-sub">Seasons & weather</span></button>
      </div>
    </div>`;
}

function appendMsg(role, content, scroll=true, options=[]){
  const area = document.getElementById("chatArea");
  if (area.querySelector(".welcome")) area.innerHTML = "";
  const wrap = document.createElement("div"); wrap.className = "msg " + role;
  const av = document.createElement("div"); av.className = "avatar";
  av.textContent = role === "user" ? "👤" : "🇹🇿";
  const bub = document.createElement("div"); bub.className = "bubble";
  const txt = document.createElement("div"); txt.textContent = content; bub.appendChild(txt);
  if (role !== "user"){
    const meta = document.createElement("div"); meta.className = "meta";
    const copyB = document.createElement("button"); copyB.textContent = "📋 Copy";
    copyB.onclick = () => copyText(content);
    const favB = document.createElement("button"); favB.textContent = "⭐";
    favB.onclick = () => addFavorite(content);
    meta.appendChild(copyB); meta.appendChild(favB); bub.appendChild(meta);
  }
  wrap.appendChild(av); wrap.appendChild(bub); area.appendChild(wrap);
  if (options && options.length){
    const box = document.createElement("div"); box.className = "options-box";
    options.forEach(opt => {
      const b = document.createElement("button"); b.className = "option-btn";
      b.innerHTML = `<span class="opt-icon">${opt.icon}</span><span>${opt.label}</span>`;
      b.onclick = () => handleOption(opt.key, content);
      box.appendChild(b);
    });
    area.appendChild(box);
  }
  if (scroll) area.scrollTop = area.scrollHeight;
}

function showTyping(){
  const area = document.getElementById("chatArea");
  const w = document.createElement("div"); w.className = "typing-wrap"; w.id = "typing";
  w.innerHTML = `<div class="avatar" style="background:linear-gradient(135deg,#0a7a4e,#10a37f);color:#fff">🇹🇿</div>
    <div class="typing"><span></span><span></span><span></span></div>`;
  area.appendChild(w); area.scrollTop = area.scrollHeight;
}
function removeTyping(){ const el = document.getElementById("typing"); if (el) el.remove(); }

async function sendMessage(){
  if (isSending) return;
  const inp = document.getElementById("msgInput"); const q = inp.value.trim();
  if (!q) return;
  if (currentConvId){
    try { const check = await fetch("/api/conversations/" + currentConvId);
      if (!check.ok){ currentConvId = null; localStorage.removeItem("ttai_conv"); } }
    catch { currentConvId = null; localStorage.removeItem("ttai_conv"); }
  }
  if (!currentConvId){
    const r = await fetch("/api/conversations", { method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({title: q.substring(0,40), lang: currentLang === "auto" ? "en" : currentLang}) });
    const d = await r.json(); currentConvId = d.id; localStorage.setItem("ttai_conv", d.id);
  }
  appendMsg("user", q); inp.value = ""; inp.style.height = "24px";
  isSending = true; document.getElementById("sendBtn").disabled = true; showTyping();
  const lang = currentLang === "auto" ? null : currentLang;
  try {
    const r = await fetch("/api/chat", { method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({question: q, lang: lang, conv_id: currentConvId}) });
    const d = await r.json(); removeTyping();
    appendMsg("bot", d.answer || "No response.", true, d.options || []);
    if (d.conv_id && d.conv_id !== currentConvId){ currentConvId = d.conv_id; localStorage.setItem("ttai_conv", d.conv_id); }
    await loadConversations();
  } catch (e){ removeTyping(); appendMsg("bot", "Network error. Try again."); }
  finally { isSending = false; document.getElementById("sendBtn").disabled = false; }
}

function quickAsk(text){ document.getElementById("msgInput").value = text; sendMessage(); }

async function handleOption(key, question){
  appendMsg("user", "→ " + key); showTyping();
  try {
    const r = await fetch("/api/options", { method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({key: key, question: question, conv_id: currentConvId, lang: currentLang === "auto" ? "en" : currentLang}) });
    const d = await r.json(); removeTyping(); appendMsg("bot", d.answer || "No info.");
    await loadConversations();
  } catch { removeTyping(); appendMsg("bot", "Network error."); }
}

async function copyText(txt){
  try { await navigator.clipboard.writeText(txt); showToast("Copied"); }
  catch {
    const ta = document.createElement("textarea"); ta.value = txt;
    document.body.appendChild(ta); ta.select(); document.execCommand("copy");
    document.body.removeChild(ta); showToast("Copied");
  }
}
async function addFavorite(content){
  try {
    await fetch("/api/favorites", { method: "POST", headers: {"Content-Type":"application/json"},
      body: JSON.stringify({content: content}) });
    showToast("⭐ Saved");
  } catch { showToast("Failed"); }
}

function switchTab(name, btn){
  document.querySelectorAll(".tab-content").forEach(el => el.classList.add("hidden"));
  const id = "tab" + name.charAt(0).toUpperCase() + name.slice(1);
  document.getElementById(id).classList.remove("hidden");
  document.querySelectorAll(".tab-bar button").forEach(b => b.classList.remove("active"));
  btn.classList.add("active");
  if (name === "fav") loadFavorites();
  if (name === "rates") getRates();
}

async function loadFavorites(){
  const box = document.getElementById("favContent");
  try {
    const r = await fetch("/api/favorites"); const rows = await r.json();
    if (!rows.length){ box.innerHTML = `<div style="text-align:center;padding:40px;color:var(--text2)"><div style="font-size:48px;margin-bottom:12px">⭐</div><p>No favorites yet</p></div>`; return; }
    box.innerHTML = rows.map(f => `
      <div class="result-box" style="position:relative;margin-bottom:10px">
        <button onclick="delFav(${f.id})" style="position:absolute;top:8px;right:8px;background:none;border:none;color:var(--danger);font-size:18px;cursor:pointer">🗑</button>
        <div style="font-size:10px;color:var(--text2);margin-bottom:6px">${new Date(f.ts*1000).toLocaleString()}</div>
        <div style="font-size:13px;line-height:1.5;white-space:pre-wrap">${escapeHtml(f.content)}</div>
      </div>`).join("");
  } catch { box.innerHTML = "Error loading."; }
}
async function delFav(id){
  await fetch("/api/favorites", { method: "DELETE", headers: {"Content-Type":"application/json"},
    body: JSON.stringify({id: id}) });
  loadFavorites();
}
function escapeHtml(txt){ const d = document.createElement("div"); d.textContent = txt; return d.innerHTML; }

function showLoader(id){ const box = document.getElementById(id); box.style.display = "block";
  box.innerHTML = '<div style="text-align:center;padding:20px">Loading...</div>'; }

async function findPlaces(){
  const p = document.getElementById("placeName").value.trim();
  const c = document.getElementById("placeCat").value;
  if (!p) return; showLoader("placesResult");
  try {
    const r = await fetch("/api/places", { method: "POST", headers: {"Content-Type":"application/json"},
      body: JSON.stringify({place: p, category: c}) });
    const d = await r.json();
    const box = document.getElementById("placesResult");
    if (d.error){ box.innerHTML = `<div class="error">${d.error}</div>`; return; }
    if (!d.results || !d.results.length){ box.innerHTML = `<div class="error">No results.</div>`; return; }
    box.innerHTML = d.results.map(item => {
      const url = "https://www.google.com/maps/search/?api=1&query=" + encodeURIComponent(item.name + " " + p + " Tanzania");
      return `<div class="item"><b>${escapeHtml(item.name)}</b><small>${escapeHtml(item.type||"")}</small><br>
        <a href="${url}" target="_blank">📍 Open in Google Maps ↗</a></div>`;
    }).join("");
  } catch { document.getElementById("placesResult").innerHTML = `<div class="error">Network error</div>`; }
}

const WCODE = {0:"☀️ Clear",1:"🌤️ Mainly clear",2:"⛅ Partly cloudy",3:"☁️ Overcast",
  45:"🌫️ Fog",48:"🌫️ Fog",51:"🌦️ Drizzle",53:"🌦️ Drizzle",55:"🌦️ Drizzle",
  61:"🌧️ Rain",63:"🌧️ Rain",65:"🌧️ Heavy rain",71:"🌨️ Snow",73:"🌨️ Snow",75:"🌨️ Snow",
  80:"🌦️ Showers",81:"🌦️ Showers",82:"⛈️ Heavy showers",95:"⛈️ Thunder",96:"⛈️ Thunder",99:"⛈️ Thunder"};

async function getWeather(){
  const p = document.getElementById("weatherPlace").value.trim();
  if (!p) return; showLoader("weatherResult");
  try {
    const r = await fetch("/api/weather", { method: "POST", headers: {"Content-Type":"application/json"},
      body: JSON.stringify({place: p}) });
    const d = await r.json();
    const box = document.getElementById("weatherResult");
    if (d.error){ box.innerHTML = `<div class="error">${d.error}</div>`; return; }
    const w = d.weather;
    let html = `<b>📍 ${escapeHtml(d.place)}</b><br>
      🌡️ Temp: <b>${w.temperature_2m} °C</b><br>
      🤔 Feels: ${w.apparent_temperature} °C<br>
      💧 Humidity: ${w.relative_humidity_2m}%<br>
      🌬️ Wind: ${w.wind_speed_10m} km/h<br>
      🌧️ Rain: ${w.precipitation} mm`;
    if (d.daily && d.daily.time && d.daily.time.length){
      html += `<div style="margin-top:16px;font-weight:600;font-size:13px">5-day forecast</div><div class="forecast-row">`;
      for (let i=0; i<d.daily.time.length; i++){
        const dt = new Date(d.daily.time[i]);
        const day = dt.toLocaleDateString(undefined,{weekday:'short'});
        const max = d.daily.temperature_2m_max[i];
        const min = d.daily.temperature_2m_min[i];
        const rain = d.daily.precipitation_sum[i];
        const code = d.daily.weathercode[i];
        html += `<div class="forecast-day"><div class="day">${day}</div>
          <div style="font-size:16px">${(WCODE[code]||"").split(" ")[0]}</div>
          <div class="temp">${Math.round(max)}°</div>
          <div class="min">${Math.round(min)}°</div>
          <div class="rain">${rain>0?'💧'+rain+'mm':''}</div></div>`;
      }
      html += `</div>`;
    }
    box.innerHTML = html;
  } catch { document.getElementById("weatherResult").innerHTML = `<div class="error">Network error</div>`; }
}

async function getRoute(){
  const s = document.getElementById("routeStart").value.trim();
  const t = document.getElementById("routeDest").value.trim();
  if (!s || !t) return; showLoader("routeResult");
  try {
    const r = await fetch("/api/route", { method: "POST", headers: {"Content-Type":"application/json"},
      body: JSON.stringify({start: s, destination: t}) });
    const d = await r.json();
    const box = document.getElementById("routeResult");
    if (d.error){ box.innerHTML = `<div class="error">${d.error}</div>`; return; }
    box.innerHTML = `📏 Distance: <b>${d.distance_km} km</b><br>
      ⏱️ Duration: <b>${d.duration_minutes} min</b><br>
      <a href="${d.google_maps}" target="_blank" style="display:block;text-align:center;background:var(--accent);color:#fff;padding:12px;border-radius:10px;margin-top:12px;text-decoration:none;font-weight:600">OPEN IN GOOGLE MAPS ↗</a>`;
  } catch { document.getElementById("routeResult").innerHTML = `<div class="error">Network error</div>`; }
}

async function getRates(){
  const base = document.getElementById("rateBase").value;
  showLoader("ratesResult");
  try {
    const r = await fetch("/api/rates?base=" + encodeURIComponent(base));
    const d = await r.json();
    const box = document.getElementById("ratesResult");
    if (d.error){ box.innerHTML = `<div class="error">${d.error}</div>`; return; }
    const tzs = d.rates.tzs;
    if (!tzs){ box.innerHTML = `<div class="error">No TZS rate</div>`; return; }
    let html = `<div style="font-size:13px;color:var(--text2);margin-bottom:6px">1 ${d.base} = <b style="color:var(--accent);font-size:18px">${tzs.toLocaleString(undefined,{maximumFractionDigits:2})} TZS</b></div>`;
    html += `<div class="rate-grid">`;
    const names = {usd:"USD",eur:"EUR",gbp:"GBP",kes:"KES",ugx:"UGX",zar:"ZAR",cny:"CNY",inr:"INR",jpy:"JPY",aed:"AED"};
    for (const k in d.rates){
      if (k === "tzs") continue;
      const val = d.rates[k];
      const tzsVal = tzs / val;
      html += `<div class="rate-item"><div class="cur">1 ${names[k]||k.toUpperCase()}</div><div class="val">${tzsVal.toLocaleString(undefined,{maximumFractionDigits:0})} TZS</div></div>`;
    }
    html += `</div><div style="font-size:11px;color:var(--text2);margin-top:10px;text-align:center">Updated: ${new Date(d.updated).toLocaleString()}</div>`;
    box.innerHTML = html;
  } catch { document.getElementById("ratesResult").innerHTML = `<div class="error">Network error</div>`; }
}

function openMap(){
  const p = document.getElementById("mapSearch").value.trim();
  if (!p) return;
  const url = "https://www.google.com/maps/search/?api=1&query=" + encodeURIComponent(p + " Tanzania");
  window.open(url, "_blank", "noopener");
  showToast("Opening Google Maps...");
}

let recog = null, recording = false;
function initVoice(){
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR){ showToast("Voice not supported"); return false; }
  recog = new SR(); recog.continuous = false; recog.interimResults = true;
  recog.lang = getSpeechLang();
  recog.onresult = (e) => {
    let txt = "";
    for (let i = e.resultIndex; i < e.results.length; i++) txt += e.results[i][0].transcript;
    document.getElementById("msgInput").value = txt; autoGrow(document.getElementById("msgInput"));
  };
  recog.onerror = () => stopVoice(); recog.onend = () => stopVoice();
  return true;
}
function getSpeechLang(){
  const m = {sw:"sw-TZ",en:"en-US",fr:"fr-FR",es:"es-ES",de:"de-DE",it:"it-IT",pt:"pt-PT",
    zh:"zh-CN",ar:"ar-SA",ru:"ru-RU",ja:"ja-JP",ko:"ko-KR",hi:"hi-IN"};
  return m[currentLang] || "en-US";
}
function toggleVoice(){
  if (!recog && !initVoice()) return;
  if (recording) stopVoice();
  else {
    try { recog.lang = getSpeechLang(); recog.start(); recording = true;
      document.getElementById("voiceBtn").classList.add("recording"); showToast("🎤 Listening...");
    } catch { showToast("Could not start"); }
  }
}
function stopVoice(){
  if (recog && recording){ try { recog.stop(); } catch(e){} }
  recording = false; const b = document.getElementById("voiceBtn"); if (b) b.classList.remove("recording");
}

let toastTimer = null;
function showToast(msg){
  const el = document.getElementById("toast"); el.textContent = msg; el.classList.add("show");
  clearTimeout(toastTimer); toastTimer = setTimeout(() => el.classList.remove("show"), 2200);
}
</script>
</body>
</html>"""

@app.route("/chat")
def chat_page(): return PAGE

# ==================================================
# 13. START
# ==================================================
def find_free_port(ports=(5000,5001,5002,8000,8080,8888)):
    for p in ports:
        try:
            s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("0.0.0.0", p)); s.close(); return p
        except OSError: continue
    return None

def main():
    print("=" * 58)
    print("     TANZANIA TOURISM AI v7.0")
    print("     Home + Chat + About + Contact + Privacy")
    print("=" * 58)
    print("Gemini:", "✅" if GEMINI_API_KEY else "❌")
    print("Groq  :", "✅" if GROQ_API_KEY else "❌")
    print("DB    :", DB_PATH)
    print("Data  :", DATA_DIR)
    print("-" * 58)
    port = int(os.environ.get("PORT", 5000))
    print(f"🌐 Open: http://127.0.0.1:{port}")
    print("=" * 58)
    print("⏳ Inaanza... (usifunge app hii)")
    try:
        app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False, threaded=True)
    except Exception as e:
        print(f"❌ app.run() error: {e}")
        import traceback; traceback.print_exc()
    input("Bonyeza Enter kufunga...")

if __name__ == "__main__":
    try: main()
    except KeyboardInterrupt: print("\n👋 Bye!")
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback; traceback.print_exc()
        input("Bonyeza Enter kufunga...")
