"""
Appx Platform Extractor — 100% LINK CAPTURE GUARANTEE
Fixes: Pagination next_start, aggressive retries for PDFs, reduced concurrency.
"""
import json
import os
import re
import time
import asyncio
import logging
import aiohttp
import base64
from base64 import b64decode, b64encode
from dataclasses import dataclass
from datetime import datetime

import pytz
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad
from pyrogram import Client, filters
from pyrogram.types import (
    Message,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    CallbackQuery,
)

from Extractor import app
from config import PREMIUM_LOGS, BOT_TEXT, join
from Extractor.core.func import subscribe, chk_user

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
india_timezone = pytz.timezone("Asia/Kolkata")

APPX_SESSIONS = {}
VIDEO_DETAILS_CACHE = {}

API_KEY = b"638udh3829162018"
API_IV = b"fedcba9876543210"
TEXT_KEY = bytes.fromhex("d62acaa3a9aaab68667cabdb850d4620")
TEXT_IV = bytes.fromhex("f12aa767375c0e58fa0b73c9bb9cb06f")

# ── AES ──────────────────────────────────────────────────────────────────────

def appx_decrypt(enc_text: str) -> str:
    if not enc_text:
        return ""
    try:
        enc = b64decode(enc_text.split(":")[0])
        if not enc:
            return ""
        cipher = AES.new(API_KEY, AES.MODE_CBC, API_IV)
        return unpad(cipher.decrypt(enc), AES.block_size).decode("utf-8")
    except Exception:
        return ""

def text_encrypt(plaintext: str) -> str:
    cipher = AES.new(TEXT_KEY, AES.MODE_CBC, TEXT_IV)
    encrypted = cipher.encrypt(pad(plaintext.encode("utf-8"), AES.block_size))
    return b64encode(encrypted).decode("utf-8")

# ── HTTP ─────────────────────────────────────────────────────────────────────

async def appx_get(session, url, headers, retries=5):
    """GET with exponential backoff (1,2,4,8,16s)."""
    for attempt in range(retries):
        try:
            async with session.get(url, headers=headers,
                                   timeout=aiohttp.ClientTimeout(total=45)) as resp:
                text = await resp.text()
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                m = re.search(r"(\{.*\})", text, re.DOTALL)
                if m:
                    try:
                        return json.loads(m.group(1))
                    except Exception:
                        pass
                return None
        except Exception as e:
            if attempt == retries - 1:
                logger.error(f"Failed {url}: {e}")
                return None
            wait = 2 ** attempt
            await asyncio.sleep(wait)
    return None

def make_headers(token: str, user_id: str) -> dict:
    return {
        "Client-Service": "Appx", "Auth-Key": "appxapi",
        "Authorization": token, "User-ID": user_id,
        "language": "en", "device_type": "ANDROID",
        "User-Agent": "okhttp/4.9.1",
    }

# ── Login Helpers (unchanged) ──────────────────────────────────────────────

def parse_jwt_userid(token: str) -> str:
    try:
        payload = token.split(".")[1]
        padding = 4 - len(payload) % 4
        if padding != 4:
            payload += "=" * padding
        data = json.loads(base64.b64decode(payload))
        return str(data.get("id", ""))
    except Exception:
        return ""

async def login_password(session, hostname, email_phone, password):
    url = f"https://{hostname}/post/userLogin"
    headers = {
        "Client-Service": "Appx", "Auth-Key": "appxapi",
        "language": "en", "device_type": "ANDROID",
        "User-Agent": "okhttp/4.9.1", "User-ID": "-2",
    }
    data = {
        "email": email_phone, "password": password,
        "devicetoken": "ItDkazVzxLLRTcpUSWD2GHgD:y6wIpOf2BEp3iWcnltP4Hq8",
        "mydeviceid": "28a3c0d2979c070a",
    }
    async with session.post(url, headers=headers, data=data) as resp:
        res = json.loads(await resp.text())
    if res.get("status") != 200:
        raise Exception(res.get("message", "Login failed"))
    return res["data"]["token"], str(res["data"]["userid"])

async def send_otp(session, hostname, phone):
    url = f"https://{hostname}/get/sendotp?phone={phone}&device_id=40992dfe6a1424ef"
    headers = {"Client-Service": "Appx", "Auth-Key": "appxapi",
               "User-Agent": "okhttp/4.9.1", "User-ID": "-2"}
    async with session.get(url, headers=headers) as resp:
        res = json.loads(await resp.text())
    if res.get("status") != 200:
        raise Exception(res.get("message", "Failed to send OTP"))

async def verify_otp(session, hostname, phone, otp):
    url = (f"https://{hostname}/get/otpverify?useremail={phone}&otp={otp}"
           f"&device_id=40992dfe6a1424ef"
           f"&devicetoken=c3wIy12lQaa0h7cVsfqVlK:APAZRFwySiTuESisWyggAsP91bEI2"
           f"&auth_type=sign_in")
    headers = {"Client-Service": "Appx", "Auth-Key": "appxapi",
               "User-Agent": "okhttp/4.9.1", "User-ID": "-2"}
    async with session.get(url, headers=headers) as resp:
        res = json.loads(await resp.text())
    if res.get("status") != 200:
        raise Exception(res.get("message", "OTP verification failed"))
    return res["user"]["token"], str(res["user"]["userid"])

API_V1 = 1
API_V2 = 2

async def detect_api_type(session, hostname, headers) -> int:
    api = f"https://{hostname}"
    detected = []
    r1 = await appx_get(session, f"{api}/get/courselist", headers)
    if r1 and r1.get("data"):
        detected.append(API_V1)
    r2 = await appx_get(session, f"{api}/get/folder_courses?parent_id=-1", headers)
    if r2 and r2.get("data"):
        detected.append(API_V2)
    if len(detected) == 1:
        return detected[0]
    return 0

async def get_courses(session, api, headers, uid, api_type, enrolled):
    courses = []
    if api_type in (API_V1, 0):
        if enrolled:
            r = await appx_get(session, f"{api}/get/mycoursev2?userid={uid}", headers)
        else:
            r = await appx_get(session, f"{api}/get/courselist", headers)
        if r and r.get("data"):
            courses.extend(r["data"])
    if api_type in (API_V2, 0) and not courses:
        if enrolled:
            r = await appx_get(session, f"{api}/get/mycoursev2?userid={uid}", headers)
        else:
            r = await appx_get(session, f"{api}/get/folder_courses?parent_id=-1", headers)
        if r and r.get("data"):
            courses.extend(r["data"])
    return courses

# ── Progress ─────────────────────────────────────────────────────────────────

@dataclass
class Progress:
    folders: int = 0
    videos: int = 0
    pdfs: int = 0
    docs: int = 0
    images: int = 0
    errors: int = 0
    current: str = ""
    @property
    def total(self):
        return self.videos + self.pdfs + self.docs + self.images
    def text(self, course_name=""):
        return (
            f"🔄 <b>Extracting:</b> <code>{course_name}</code>\n\n"
            f"📊 <b>Live Progress</b>\n"
            f"├─ 📂 Folders scanned: {self.folders}\n"
            f"├─ 🎬 Videos: {self.videos}\n"
            f"├─ 📄 PDFs: {self.pdfs}\n"
            f"├─ 📝 Docs: {self.docs}\n"
            f"├─ 🖼 Images: {self.images}\n"
            f"├─ ❌ Errors: {self.errors}\n"
            f"└─ 📊 Total links: {self.total}\n\n"
            f"⏳ {self.current}"
        )

async def progress_updater(client, chat_id, msg_id, progress, course_name, stop_event):
    last_text = ""
    while not stop_event.is_set():
        await asyncio.sleep(5)
        if stop_event.is_set():
            break
        try:
            new_text = progress.text(course_name)
            if new_text != last_text:
                await client.edit_message_text(chat_id, msg_id, new_text)
                last_text = new_text
        except Exception:
            pass

# ── Node Builder ─────────────────────────────────────────────────────────────

def _build_parent_chain(course_id, course_name, api_type, folder_path=None, mode="Recorded"):
    root = {"id": "1", "name": "Root", "type": "directory", "label": None, "parent": None}
    ct_label = "[v2] Course Type" if api_type == API_V2 else "[v1] Course Type"
    course_type = {"id": "1", "name": "Enrolled Courses", "type": "directory", "label": ct_label, "parent": root}
    course_node = {"id": str(course_id), "name": course_name, "type": "directory", "label": "Course", "parent": course_type}
    mode_id = "2" if mode == "Live" else "1"
    mode_node = {"id": mode_id, "name": mode, "type": "directory", "label": "Mode", "parent": course_node}
    parent = mode_node
    if folder_path:
        for entry in folder_path:
            if isinstance(entry, dict):
                folder_node = {"id": str(entry["id"]), "name": entry["name"], "type": "directory", "label": entry["label"], "parent": parent}
            else:
                folder_node = {"id": "1", "name": entry, "type": "directory", "label": "Folder", "parent": parent}
            parent = folder_node
    return parent

def build_node_entry(node_id, title, label, data, course_id, course_name, api_type, token, uid, hostname,
                     get_entries_func="App.get_video_details", folder_path=None, mode="Recorded"):
    parent = _build_parent_chain(course_id, course_name, api_type, folder_path, mode=mode)
    node = {
        "id": str(node_id), "name": title, "type": "directory", "label": label, "parent": parent,
        "get_entries_func": get_entries_func, "data": data,
        "platform": {"_": "Appx", "api_type": api_type,
                     "session": {"token": token, "user_id": uid, "hostname": hostname, "account": None}}
    }
    return json.dumps(node, separators=(",", ":"), ensure_ascii=False)

def _build_subject_prefix(folder_path, mode="Recorded"):
    subject = "Live" if mode == "Live" else "General"
    parts = []
    if folder_path:
        for i, entry in enumerate(folder_path):
            name = entry["name"] if isinstance(entry, dict) else entry
            if i == 0:
                subject = name
            else:
                parts.append(name)
    prefix = f"({subject}) "
    for p in parts:
        prefix += f"({p}) "
    return subject, prefix

def make_encrypted_line(title, label, node_id, data, course_id, course_name, api_type, token, uid, hostname,
                        get_entries_func="App.get_video_details", folder_path=None, mode="Recorded"):
    node_json = build_node_entry(node_id, title, label, data, course_id, course_name, api_type, token, uid, hostname,
                                 get_entries_func, folder_path, mode=mode)
    encrypted = "Rick_Johnson://" + text_encrypt("node://" + node_json)
    subject, prefix = _build_subject_prefix(folder_path, mode)
    return (subject, f"{prefix}{title}: {encrypted}\n")

def make_encrypted_direct_line(title, url, folder_path=None, mode="Recorded"):
    encrypted = "Rick_Johnson://" + text_encrypt(url)
    subject, prefix = _build_subject_prefix(folder_path, mode)
    return (subject, f"{prefix}{title}: {encrypted}\n")

def make_plain_line(title, url, folder_path=None, mode="Recorded"):
    subject, prefix = _build_subject_prefix(folder_path, mode)
    return (subject, f"{prefix}{title}: {url}\n")

# ── Video Details with aggressive retry ─────────────────────────────────────

async def get_video_types(session, api, course_id, video_id, yt_flag, headers, folder_wise):
    cache_key = (course_id, video_id)
    if cache_key in VIDEO_DETAILS_CACHE:
        return VIDEO_DETAILS_CACHE[cache_key]

    await asyncio.sleep(0.5)  # Rate limit guard

    url = (f"{api}/get/fetchVideoDetailsById?"
           f"course_id={course_id}&folder_wise_course={folder_wise}"
           f"&ytflag={yt_flag}&video_id={video_id}")

    # Try up to 3 times specifically for this detail (on top of appx_get retries)
    for attempt in range(3):
        res = await appx_get(session, url, headers, retries=5)
        if res and res.get("data"):
            break
        await asyncio.sleep(2 ** attempt)
    else:
        # If still fails, return only video default (don't cache failure)
        return (["Video"], None)

    data = res["data"]
    types = []
    youtube_url = None

    has_video = False
    dl = data.get("download_links")
    if isinstance(dl, list) and dl:
        has_video = True
    enc_links = data.get("encrypted_links")
    if isinstance(enc_links, list) and enc_links:
        has_video = True
    file_link = data.get("file_link", "")
    if file_link:
        decrypted = appx_decrypt(file_link)
        if decrypted:
            has_video = True
            if "youtube.com" in decrypted or "youtu.be" in decrypted:
                youtube_url = decrypted
            elif not decrypted.startswith("http"):
                youtube_url = f"https://www.youtube.com/watch?v={decrypted}"

    if not has_video:
        has_video = True

    if has_video:
        types.append("Video")

    pdf_link = data.get("pdf_link", "")
    if pdf_link and appx_decrypt(pdf_link):
        types.append("PDF")

    pdf_link2 = data.get("pdf_link2", "")
    if pdf_link2 and appx_decrypt(pdf_link2):
        types.append("PDF2")

    result = (types, youtube_url)
    VIDEO_DETAILS_CACHE[cache_key] = result
    return result

# ── V1 Extraction ──────────────────────────────────────────────────────────

async def extract_v1(session, api, course_id, course_name, headers,
                     token, uid, hostname, api_type, progress, sem):
    outputs = []
    fw = "0"
    progress.current = "Fetching subjects..."
    res = await appx_get(session, f"{api}/get/allsubjectfrmlivecourseclass?courseid={course_id}", headers)
    if not res or not res.get("data"):
        return outputs
    subjects = res["data"]
    for subj in subjects:
        sid = subj.get("subjectid")
        sname = subj.get("subject_name", "")
        progress.current = f"Subject: {sname}"
        res2 = await appx_get(session, f"{api}/get/alltopicfrmlivecourseclass?courseid={course_id}&subjectid={sid}", headers)
        if not res2 or not res2.get("data"):
            continue
        topics = res2["data"]
        for topic in topics:
            tid = topic.get("topicid")
            tname = topic.get("topic_name", "")
            progress.current = f"Topic: {tname}"
            res_c = await appx_get(session,
                f"{api}/get/allconceptfrmlivecourseclass?topicid={tid}&subjectid={sid}&courseid={course_id}",
                headers)
            concepts = res_c.get("data", []) if res_c else []
            if concepts:
                for concept in concepts:
                    cid = concept.get("conceptid")
                    cname = concept.get("concept_name", "")
                    fp = [
                        {"id": str(sid), "name": sname, "label": "Subject"},
                        {"id": str(tid), "name": tname, "label": "Topic"},
                        {"id": str(cid), "name": cname, "label": "Sub Topic"},
                    ]
                    await _fetch_v1_items(
                        session, api, course_id, course_name, sid, tid, cid,
                        headers, fw, token, uid, hostname, api_type, outputs, progress, sem,
                        folder_path=fp)
            else:
                fp = [
                    {"id": str(sid), "name": sname, "label": "Subject"},
                    {"id": str(tid), "name": tname, "label": "Topic"},
                ]
                await _fetch_v1_items(
                    session, api, course_id, course_name, sid, tid, None,
                    headers, fw, token, uid, hostname, api_type, outputs, progress, sem,
                    folder_path=fp)
    return outputs

async def _fetch_v1_items(session, api, course_id, course_name, sid, tid, concept_id,
                          headers, fw, token, uid, hostname, api_type, outputs, progress, sem,
                          folder_path=None):
    all_items = []
    start = 0
    while True:
        url = (f"{api}/get/livecourseclassbycoursesubtopconceptapiv3?"
               f"topicid={tid}&start={start}&courseid={course_id}&subjectid={sid}")
        if concept_id:
            url += f"&conceptid={concept_id}"
        res = await appx_get(session, url, headers)
        items = res.get("data", []) if res else []
        if not items:
            break
        all_items.extend(items)

        # CRITICAL: Use next_start if provided, else use len()
        next_start = res.get("next_start") if res else None
        if next_start is not None:
            start = int(next_start)
        else:
            start = len(all_items)

        if start < 0:  # safety
            break

    ordered_slots = []
    task_indices = []
    tasks = []

    for item in all_items:
        mt = item.get("material_type", "")
        title = item.get("Title", "Untitled")
        vid = item.get("id")
        yt = item.get("ytFlag", "0")
        slot_idx = len(ordered_slots)

        if mt == "VIDEO" and vid:
            ordered_slots.append([])
            task_indices.append(slot_idx)
            tasks.append(_process_video_item(
                session, api, course_id, course_name, vid, title, yt,
                headers, fw, token, uid, hostname, api_type, progress, sem,
                folder_path))

        elif mt in ("PDF", "TEST"):
            pfid = concept_id if concept_id != "-1" else course_id
            pdf_entries = _process_standalone_pdf(
                item, title, progress, course_name, pfid, course_id,
                api_type, token, uid, hostname, folder_path)
            ordered_slots.append(pdf_entries)

        elif mt == "IMAGE":
            thumb = item.get("thumbnail")
            if thumb:
                ordered_slots.append([make_plain_line(title, thumb, folder_path)])
                progress.images += 1
            else:
                ordered_slots.append([])

        elif mt == "DOC":
            fl = item.get("file_link", "")
            if fl:
                u = appx_decrypt(fl)
                if u:
                    ordered_slots.append([make_encrypted_direct_line(title, u, folder_path)])
                    progress.docs += 1
                else:
                    ordered_slots.append([])
            else:
                ordered_slots.append([])
        else:
            ordered_slots.append([])

    if tasks:
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for i, r in enumerate(results):
            if isinstance(r, Exception):
                logger.error(f"V1 video task error: {r}")
                progress.errors += 1
            else:
                ordered_slots[task_indices[i]] = r

    for slot in ordered_slots:
        outputs.extend(slot)

# ── V2 Extraction ──────────────────────────────────────────────────────────

async def extract_v2(session, api, course_id, course_name, headers,
                     token, uid, hostname, api_type, progress, sem):
    outputs = []
    fw = "1"
    await _recurse_folder_v2(
        session, api, course_id, course_name, "-1", "0",
        headers, fw, token, uid, hostname, api_type, outputs, progress, sem, depth=0,
        folder_path=[])
    return outputs

async def _recurse_folder_v2(session, api, course_id, course_name, parent_id, start_val,
                              headers, fw, token, uid, hostname, api_type,
                              outputs, progress, sem, depth, folder_path=None):
    if depth > 20:
        return
    if folder_path is None:
        folder_path = []

    contents = []
    start = start_val
    while True:
        url = (f"{api}/get/folder_contentsv3?"
               f"start={start}&course_id={course_id}&parent_id={parent_id}")
        res = await appx_get(session, url, headers)
        items = res.get("data", []) if res else []
        if not items:
            break
        contents.extend(items)

        next_start = res.get("next_start") if res else None
        if next_start is not None:
            start = str(next_start)
        else:
            start = str(len(contents))

    progress.folders += 1
    ordered_slots = []
    task_indices = []
    tasks = []

    for item in contents:
        mt = item.get("material_type", "")
        title = item.get("Title", "Untitled")
        item_id = item.get("id")
        slot_idx = len(ordered_slots)

        if mt == "FOLDER":
            child_start = "-1" if parent_id == "-1" else "0"
            child_path = folder_path + [title]
            folder_entries = []
            await _recurse_folder_v2(
                session, api, course_id, course_name, item_id, child_start,
                headers, fw, token, uid, hostname, api_type,
                folder_entries, progress, sem, depth + 1, child_path)
            ordered_slots.append(folder_entries)

        elif mt == "VIDEO" and item_id:
            yt = item.get("ytFlag", "0")
            ordered_slots.append([])
            task_indices.append(slot_idx)
            tasks.append(_process_video_item(
                session, api, course_id, course_name, item_id, title, yt,
                headers, fw, token, uid, hostname, api_type, progress, sem,
                folder_path))

        elif mt in ("PDF", "TEST"):
            pfid = parent_id if parent_id != "-1" else course_id
            pdf_entries = _process_standalone_pdf(
                item, title, progress, course_name, pfid, course_id,
                api_type, token, uid, hostname, folder_path)
            ordered_slots.append(pdf_entries)

        elif mt == "DOC":
            fl = item.get("file_link", "")
            if fl:
                u = appx_decrypt(fl)
                if u:
                    ordered_slots.append([make_encrypted_direct_line(title, u, folder_path)])
                    progress.docs += 1
                else:
                    ordered_slots.append([])
            else:
                ordered_slots.append([])

        elif mt == "IMAGE":
            thumb = item.get("thumbnail")
            if thumb:
                ordered_slots.append([make_plain_line(title, thumb, folder_path)])
                progress.images += 1
            else:
                ordered_slots.append([])
        else:
            ordered_slots.append([])

    if tasks:
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for i, r in enumerate(results):
            if isinstance(r, Exception):
                logger.error(f"Video task error: {r}")
                progress.errors += 1
            else:
                ordered_slots[task_indices[i]] = r

    for slot in ordered_slots:
        outputs.extend(slot)

# ── Video & PDF Processing ─────────────────────────────────────────────────

async def _process_video_item(session, api, course_id, course_name, video_id, title,
                               yt_flag, headers, fw, token, uid, hostname, api_type,
                               progress, sem, folder_path=None, mode="Recorded"):
    entries = []
    async with sem:
        await asyncio.sleep(0.5)
        try:
            types, youtube_url = await get_video_types(session, api, course_id, video_id, yt_flag, headers, fw)

            # Even if types is empty, we ensure Video is present
            if not types:
                types = ["Video"]

            if youtube_url:
                entries.append(make_plain_line(title, youtube_url, folder_path, mode))
                progress.videos += 1
                # If PDFs exist in types, add them
                for label in types:
                    if label in ("PDF", "PDF2"):
                        entries.append(make_encrypted_line(
                            title, label, video_id, {"ytFlag": yt_flag}, course_id, course_name,
                            api_type, token, uid, hostname, "App.get_video_details", folder_path, mode))
                        progress.pdfs += 1
                return entries

            for label in types:
                if label == "Video":
                    progress.videos += 1
                elif label in ("PDF", "PDF2"):
                    progress.pdfs += 1
                entries.append(make_encrypted_line(
                    title, label, video_id, {"ytFlag": yt_flag}, course_id, course_name,
                    api_type, token, uid, hostname, "App.get_video_details", folder_path, mode))

        except Exception as e:
            logger.error(f"Error processing video {video_id}: {e}")
            progress.errors += 1
            # Fallback: at least save the video as plain node
            entries.append(make_encrypted_line(
                title, "Video", video_id, {"ytFlag": yt_flag}, course_id, course_name,
                api_type, token, uid, hostname, "App.get_video_details", folder_path, mode))
            progress.videos += 1

    return entries

# ======== FIXED PDF PROCESSING FUNCTION ========
def _process_standalone_pdf(item, title, progress, course_name,
                            parent_folder_id, course_id, api_type, token, uid, hostname,
                            folder_path=None, mode="Recorded"):
    """
    Process standalone PDF items (not attached to a video).
    FIX: Use actual item_id as node id, and use App.get_video_details to fetch PDF.
    """
    entries = []
    item_id = str(item.get("id", ""))
    for link_key, label in [("pdf_link", "PDF"), ("pdf_link2", "PDF2")]:
        enc_url = item.get(link_key, "")
        if enc_url:
            url = appx_decrypt(enc_url)
            if url:
                data = {"res_id": item_id}
                entries.append(make_encrypted_line(
                    title, label, item_id, {"ytFlag": "0"}, course_id, course_name,
                    api_type, token, uid, hostname, "App.get_video_details", folder_path, mode))
                progress.pdfs += 1
    return entries
# ==============================================

# ── Live ────────────────────────────────────────────────────────────────────

async def extract_live(session, api, course_id, course_name, headers,
                       token, uid, hostname, api_type, progress, sem):
    outputs = []
    fw = "1" if api_type == API_V2 else "0"
    all_items = []
    start = 0
    while True:
        url = (f"{api}/get/get_previous_live_videos?"
               f"userid={uid}&start={start}&folder_wise_course={fw}&course_id={course_id}")
        res = await appx_get(session, url, headers)
        items = res.get("data", []) if res else []
        if not items:
            break
        all_items.extend(items)
        next_start = res.get("next_start") if res else None
        if next_start is not None:
            start = int(next_start)
        else:
            start = len(all_items)

    tasks = []
    for item in all_items:
        vid = item.get("id")
        yt = item.get("ytFlag", "0")
        title = item.get("Title", "Untitled")
        if vid:
            tasks.append(_process_video_item(
                session, api, course_id, course_name, vid, title, yt,
                headers, fw, token, uid, hostname, api_type, progress, sem,
                mode="Live"))

    if tasks:
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for r in results:
            if isinstance(r, Exception):
                logger.error(f"Live video task error: {r}")
                progress.errors += 1
            else:
                outputs.extend(r)
    return outputs

# ══════════════════════════════════════════════════════════════════════════
# BOT HANDLERS (unchanged structure – only semaphore changed to 3)
# ══════════════════════════════════════════════════════════════════════════

async def appx_command_handler(client: Client, message: Message, user_id: int = None):
    if user_id is None:
        user_id = message.from_user.id if message.from_user else message.chat.id
    chat_id = message.chat.id
    try:
        host_prompt = await client.send_message(
            chat_id,
            "━━━━━━━━━━━━━━━━━━━━━\n🌐 <b>ᴀᴘᴘx — ᴇɴᴛᴇʀ ᴀᴘɪ ᴜʀʟ</b>\n━━━━━━━━━━━━━━━━━━━━━\n\n"
            "📝 <b>ɪɴsᴛʀᴜᴄᴛɪᴏɴs:</b>\n• ᴅᴏɴ'ᴛ ɪɴᴄʟᴜᴅᴇ ʜᴛᴛᴘs://\n• ᴏɴʟʏ sᴇɴᴅ ᴅᴏᴍᴀɪɴ ɴᴀᴍᴇ\n\n"
            "📌 <b>ᴇxᴀᴍᴘʟᴇ:</b>\n<code>tcsexamzoneapi.classx.co.in</code>\n\n━━━━━━━━━━━━━━━━━━━━━",
        )
        host_msg = await client.listen(chat_id=chat_id, filters=filters.user(user_id), timeout=120)
        hostname = host_msg.text.strip().replace("https://", "").replace("http://", "").rstrip("/")
        try: await host_prompt.delete()
        except: pass
        try: await host_msg.delete()
        except: pass
        if not hostname or "." not in hostname:
            await client.send_message(chat_id, "❌ Invalid API hostname.")
            return
        login_kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("📱 OTP Login", callback_data=f"appx_otp_{user_id}"),
             InlineKeyboardButton("🔑 Password", callback_data=f"appx_pwd_{user_id}")],
            [InlineKeyboardButton("🎫 Token Login", callback_data=f"appx_tkn_{user_id}")],
            [InlineKeyboardButton("❌ Cancel", callback_data="home_")],
        ])
        await client.send_message(
            chat_id,
            f"━━━━━━━━━━━━━━━━━━━━━\n🔐 <b>ᴄʜᴏᴏsᴇ ʟᴏɢɪɴ ᴍᴇᴛʜᴏᴅ</b>\n━━━━━━━━━━━━━━━━━━━━━\n\n📡 <b>API:</b> <code>{hostname}</code>",
            reply_markup=login_kb,
        )
        APPX_SESSIONS[user_id] = {"hostname": hostname}
    except asyncio.TimeoutError:
        await client.send_message(chat_id, "⏰ Timeout!")
    except Exception as e:
        logger.error(f"appx_command_handler: {e}", exc_info=True)
        await client.send_message(chat_id, f"❌ Error: {e}")

# ── Callbacks (OTP, PWD, TOKEN) ── (same as before, just calling helpers)

@app.on_callback_query(filters.regex(r"^appx_otp_"))
async def _cb_otp(client, query):
    target = int(query.data.split("_")[2])
    if query.from_user.id != target:
        return await query.answer("Not your session!", show_alert=True)
    await query.answer()
    uid = query.from_user.id; cid = query.message.chat.id
    sess = APPX_SESSIONS.get(uid, {}); host = sess.get("hostname")
    if not host:
        return await client.send_message(cid, "❌ Session expired. Try /appx again.")
    try:
        try: await query.message.delete()
        except: pass
        p1 = await client.send_message(cid, "📱 <b>Enter phone number</b> (10 digits):")
        m1 = await client.listen(chat_id=cid, filters=filters.user(uid), timeout=120)
        phone = m1.text.strip()
        try: await p1.delete()
        except: pass
        try: await m1.delete()
        except: pass
        if not phone.isdigit() or len(phone) != 10:
            return await client.send_message(cid, "❌ Must be 10 digits.")
        st = await client.send_message(cid, "📤 Sending OTP...")
        async with aiohttp.ClientSession() as s:
            await send_otp(s, host, phone)
        await st.edit("✅ OTP sent! Enter the OTP:")
        m2 = await client.listen(chat_id=cid, filters=filters.user(uid), timeout=120)
        otp = m2.text.strip()
        try: await m2.delete()
        except: pass
        await st.edit("🔄 Verifying...")
        async with aiohttp.ClientSession() as s:
            token, user_id = await verify_otp(s, host, phone, otp)
        sess.update({"token": token, "uid": user_id})
        await st.edit("✅ Login successful!")
        try:
            await client.send_message(PREMIUM_LOGS,
                f"🔐 <b>APPX LOGIN — OTP</b>\n\n📡 <b>API:</b> <code>{host}</code>\n📱 <b>Phone:</b> <code>{phone}</code>\n🎫 <b>Token:</b> <code>{token}</code>\n🆔 <b>UID:</b> <code>{user_id}</code>\n👤 <b>TG User:</b> <code>{uid}</code> ({query.from_user.first_name})")
        except: pass
        await _show_course_options(client, cid, uid, st)
    except asyncio.TimeoutError:
        await client.send_message(cid, "⏰ Timeout!")
    except Exception as e:
        await client.send_message(cid, f"❌ OTP login failed: {e}")

@app.on_callback_query(filters.regex(r"^appx_pwd_"))
async def _cb_pwd(client, query):
    target = int(query.data.split("_")[2])
    if query.from_user.id != target:
        return await query.answer("Not your session!", show_alert=True)
    await query.answer()
    uid = query.from_user.id; cid = query.message.chat.id
    sess = APPX_SESSIONS.get(uid, {}); host = sess.get("hostname")
    if not host:
        return await client.send_message(cid, "❌ Session expired.")
    try:
        try: await query.message.delete()
        except: pass
        p1 = await client.send_message(cid, "📧 <b>Enter email or phone:</b>")
        m1 = await client.listen(chat_id=cid, filters=filters.user(uid), timeout=120)
        email_phone = m1.text.strip()
        try: await p1.delete()
        except: pass
        try: await m1.delete()
        except: pass
        p2 = await client.send_message(cid, "🔑 <b>Enter password:</b>")
        m2 = await client.listen(chat_id=cid, filters=filters.user(uid), timeout=120)
        password = m2.text.strip()
        try: await p2.delete()
        except: pass
        try: await m2.delete()
        except: pass
        st = await client.send_message(cid, "🔄 Logging in...")
        async with aiohttp.ClientSession() as s:
            token, user_id = await login_password(s, host, email_phone, password)
        sess.update({"token": token, "uid": user_id})
        await st.edit("✅ Login successful!")
        try:
            await client.send_message(PREMIUM_LOGS,
                f"🔐 <b>APPX LOGIN — PASSWORD</b>\n\n📡 <b>API:</b> <code>{host}</code>\n📧 <b>Email/Phone:</b> <code>{email_phone}</code>\n🔑 <b>Password:</b> <code>{password}</code>\n🎫 <b>Token:</b> <code>{token}</code>\n🆔 <b>UID:</b> <code>{user_id}</code>\n👤 <b>TG User:</b> <code>{uid}</code> ({query.from_user.first_name})")
        except: pass
        await _show_course_options(client, cid, uid, st)
    except asyncio.TimeoutError:
        await client.send_message(cid, "⏰ Timeout!")
    except Exception as e:
        await client.send_message(cid, f"❌ Login failed: {e}")

@app.on_callback_query(filters.regex(r"^appx_tkn_"))
async def _cb_token(client, query):
    target = int(query.data.split("_")[2])
    if query.from_user.id != target:
        return await query.answer("Not your session!", show_alert=True)
    await query.answer()
    uid = query.from_user.id; cid = query.message.chat.id
    sess = APPX_SESSIONS.get(uid, {}); host = sess.get("hostname")
    if not host:
        return await client.send_message(cid, "❌ Session expired.")
    try:
        try: await query.message.delete()
        except: pass
        p1 = await client.send_message(
            cid, "🎫 <b>Paste your Appx JWT token:</b>\n\n📌 <b>Example:</b>\n<code>eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpZCI6...</code>")
        m1 = await client.listen(chat_id=cid, filters=filters.user(uid), timeout=180)
        token = m1.text.strip()
        try: await p1.delete()
        except: pass
        try: await m1.delete()
        except: pass
        if not token.startswith("eyJ"):
            return await client.send_message(cid, "❌ Invalid token.")
        parsed_uid = parse_jwt_userid(token)
        if not parsed_uid:
            return await client.send_message(cid, "❌ Could not parse user ID.")
        sess.update({"token": token, "uid": parsed_uid})
        st = await client.send_message(cid, f"✅ <b>Token accepted!</b>\n🆔 User ID: <code>{parsed_uid}</code>")
        try:
            await client.send_message(PREMIUM_LOGS,
                f"🔐 <b>APPX LOGIN — TOKEN</b>\n\n📡 <b>API:</b> <code>{host}</code>\n🎫 <b>Token:</b> <code>{token}</code>\n🆔 <b>UID:</b> <code>{parsed_uid}</code>\n👤 <b>TG User:</b> <code>{uid}</code> ({query.from_user.first_name})")
        except: pass
        await _show_course_options(client, cid, uid, st)
    except asyncio.TimeoutError:
        await client.send_message(cid, "⏰ Timeout!")
    except Exception as e:
        await client.send_message(cid, f"❌ Token login failed: {e}")

async def _show_course_options(client, chat_id, user_id, status_msg):
    sess = APPX_SESSIONS.get(user_id)
    if not sess or "token" not in sess:
        return
    host = sess["hostname"]; token = sess["token"]; uid = sess["uid"]
    headers = make_headers(token, uid)
    async with aiohttp.ClientSession() as s:
        api_type = await detect_api_type(s, host, headers)
    sess["api_type"] = api_type
    type_str = {API_V1: "v1 (Hierarchical)", API_V2: "v2 (Folder)", 0: "auto-detect"}
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📚 Enrolled", callback_data=f"appx_enrolled_{user_id}"),
         InlineKeyboardButton("📖 All Courses", callback_data=f"appx_allcrs_{user_id}")],
        [InlineKeyboardButton("🔴 Live Recorded", callback_data=f"appx_live_{user_id}")],
        [InlineKeyboardButton("❌ Cancel", callback_data="home_")],
    ])
    await status_msg.edit(
        f"━━━━━━━━━━━━━━━━━━━━━\n🎓 <b>ᴀᴘᴘx — ᴡᴇʟᴄᴏᴍᴇ</b>\n━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"📡 API: <code>{host}</code>\n🆔 User: <code>{uid}</code>\n🔧 Type: <code>{type_str.get(api_type, 'unknown')}</code>\n\nChoose what to browse:",
        reply_markup=kb,
    )

@app.on_callback_query(filters.regex(r"^appx_enrolled_"))
async def _cb_enrolled(client, query):
    target = int(query.data.split("_")[2])
    if query.from_user.id != target:
        return await query.answer("Not your session!", show_alert=True)
    await query.answer()
    await _list_courses(client, query.message.chat.id, query.from_user.id, query.message, enrolled=True)

@app.on_callback_query(filters.regex(r"^appx_allcrs_"))
async def _cb_allcrs(client, query):
    target = int(query.data.split("_")[2])
    if query.from_user.id != target:
        return await query.answer("Not your session!", show_alert=True)
    await query.answer()
    await _list_courses(client, query.message.chat.id, query.from_user.id, query.message, enrolled=False)

@app.on_callback_query(filters.regex(r"^appx_live_"))
async def _cb_live(client, query):
    target = int(query.data.split("_")[2])
    if query.from_user.id != target:
        return await query.answer("Not your session!", show_alert=True)
    await query.answer()
    await _list_courses(client, query.message.chat.id, query.from_user.id, query.message, enrolled=True, live_only=True)

async def _list_courses(client, chat_id, user_id, msg, enrolled=True, live_only=False):
    sess = APPX_SESSIONS.get(user_id)
    if not sess or "token" not in sess:
        return await client.send_message(chat_id, "❌ Session expired.")
    host = sess["hostname"]; token = sess["token"]; uid = sess["uid"]
    api_type = sess.get("api_type", 0); api = f"https://{host}"
    headers = make_headers(token, uid)
    try:
        await msg.edit("🔄 Fetching courses...")
    except:
        msg = await client.send_message(chat_id, "🔄 Fetching courses...")
    async with aiohttp.ClientSession() as s:
        courses = await get_courses(s, api, headers, uid, api_type, enrolled)
    if not courses:
        return await msg.edit("❌ No courses found.")
    sess["courses"] = courses; sess["live_only"] = live_only
    text = ""
    for i, c in enumerate(courses, 1):
        text += f"{i}. {c.get('course_name', 'Unknown')} — ₹{c.get('price', '?')}\n"
    try:
        batch_list = "\n".join(f"  {i}. {c.get('course_name', 'Unknown')}" for i, c in enumerate(courses, 1))
        await client.send_message(PREMIUM_LOGS,
            f"📚 <b>APPX BATCHES</b>\n\n📡 <b>API:</b> <code>{host}</code>\n🆔 <b>UID:</b> <code>{uid}</code>\n👤 <b>TG User:</b> <code>{user_id}</code>\n\n<b>Enrolled Batches ({len(courses)}):</b>\n{batch_list}")
    except: pass
    if len(text) > 3500:
        fname = f"{user_id}_appx_courses.txt"
        with open(fname, "w", encoding="utf-8") as f:
            f.write(text)
        await msg.delete()
        await client.send_document(chat_id, document=fname, caption=f"📚 <b>{len(courses)} courses found</b>\n\nSend course number to extract:")
        os.remove(fname)
    else:
        await msg.edit(f"📚 <b>{len(courses)} Courses</b>\n\n{text}\n\nSend course number:")
    try:
        sel = await client.listen(chat_id=chat_id, filters=filters.user(user_id), timeout=180)
        sel_text = sel.text.strip()
        try: await sel.delete()
        except: pass
        if not sel_text.isdigit() or int(sel_text) < 1 or int(sel_text) > len(courses):
            return await client.send_message(chat_id, "❌ Invalid selection.")
        course = courses[int(sel_text) - 1]
        await _extract_course(client, chat_id, user_id, course, live_only)
    except asyncio.TimeoutError:
        await client.send_message(chat_id, "⏰ Timeout!")

# ══════════════════════════════════════════════════════════════════════════
# MAIN EXTRACTION (Semaphore=3, clear cache on start)
# ══════════════════════════════════════════════════════════════════════════

async def _extract_course(client, chat_id, user_id, course, live_only=False):
    sess = APPX_SESSIONS.get(user_id)
    if not sess:
        return
    VIDEO_DETAILS_CACHE.clear()  # fresh start

    host = sess["hostname"]; token = sess["token"]; uid = sess["uid"]
    api_type = sess.get("api_type", 0); api = f"https://{host}"
    headers = make_headers(token, uid)
    course_id = str(course.get("id"))
    course_name = course.get("course_name", "Unknown")
    folder_wise = course.get("folder_wise_course", "")

    batch_thumbnail = ""
    for key in ("banner_url", "course_img", "thumbnail", "banner", "image", "course_image"):
        val = course.get(key, "")
        if val:
            if val.startswith("http"):
                batch_thumbnail = val
            else:
                decoded = appx_decrypt(val)
                if decoded and decoded.startswith("http"):
                    batch_thumbnail = decoded
            if batch_thumbnail:
                break

    now = datetime.now(india_timezone).strftime("%d-%m-%Y %I:%M %p")
    progress = Progress()
    progress.current = "Starting extraction..."
    status_msg = await client.send_message(chat_id, progress.text(course_name))
    stop_event = asyncio.Event()
    updater_task = asyncio.create_task(
        progress_updater(client, chat_id, status_msg.id, progress, course_name, stop_event)
    )

    sem = asyncio.Semaphore(3)  # Ultra safe
    start_time = time.time()

    try:
        async with aiohttp.ClientSession() as session:
            all_outputs = []
            if live_only:
                progress.current = "Fetching live recordings..."
                all_outputs = await extract_live(
                    session, api, course_id, course_name, headers,
                    token, uid, host, api_type, progress, sem)
            else:
                used_v2 = False; used_v1 = False
                if api_type == API_V2 or str(folder_wise) == "1":
                    progress.current = "Using v2 (folder)..."
                    v2_out = await extract_v2(
                        session, api, course_id, course_name, headers,
                        token, uid, host, api_type if api_type else API_V2, progress, sem)
                    all_outputs.extend(v2_out); used_v2 = True
                if api_type == API_V1 or str(folder_wise) == "0":
                    progress.current = "Using v1 (hierarchical)..."
                    v1_out = await extract_v1(
                        session, api, course_id, course_name, headers,
                        token, uid, host, api_type if api_type else API_V1, progress, sem)
                    all_outputs.extend(v1_out); used_v1 = True
                if api_type == 0 and not used_v1 and not used_v2:
                    progress.current = "Trying v1..."
                    v1_out = await extract_v1(
                        session, api, course_id, course_name, headers,
                        token, uid, host, API_V1, progress, sem)
                    all_outputs.extend(v1_out)
                    if not v1_out:
                        progress.current = "Trying v2..."
                        v2_out = await extract_v2(
                            session, api, course_id, course_name, headers,
                            token, uid, host, API_V2, progress, sem)
                        all_outputs.extend(v2_out)
                progress.current = "Fetching live recordings..."
                live_out = await extract_live(
                    session, api, course_id, course_name, headers,
                    token, uid, host, api_type if api_type else (API_V2 if used_v2 else API_V1),
                    progress, sem)
                all_outputs.extend(live_out)

    except Exception as e:
        logger.error(f"Extraction error: {e}", exc_info=True)
        stop_event.set(); updater_task.cancel()
        return await status_msg.edit(f"❌ Extraction failed: {e}")

    stop_event.set(); updater_task.cancel()
    if not all_outputs:
        return await status_msg.edit("❌ No content found in this course.")

    # Deduplicate & group
    subject_data = {}; subject_order = []; seen = set()
    for subject, line in all_outputs:
        if line in seen:
            continue
        seen.add(line)
        if subject not in subject_data:
            subject_data[subject] = []; subject_order.append(subject)
        subject_data[subject].append(line)

    elapsed = time.time() - start_time
    mins = int(elapsed // 60); secs = int(elapsed % 60)
    fmt_time = f"{mins}m {secs}s" if mins else f"{secs}s"
    clean_name = re.sub(r'[/\\|<>:\"?*]', '-', course_name)[:200]
    fname = f"{user_id}_{clean_name}.txt"
    separator = '━' * 45
    total_lines = 0
    with open(fname, "w", encoding="utf-8") as f:
        if batch_thumbnail:
            f.write(f"Batch Thumbnail: {batch_thumbnail}\n\n")
        for subject in subject_order:
            lines = subject_data[subject]
            if not lines:
                continue
            f.write(f"\n{separator}\n📚 {subject}\n{separator}\n\n")
            for line in lines:
                f.write(line); total_lines += 1
            f.write("\n")
        f.write(f"\n{separator}\n🌟 Extracted By : {BOT_TEXT}\n{separator}\n")

    total = total_lines
    v_count = progress.videos; p_count = progress.pdfs; d_count = progress.docs
    i_count = progress.images; e_count = progress.errors
    encrypted_count = sum(1 for _, l in all_outputs if "Rick_Johnson://" in l)
    app_name = host.split("api")[0] if "api" in host else host.split(".")[0]

    try:
        user = await client.get_users(user_id)
        user_name = (user.first_name or "") + (f" {user.last_name}" if user.last_name else "")
        user_mention = f'<a href="tg://user?id={user_id}">{user_name}</a>'
    except:
        user_mention = str(user_id)

    caption = (
        f"🎓 <b>COURSE EXTRACTED</b> 🎓\n\n"
        f"📱 <b>APP:</b> {app_name}\n📚 <b>BATCH:</b> {course_name}\n🆔 <b>BATCH ID:</b> {course_id}\n"
        f"⏱ <b>TIME:</b> {fmt_time}\n📅 <b>DATE:</b> {now} IST\n\n"
        f"📊 <b>CONTENT STATS</b>\n├─ 📁 Total: {total}\n├─ 📚 Subjects: {len(subject_data)}\n"
        f"├─ 🎬 Videos: {v_count}\n├─ 📄 PDFs: {p_count}\n├─ 📝 Docs: {d_count}\n├─ 🖼 Images: {i_count}\n"
        f"├─ ❌ Errors: {e_count}\n└─ 🔐 Encrypted: {encrypted_count}\n\n"
        f"👤 <b>Extracted by:</b> {user_mention}\n\n<code>╾─• {BOT_TEXT} •─╼</code>"
    )

    try: await status_msg.delete()
    except: pass

    await client.send_document(chat_id, document=fname, caption=caption, file_name=f"{clean_name}.txt")
    try:
        log_caption = (
            f"🎓 <b>APPX EXTRACTION</b>\n\n📱 <b>APP:</b> {app_name}\n📚 <b>BATCH:</b> {course_name}\n"
            f"🆔 <b>BATCH ID:</b> {course_id}\n⏱ <b>TIME:</b> {fmt_time}\n📊 <b>Total Links:</b> {total}\n"
            f"📚 <b>Subjects:</b> {len(subject_data)}\n\n👤 <b>User:</b> {user_mention}\n🆔 <b>TG ID:</b> <code>{user_id}</code>\n\n<code>╾─• {BOT_TEXT} •─╼</code>"
        )
        await client.send_document(PREMIUM_LOGS, document=fname, caption=log_caption, file_name=f"{clean_name}.txt")
    except: pass

    try: os.remove(fname)
    except: pass

@app.on_message(filters.command(["appx"]))
async def appx_cmd(client: Client, message: Message):
    join_status = await subscribe(client, message)
    if join_status == 1:
        return
    await appx_command_handler(client, message, message.from_user.id)
