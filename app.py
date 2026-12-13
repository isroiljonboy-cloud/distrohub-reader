"""DistroHub Reader — Telegram guruhlardan e'lon yig'uvchi kichik servis.

Faqat O'QIYDI: bu ilova foydalanuvchi hisobidan hech qachon xabar
yubormaydi, guruhlarga yozmaydi, hech narsani o'zgartirmaydi. U
uchta DistroHub guruhidan (@diller_distribyutor_uz, @dillerlar_uz,
@distribyutor_uzbekistan) so'nggi xabarlarni o'qib, ularni
GET /ads orqali, ish vakansiyalari manbalaridan (JOB_SOURCES)
GET /job-ads orqali JSON sifatida beradi. Rasmi bor e'lonlarning
rasmi media/ papkaga yuklanadi va GET /media orqali beriladi; faqat
eng katta o'lcham olinadi, video/hujjatlar o'tkazib yuboriladi.
GET /dialogs hisob dialoglari ro'yxatini (sarlavha/username/tur)
beradi — shaxsiy yozishmalar mazmuni chiqarilmaydi.

Kirish ma'lumotlari faqat muhit o'zgaruvchilaridan (env var) olinadi:
  API_ID, API_HASH, PHONE, ADS_TOKEN, TELETHON_SESSION (ixtiyoriy),
  SKIP_PHOTO_GROUPS (ixtiyoriy — rasm yuklanmaydigan guruhlar),
  JOB_SOURCES (ixtiyoriy — ish manbalari, vergul bilan; bo'lmasa
  kodda yozilgan ro'yxat ishlatiladi).
Hech qanday haqiqiy qiymat bu faylda yozilmaydi.

Ishga tushirish (lokal):  pip install -r requirements.txt
                            python app.py
Render: README.md ga qarang.
"""

import asyncio
import json
import os
import re
from datetime import datetime, timezone

from flask import Flask, jsonify, request, send_file
from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError
from telethon.sessions import StringSession

app = Flask(__name__)

GROUPS = [
    "@diller_distribyutor_uz",
    "@dillerlar_uz",
    "@distribyutor_uzbekistan",
]

# Ish vakansiyalari manbalari (kanallar va ochiq supergrouplar).
# JOB_SOURCES env var bilan almashtirish mumkin (vergul bilan ajratilgan
# username'lar, @ bilan yoki @siz).
DEFAULT_JOB_SOURCES = [
    "@BOR_ISH",
    "@Andijon_Asaka_ish",
    "@ISH_BOR_KERAK_TOSHKENT_ISHCHI",
    "@ishlar_kerak_bormi1",
    "@kunlik_ishlar_bormi",
    "@andijonda_ish_bor_vodiy",
    "@andijonda_namanganda_fargonada",
    "@ishlar_bormi_kerak",
    "@andijon_namangan_fargona_bor",
]
JOB_SOURCES = [
    "@" + s.strip().lstrip("@")
    for s in os.environ.get("JOB_SOURCES", "").split(",")
    if s.strip()
] or DEFAULT_JOB_SOURCES

# Maktab maslahatchisi suhbatiga tayyorgarlik manbalari: yangi biletlar
# va savollar shu guruh/kanallarda chiqadi. MASLAHATCHI_SOURCES env var
# bilan almashtirish mumkin. Hisob a'zo bo'lmagan manba errors ga tushadi,
# qolganlari baribir o'qiladi.
DEFAULT_MASLAHATCHI_SOURCES = [
    "@maktabmaslahatchilariUz",
    "@Maktabmaslahatchilaritest",
    "@maktabmaslahatchisiuz",
]
MASLAHATCHI_SOURCES = [
    "@" + s.strip().lstrip("@")
    for s in os.environ.get("MASLAHATCHI_SOURCES", "").split(",")
    if s.strip()
] or DEFAULT_MASLAHATCHI_SOURCES

# Har bir guruhdan bir poll da o'qiladigan xabarlar soni.
MESSAGES_PER_GROUP = 50
# Saqlanadigan e'lonlar soni (eng yangilari).
MAX_STORED_ADS = 300
# Ish e'lonlari keshi (9 manba x 50 xabar sig'ishi uchun kattaroq).
MAX_STORED_JOB_ADS = 600
# Saqlanadigan rasmlar soni (eng yangilari); oshib ketsa eng eskilari o'chadi.
MAX_PHOTOS = 300

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(BASE_DIR, "ads_cache.json")
JOB_STATE_FILE = os.path.join(BASE_DIR, "job_ads_cache.json")
MASLAHATCHI_STATE_FILE = os.path.join(BASE_DIR, "maslahatchi_cache.json")
PENDING_FILE = os.path.join(BASE_DIR, "login_pending.json")
SESSION_FILE = os.path.join(BASE_DIR, "session.session")
MEDIA_DIR = os.path.join(BASE_DIR, "media")
os.makedirs(MEDIA_DIR, exist_ok=True)

API_ID = os.environ.get("API_ID", "")
API_HASH = os.environ.get("API_HASH", "")
PHONE = os.environ.get("PHONE", "")
ADS_TOKEN = os.environ.get("ADS_TOKEN", "")
TELETHON_SESSION = os.environ.get("TELETHON_SESSION", "")
# Vergul bilan ajratilgan guruh username'lar (masalan "@dillerlar_uz,@x").
# Bu ro'yxatdagi guruhlarning rasmlari yuklanmaydi (faqat matn olinadi).
# Bir guruh "Copying and forwarding is not allowed" deb e'tiroz bildirsa,
# uning username'ini shu yerga qo'shing.
SKIP_PHOTO_GROUPS = {
    g.strip().lstrip("@").lower()
    for g in os.environ.get("SKIP_PHOTO_GROUPS", "").split(",")
    if g.strip()
}


# ---------------------------------------------------------------- helpers

def _load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _prune_media():
    """media/ da MAX_PHOTOS tadan ko'p rasm bo'lsa, eng eskilarini o'chiradi."""
    try:
        files = [
            os.path.join(MEDIA_DIR, f)
            for f in os.listdir(MEDIA_DIR)
            if f.lower().endswith(".jpg")
        ]
    except FileNotFoundError:
        return
    if len(files) <= MAX_PHOTOS:
        return
    files.sort(key=lambda p: os.path.getmtime(p))
    for path in files[: len(files) - MAX_PHOTOS]:
        try:
            os.remove(path)
        except OSError:
            pass


def _client(session_str=None):
    """TelegramClient yaratadi. Sessiya stringi env var orqali beriladi
    (Render diski vaqtincha). Login paytida kod so'ralgan sessiyaning
    o'zi ishlatilishi shart — Telegram kodni o'sha sessiyaga bog'laydi,
    boshqa sessiyada kod "muddati o'tgan" deb chiqadi."""
    if not API_ID or not API_HASH:
        raise RuntimeError("API_ID va API_HASH env var lar sozlanmagan")
    if session_str:
        session = StringSession(session_str)
    elif TELETHON_SESSION:
        session = StringSession(TELETHON_SESSION)
    else:
        session = StringSession()
    return TelegramClient(session, int(API_ID), API_HASH)


async def _fetch_from(sources, state_file, max_stored):
    """Berilgan manbalardan so'nggi xabarlarni o'qib, yangilarini
    keshga qo'shadi. Faqat o'qiydi — hech narsa yubormaydi.
    Rasmi bor xabarlarning rasmi (eng katta o'lcham) media/ ga yuklanadi;
    video/hujjatlar o'tkazib yuboriladi. Matnsiz, faqat rasmlik xabarlar
    ham e'lon sifatida saqlanadi (text = null). Bir manba xatosi
    qolganlarini to'xtatmaydi — errors ro'yxatiga yoziladi."""
    client = _client()
    await client.connect()
    try:
        if not await client.is_user_authorized():
            return {"authorized": False, "ads": [], "error": "not_authorized"}
        cache = _load_json(state_file, {"ads": []})
        seen = {(a["group"], a["message_id"]) for a in cache["ads"]}
        new_ads = []
        for group in sources:
            group_name = group.lstrip("@").lower()
            skip_photo = group_name in SKIP_PHOTO_GROUPS
            try:
                messages = await client.get_messages(group, limit=MESSAGES_PER_GROUP)
            except Exception as exc:  # noqa: BLE001 - bir guruh xatosi hammasini to'xtatmasin
                new_ads.append({"group": group, "error": str(exc)})
                continue
            for msg in messages:
                if not msg or (not msg.text and msg.photo is None):
                    continue  # matnsiz va rasmsiz (video/sticker/xizmat xabari) o'tkaziladi
                key = (group, msg.id)
                if key in seen:
                    continue
                seen.add(key)
                photo_file = None
                if msg.photo is not None and not skip_photo:
                    filename = f"{group_name}_{msg.id}.jpg"
                    path = os.path.join(MEDIA_DIR, filename)
                    try:
                        if not os.path.exists(path):
                            # Telethon rasmning eng katta o'lchamini yuklaydi.
                            await client.download_media(msg.photo, file=path)
                        if os.path.exists(path) and os.path.getsize(path) > 0:
                            photo_file = filename
                    except Exception:  # noqa: BLE001 - rasm yuklanmasa, matn baribir saqlanadi
                        photo_file = None
                sender = None
                try:
                    if msg.sender:
                        sender = getattr(msg.sender, "title", None) or \
                            " ".join(p for p in [getattr(msg.sender, "first_name", ""),
                                                 getattr(msg.sender, "last_name", "")] if p) or \
                            getattr(msg.sender, "username", None)
                except Exception:  # noqa: BLE001
                    sender = None
                new_ads.append({
                    "group": group,
                    "message_id": msg.id,
                    "date": msg.date.astimezone(timezone.utc).isoformat() if msg.date else None,
                    "text": msg.text,
                    "sender": sender,
                    "photo_file": photo_file,
                })
        real_ads = [a for a in new_ads if "message_id" in a]
        if real_ads:
            cache["ads"] = sorted(
                real_ads + cache["ads"],
                key=lambda a: a.get("date") or "",
                reverse=True,
            )[:max_stored]
            cache["updated_at"] = datetime.now(timezone.utc).isoformat()
            _save_json(state_file, cache)
        _prune_media()
        return {"authorized": True, "ads": cache["ads"], "new": len(real_ads),
                "errors": [a for a in new_ads if "error" in a]}
    finally:
        await client.disconnect()


async def _fetch_ads():
    return await _fetch_from(GROUPS, STATE_FILE, MAX_STORED_ADS)


async def _fetch_job_ads():
    return await _fetch_from(JOB_SOURCES, JOB_STATE_FILE, MAX_STORED_JOB_ADS)


async def _fetch_maslahatchi():
    return await _fetch_from(
        MASLAHATCHI_SOURCES, MASLAHATCHI_STATE_FILE, MAX_STORED_ADS
    )


async def _fetch_dialogs():
    """Hisob dialoglari ro'yxati: sarlavha, username, tur, o'qilmaganlar.
    Xabarlar mazmuni chiqarilmaydi."""
    client = _client()
    await client.connect()
    try:
        if not await client.is_user_authorized():
            return {"authorized": False, "dialogs": []}
        dialogs = []
        async for dialog in client.iter_dialogs(limit=200):
            entity = dialog.entity
            if dialog.is_user:
                dtype = "user"
            elif getattr(entity, "megagroup", False):
                dtype = "supergroup"
            elif dialog.is_channel:
                dtype = "channel"
            else:
                dtype = "group"
            dialogs.append({
                "title": dialog.title or dialog.name,
                "username": getattr(entity, "username", None),
                "type": dtype,
                "unread_count": dialog.unread_count,
            })
        return {"authorized": True, "dialogs": dialogs}
    finally:
        await client.disconnect()


def _public_ads(ads):
    """Keshdagi e'lonlarga photo_url qo'shib qaytaradi. photo_url faqat
    rasm fayli hali media/ da mavjud bo'lsa to'ldiriladi, aks holda null."""
    out = []
    for ad in ads:
        item = dict(ad)
        photo_file = ad.get("photo_file")
        if photo_file and os.path.isfile(os.path.join(MEDIA_DIR, photo_file)):
            item["photo_url"] = (
                f"{request.host_url.rstrip('/')}/media/{photo_file}?token={ADS_TOKEN}"
            )
        else:
            item["photo_url"] = None
        out.append(item)
    return out


# ---------------------------------------------------------------- routes

@app.route("/health")
def health():
    return jsonify({"ok": True, "time": datetime.now(timezone.utc).isoformat()})


@app.route("/")
def index():
    authorized = False
    try:
        authorized = asyncio.run(_is_authorized())
    except Exception:  # noqa: BLE001
        authorized = False
    cache = _load_json(STATE_FILE, {"ads": []})
    try:
        photo_count = len([f for f in os.listdir(MEDIA_DIR) if f.lower().endswith(".jpg")])
    except FileNotFoundError:
        photo_count = 0
    return f"""<!doctype html>
<html lang="uz"><head><meta charset="utf-8"><title>DistroHub Reader</title></head>
<body style="font-family:sans-serif;max-width:640px;margin:40px auto;padding:0 16px">
<h1>DistroHub Reader</h1>
<p>Holati: <b>{'ulangan ✅' if authorized else 'ulanmagan — avval login qiling'}</b></p>
<p>Keshda e'lonlar: <b>{len(cache.get('ads', []))}</b> ta</p>
<p>Saqlangan rasmlar: <b>{photo_count}</b> ta</p>
<p>Yangilangan: {cache.get('updated_at', '—')}</p>
<h2>Login (bir marta)</h2>
<form method="post" action="/login/start">
  <label>Telefon (+998...): <input name="phone" value="{PHONE}" required></label>
  <button type="submit">Kodni yuborish</button>
</form>
<form method="post" action="/login/confirm">
  <label>Kod: <input name="code" required></label>
  <label>Ikki bosqichli parol (agar yoqilgan bo'lsa): <input name="password" type="password"></label>
  <button type="submit">Tasdiqlash</button>
</form>
<p><a href="/ads">/ads</a> — DistroHub e'lonlari JSON (token kerak)</p>
<p><a href="/job-ads">/job-ads</a> — ish vakansiyalari JSON (token kerak)</p>
<p><a href="/dialogs">/dialogs</a> — dialoglar ro'yxati (token kerak)</p>
</body></html>"""


async def _is_authorized():
    client = _client()
    await client.connect()
    try:
        return await client.is_user_authorized()
    finally:
        await client.disconnect()


@app.route("/login/start", methods=["POST"])
def login_start():
    phone = request.form.get("phone") or PHONE
    if not phone:
        return jsonify({"ok": False, "error": "phone kerak"}), 400

    async def _send():
        client = _client()
        await client.connect()
        try:
            sent = await client.send_code_request(phone)
            return sent.phone_code_hash, client.session.save()
        finally:
            await client.disconnect()

    try:
        phone_code_hash, pending_session = asyncio.run(_send())
    except Exception as exc:  # noqa: BLE001
        return jsonify({"ok": False, "error": str(exc)}), 500
    _save_json(
        PENDING_FILE,
        {
            "phone": phone,
            "phone_code_hash": phone_code_hash,
            "session": pending_session,
        },
    )
    return jsonify({"ok": True, "message": "Kod Telegram'ga yuborildi. /login/confirm ga kodni yuboring."})


@app.route("/login/confirm", methods=["POST"])
def login_confirm():
    code = request.form.get("code", "").strip()
    password = request.form.get("password", "")
    pending = _load_json(PENDING_FILE, {})
    phone = pending.get("phone") or PHONE
    phone_code_hash = pending.get("phone_code_hash")
    pending_session = pending.get("session")
    if not code or not phone_code_hash:
        return jsonify({"ok": False, "error": "avval /login/start orqali kod so'rang"}), 400

    async def _confirm():
        client = _client(pending_session)
        await client.connect()
        try:
            try:
                await client.sign_in(phone, code, phone_code_hash=phone_code_hash)
            except SessionPasswordNeededError:
                if not password:
                    raise RuntimeError(
                        "Ikki bosqichli parol kerak — parolni ham yozib qayta yuboring"
                    )
                await client.sign_in(password=password)
            me = await client.get_me()
            session_str = client.session.save()
            return me, session_str
        finally:
            await client.disconnect()

    try:
        me, session_str = asyncio.run(_confirm())
    except Exception as exc:  # noqa: BLE001
        return jsonify({"ok": False, "error": str(exc)}), 500
    try:
        os.remove(PENDING_FILE)
    except FileNotFoundError:
        pass
    name = " ".join(p for p in [getattr(me, "first_name", ""), getattr(me, "last_name", "")] if p)
    return f"""<!doctype html>
<html lang="uz"><head><meta charset="utf-8"><title>Login yakunlandi</title></head>
<body style="font-family:sans-serif;max-width:640px;margin:40px auto;padding:0 16px">
<h1>Ulandi ✅</h1>
<p>Hisob: <b>{name}</b> (@{getattr(me, 'username', '')})</p>
<p>Endi bu sessiya stringini Render'da <b>TELETHON_SESSION</b> env var ga
qo'ying va servisni qayta deploy qiling (README.md 5-qadam).</p>
<textarea rows="6" style="width:100%">{session_str}</textarea>
<p><a href="/">Bosh sahifa</a></p>
</body></html>"""


def _check_token():
    token = request.args.get("token", "")
    return bool(ADS_TOKEN) and token == ADS_TOKEN


def _ads_response(fetch_fn):
    if not _check_token():
        return jsonify({"ok": False, "error": "forbidden"}), 403
    try:
        result = asyncio.run(fetch_fn())
    except Exception as exc:  # noqa: BLE001
        return jsonify({"ok": False, "error": str(exc)}), 500
    if not result.get("authorized"):
        return jsonify({"ok": False, "error": "not_authorized",
                        "hint": "avval / sahifasidan login qiling"}), 401
    return jsonify({"ok": True, "updated_at": datetime.now(timezone.utc).isoformat(),
                    "count": len(result["ads"]), "new": result.get("new", 0),
                    "errors": result.get("errors", []),
                    "ads": _public_ads(result["ads"])})


@app.route("/ads")
def ads():
    return _ads_response(_fetch_ads)


@app.route("/job-ads")
def job_ads():
    return _ads_response(_fetch_job_ads)


@app.route("/maslahatchi")
def maslahatchi():
    return _ads_response(_fetch_maslahatchi)


@app.route("/dialogs")
def dialogs():
    if not _check_token():
        return jsonify({"ok": False, "error": "forbidden"}), 403
    try:
        result = asyncio.run(_fetch_dialogs())
    except Exception as exc:  # noqa: BLE001
        return jsonify({"ok": False, "error": str(exc)}), 500
    if not result.get("authorized"):
        return jsonify({"ok": False, "error": "not_authorized",
                        "hint": "avval / sahifasidan login qiling"}), 401
    return jsonify({"ok": True, "count": len(result["dialogs"]),
                    "dialogs": result["dialogs"]})


@app.route("/media/<filename>")
def media(filename):
    """Saqlangan e'lon rasmini beradi. Faqat ADS_TOKEN bilan ochiladi."""
    token = request.args.get("token", "")
    if not ADS_TOKEN or token != ADS_TOKEN:
        return jsonify({"ok": False, "error": "forbidden"}), 403
    # Yo'l orqali chiqib ketishning oldini olish: faqat oddiy .jpg nomlar.
    if not re.fullmatch(r"[A-Za-z0-9_\-]+\.jpg", filename):
        return jsonify({"ok": False, "error": "not_found"}), 404
    path = os.path.join(MEDIA_DIR, filename)
    if not os.path.isfile(path):
        return jsonify({"ok": False, "error": "not_found"}), 404
    return send_file(path, mimetype="image/jpeg")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port)
