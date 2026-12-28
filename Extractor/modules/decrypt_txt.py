"""
Decrypt TXT — Decrypts Rick_Johnson:// / aes:// encrypted links in a .txt file
and resolves node:// frozen directory entries to direct download URLs.

Two-stage pipeline:
  Stage 1: AES decrypt all Rick_Johnson:// and aes:// links → produces node:// or direct URLs
  Stage 2: Resolve all node:// entries by calling Appx APIs → produces direct URLs with ^key suffixes

Result: A clean .txt file with all links as plain HTTPS URLs ready for downloading.
"""

import asyncio
import json
import os
import re
import time
import logging
from base64 import b64decode, b64encode

import aiohttp
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad
from pyrogram import Client, filters
from pyrogram.types import Message, InlineKeyboardButton, InlineKeyboardMarkup

from Extractor import app
from config import OWNER_ID
from Extractor.core.func import subscribe, chk_user

logger = logging.getLogger(__name__)

# ── AES Keys (same as appx.py) ──────────────────────────────────────────────
# Outer encryption: Rick_Johnson:// / aes:// link encryption
TEXT_KEY = bytes.fromhex("d62acaa3a9aaab68667cabdb850d4620")
TEXT_IV  = bytes.fromhex("f12aa767375c0e58fa0b73c9bb9cb06f")

# Inner encryption: Appx API URL decryption (inside API responses)
API_KEY = b"638udh3829162018"
API_IV  = b"fedcba9876543210"


# ═══════════════════════════════════════════════════════════════════════════════
# Stage 1: AES Decryption
# ═══════════════════════════════════════════════════════════════════════════════

def text_decrypt(enc_payload: str) -> str:
    """Decrypt a Rick_Johnson:// or aes:// payload (reverse of text_encrypt)."""
    raw = enc_payload.split(":")[0]  # strip trailing ':'
    enc_bytes = b64decode(raw)
    cipher = AES.new(TEXT_KEY, AES.MODE_CBC, TEXT_IV)
    return unpad(cipher.decrypt(enc_bytes), AES.block_size).decode("utf-8")


def api_decrypt(enc_text: str) -> str:
    """Decrypt Appx API encrypted URL/value."""
    if not enc_text:
        return ""
    try:
        enc = b64decode(enc_text.split(":")[0])
        cipher = AES.new(API_KEY, AES.MODE_CBC, API_IV)
        return unpad(cipher.decrypt(enc), AES.block_size).decode("utf-8")
    except Exception:
        return ""


def stage1_decrypt(content: str) -> str:
    """
    Stage 1: Decrypt all Rick_Johnson:// and aes:// links in the text.
    Returns the text with decrypted URLs (may contain node:// entries).
    """
    output_lines = []
    count = 0
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped:
            output_lines.append("")
            continue

        # Match Rick_Johnson:// or aes:// anywhere in the line
        matched = False
        for protocol in ("Rick_Johnson://", "aes://"):
            if f": {protocol}" in stripped:
                try:
                    caption, enc_payload = stripped.split(f": {protocol}", 1)
                    decrypted = text_decrypt(enc_payload)
                    output_lines.append(f"{caption}: {decrypted}")
                    count += 1
                    matched = True
                except Exception as e:
                    logger.warning(f"Decrypt failed for line: {e}")
                    output_lines.append(stripped)
                    matched = True
                break
        
        if not matched:
            output_lines.append(stripped)

    logger.info(f"Stage 1: Decrypted {count} links")
    return "\n".join(output_lines)


# ═══════════════════════════════════════════════════════════════════════════════
# Stage 2: Node Resolution (inline — calls Appx APIs directly)
# ═══════════════════════════════════════════════════════════════════════════════

async def _api_get(session: aiohttp.ClientSession, url: str, headers: dict,
                   max_retries: int = 3):
    """GET request with JSON parsing, HTML-wrapper handling, and retry logic."""
    last_err = None
    for attempt in range(max_retries):
        try:
            async with session.get(url, headers=headers,
                                   timeout=aiohttp.ClientTimeout(total=30)) as resp:
                text = await resp.text()

                # Retry on server errors
                if resp.status in (429, 500, 502, 503, 504):
                    raise Exception(f"HTTP {resp.status}")

            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                m = re.search(r'(\{.*\})', text, re.DOTALL)
                if m:
                    data = json.loads(m.group(1))
                else:
                    raise Exception(f"API: unparseable response")

            status = data.get("status")
            if status != 200 and str(status) != "200":
                raise Exception(f"API error: {data.get('message', status)}")
            return data.get("data")

        except Exception as e:
            last_err = e
            if attempt < max_retries - 1:
                await asyncio.sleep(1.5 ** attempt)  # exponential backoff
            continue

    raise Exception(f"API failed after {max_retries} attempts: {last_err}")


def _find_course_id(node_data: dict) -> str:
    """Walk up the parent chain to find the Course node's ID."""
    cur = node_data
    while cur:
        if cur.get("label") == "Course":
            return str(cur.get("id", ""))
        cur = cur.get("parent")
    raise ValueError("No Course found in parent chain")


def _select_best(entries: list, preferred: int = 480):
    """Select best quality entry closest to preferred resolution."""
    if not entries:
        return None
    entries = [e for e in entries if e.get("quality") != "Audio Only"]
    if not entries:
        return None

    def get_res(e):
        try:
            return int(str(e.get("quality", "0p")).rstrip("p"))
        except (ValueError, TypeError):
            return 0

    above = [e for e in entries if get_res(e) >= preferred]
    if above:
        return min(above, key=get_res)
    below = [e for e in entries if get_res(e) < preferred]
    if below:
        return max(below, key=get_res)
    return entries[0]


async def _resolve_node(session: aiohttp.ClientSession, node_json_str: str,
                        resolution: int = 480) -> list[str]:
    """
    Resolve a single node:// entry to one or more direct URLs.
    Returns a list of "url" or "url^key" strings.
    """
    node_data = json.loads(node_json_str)
    platform_data = node_data.get("platform", {})
    sess_data = platform_data.get("session", {})
    api_type = platform_data.get("api_type", 2)

    token = sess_data.get("token", "")
    user_id = sess_data.get("user_id", "")
    hostname = (sess_data.get("hostname", "") or "").replace("https://", "").replace("http://", "")

    if not hostname or not token:
        raise ValueError("Missing hostname or token in node data")

    headers = {
        "Client-Service": "Appx",
        "Auth-Key": "appxapi",
        "User-ID": str(user_id),
        "Authorization": token,
        "User-Agent": "okhttp/4.9.1",
        "language": "en",
        "device_type": "ANDROID",
    }

    base_url = f"https://{hostname}"
    course_id = _find_course_id(node_data)
    folder_wise = "1" if api_type == 2 else "0"
    func_name = node_data.get("get_entries_func", "")
    label = node_data.get("label", "")

    if "get_video_details" not in func_name:
        raise ValueError(f"Unsupported func: {func_name}")

    video_id = node_data.get("id", "")
    data_field = node_data.get("data", {}) or {}
    yt_flag = data_field.get("ytFlag", 0)

    api_url = (f"{base_url}/get/fetchVideoDetailsById?"
               f"course_id={course_id}&folder_wise_course={folder_wise}"
               f"&ytflag={yt_flag}&video_id={video_id}")

    details = await _api_get(session, api_url, headers)
    if not details:
        raise Exception(f"Empty response for video_id={video_id}")

    results = []

    # Extract based on label
    if label in ("Video", "video", ""):
        url = _extract_video(details, resolution)
        if url:
            results.append(("Video", url))

    if label in ("PDF", "pdf", "Pdf", ""):
        url = _extract_pdf(details, "pdf_link", "is_pdf_encrypted", "pdf_encryption_key")
        if url:
            results.append(("PDF", url))

    if label in ("PDF2", "pdf2", "Pdf2", ""):
        url = _extract_pdf(details, "pdf_link2", "is_pdf2_encrypted", "pdf2_encryption_key")
        if url:
            results.append(("PDF2", url))

    if label in ("Doc", "doc"):
        fl = details.get("file_link")
        if fl:
            url = api_decrypt(fl)
            if url:
                results.append(("Doc", url))

    # If label-specific extraction returned nothing, try all
    if not results:
        url = _extract_video(details, resolution)
        if url:
            results.append(("Video", url))
        url = _extract_pdf(details, "pdf_link", "is_pdf_encrypted", "pdf_encryption_key")
        if url:
            results.append(("PDF", url))
        url = _extract_pdf(details, "pdf_link2", "is_pdf2_encrypted", "pdf2_encryption_key")
        if url:
            results.append(("PDF2", url))

    if not results:
        logger.debug(f"No downloadable content for label='{label}' video_id={video_id}")
        return []  # empty = no downloadable content (tests, quizzes, etc.)

    return results


def _extract_video(details: dict, resolution: int = 480) -> str | None:
    """Extract video URL from fetchVideoDetailsById response."""
    import base64

    # Check UHS version — append ^uhs=N suffix for versions 1-4, skip >5
    uhs_suffix = ""
    try:
        uhs_version = int(float(details.get("uhs_version", 0) or 0))
        if uhs_version > 4:
            logger.debug(f"UHS version {uhs_version} not supported, skipping video")
            return None  # UHS v5+ not supported
        if uhs_version > 0:
            uhs_suffix = f"^uhs={uhs_version}"
    except (ValueError, TypeError):
        pass

    # Try download_links first
    dl = details.get("download_links") or []
    dl = [e for e in dl if e.get("quality") != "Audio Only"]
    if dl:
        best = _select_best(dl, resolution)
        if best and best.get("path"):
            url = api_decrypt(best["path"])
            if url and ".mpd" not in url:
                return url + uhs_suffix

    # Try encrypted_links (XOR)
    enc = details.get("encrypted_links") or []
    enc = [e for e in enc if e.get("quality") != "Audio Only"]
    if enc:
        best = _select_best(enc, resolution)
        if best and best.get("path"):
            url = api_decrypt(best["path"])
            suffix = ""
            enc_key = best.get("key")
            if enc_key:
                xor_key = api_decrypt(enc_key)
                try:
                    xor_decoded = base64.b64decode(xor_key).decode()
                    suffix = f"^{xor_decoded}"
                except Exception:
                    suffix = f"^{xor_key}"
            return url + suffix

    # Try file_link (YouTube or direct)
    fl = details.get("file_link")
    if fl:
        url = api_decrypt(fl)
        if url:
            if url.startswith("http"):
                return url + uhs_suffix
            else:
                return f"https://youtu.be/{url}"

    return None


def _extract_pdf(details: dict, link_key: str, enc_flag_key: str, enc_key_key: str) -> str | None:
    """Extract PDF URL, appending ^password if encrypted."""
    enc_url = details.get(link_key)
    if not enc_url:
        return None
    url = api_decrypt(enc_url)
    if not url:
        return None
    if str(details.get(enc_flag_key)) == "1":
        enc_key_raw = details.get(enc_key_key)
        if enc_key_raw:
            password = api_decrypt(enc_key_raw)
            if password:
                return url + "^" + password
    return url


async def stage2_resolve(content: str, resolution: int = 480,
                         progress_callback=None) -> str:
    """
    Stage 2: Resolve all node:// entries in the text to direct URLs.
    Non-node lines are passed through unchanged.
    Items with no downloadable content (tests, quizzes) are skipped.
    """
    lines = content.splitlines()
    total_nodes = sum(1 for l in lines if ": node://" in l)
    resolved = 0
    failed = 0
    skipped = 0
    output_lines = []

    sem = asyncio.Semaphore(5)  # limit concurrent API calls

    async with aiohttp.ClientSession() as session:

        async def resolve_line(line: str) -> str:
            nonlocal resolved, failed, skipped
            stripped = line.strip()
            if not stripped:
                return ""
            if ": node://" not in stripped:
                return stripped

            try:
                caption, node_str = stripped.split(": node://", 1)
                node_str = node_str.strip()

                async with sem:
                    results = await _resolve_node(session, node_str, resolution)

                if not results:
                    # No downloadable content (test/quiz items) — skip line
                    skipped += 1
                    return ""

                if len(results) == 1:
                    label, url = results[0]
                    resolved += 1
                    if progress_callback and resolved % 10 == 0:
                        await progress_callback(resolved, total_nodes, failed)
                    return f"{caption} ({label}): {url}"
                else:
                    lines_out = []
                    for label, url in results:
                        lines_out.append(f"{caption} ({label}): {url}")
                        resolved += 1
                    if progress_callback and resolved % 10 == 0:
                        await progress_callback(resolved, total_nodes, failed)
                    return "\n".join(lines_out)

            except Exception as e:
                failed += 1
                logger.warning(f"Node resolve failed for '{stripped[:60]}': {e}")
                return f"{stripped}  [RESOLVE FAILED: {e}]"

        # Process all lines concurrently (bounded by semaphore)
        tasks = [resolve_line(line) for line in lines]
        results = await asyncio.gather(*tasks)
        output_lines = [l for l in results if l or l == ""]  # keep blank lines

    # Remove consecutive blank lines caused by skipped items
    cleaned = []
    prev_blank = False
    for line in output_lines:
        if not line.strip():
            if not prev_blank:
                cleaned.append(line)
            prev_blank = True
        else:
            cleaned.append(line)
            prev_blank = False

    logger.info(f"Stage 2: Resolved {resolved}/{total_nodes} nodes "
                f"({failed} failed, {skipped} skipped)")
    return "\n".join(cleaned)


# ═══════════════════════════════════════════════════════════════════════════════
# Bot Handler
# ═══════════════════════════════════════════════════════════════════════════════

async def decrypt_txt_handler(client: Client, message: Message, user_id: int = None):
    """
    Handle the 'Decrypt txt' button press.
    Asks user to send a .txt file, then decrypts + resolves all links.
    """
    chat_id = message.chat.id
    if user_id is None:
        user_id = message.from_user.id if message.from_user else message.chat.id

    try:
        # Ask user to send the txt file
        prompt_msg = await client.send_message(
            chat_id,
            "━━━━━━━━━━━━━━━━━━━━━\n"
            "🔓 <b>Dᴇᴄʀʏᴘᴛ TXT Fɪʟᴇ</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━\n\n"
            "📤 <b>Sᴇɴᴅ ʏᴏᴜʀ ᴇɴᴄʀʏᴘᴛᴇᴅ .ᴛxᴛ ғɪʟᴇ</b>\n\n"
            "• Sᴜᴘᴘᴏʀᴛs Rick_Johnson:// ʟɪɴᴋs\n"
            "• Oᴜᴛᴘᴜᴛ: Pʟᴀɪɴ HTTPS ᴅᴏᴡɴʟᴏᴀᴅ ʟɪɴᴋs\n\n"
            "━━━━━━━━━━━━━━━━━━━━━",
        )

        # Wait for user to send a document
        file_msg: Message = await client.listen(
            chat_id=chat_id,
            filters=filters.user(user_id) & (filters.document | filters.text),
            timeout=120,
        )

        # Clean up prompt
        try: await prompt_msg.delete()
        except: pass

        # Handle text message (user might paste content directly)
        if file_msg.text:
            raw_content = file_msg.text
            file_name = "decrypted.txt"
        elif file_msg.document:
            # Download the file
            if not file_msg.document.file_name.endswith(".txt"):
                await client.send_message(chat_id, "❌ Please send a .txt file only.")
                return
            
            file_path = await file_msg.download()
            file_name = file_msg.document.file_name
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                raw_content = f.read()
            try: os.remove(file_path)
            except: pass
        else:
            await client.send_message(chat_id, "❌ Please send a .txt file.")
            return

        try: await file_msg.delete()
        except: pass

        # Count encrypted links
        enc_count = raw_content.count("Rick_Johnson://") + raw_content.count("aes://")
        total_lines = len([l for l in raw_content.splitlines() if l.strip()])

        status_msg = await client.send_message(
            chat_id,
            "━━━━━━━━━━━━━━━━━━━━━\n"
            f"📊 <b>Fɪʟᴇ Lᴏᴀᴅᴇᴅ:</b> {total_lines} lines\n"
            f"🔐 <b>Eɴᴄʀʏᴘᴛᴇᴅ:</b> {enc_count} links\n\n"
            "⏳ <b>Sᴛᴀɢᴇ 1:</b> Decrypting AES links...\n"
            "━━━━━━━━━━━━━━━━━━━━━",
        )

        # ── Stage 1: AES Decrypt ──
        start_time = time.time()
        decrypted_content = stage1_decrypt(raw_content)

        # Count node:// links for stage 2
        node_count = decrypted_content.count(": node://")
        stage1_time = round(time.time() - start_time, 1)

        await status_msg.edit_text(
            "━━━━━━━━━━━━━━━━━━━━━\n"
            f"✅ <b>Sᴛᴀɢᴇ 1 Dᴏɴᴇ!</b> ({stage1_time}s)\n"
            f"🔓 Decrypted {enc_count} links\n"
            f"🔗 Found {node_count} node:// entries\n\n"
            f"⏳ <b>Sᴛᴀɢᴇ 2:</b> Resolving node:// links (0/{node_count})...\n"
            "━━━━━━━━━━━━━━━━━━━━━",
        )

        # ── Stage 2: Node Resolution ──
        last_update = [time.time()]

        async def progress_cb(resolved, total, failed):
            now = time.time()
            if now - last_update[0] < 3:  # Throttle updates to every 3s
                return
            last_update[0] = now
            try:
                await status_msg.edit_text(
                    "━━━━━━━━━━━━━━━━━━━━━\n"
                    f"✅ <b>Sᴛᴀɢᴇ 1 Dᴏɴᴇ!</b> ({stage1_time}s)\n\n"
                    f"⏳ <b>Sᴛᴀɢᴇ 2:</b> Resolving nodes...\n"
                    f"📡 {resolved}/{total} resolved"
                    + (f" | ❌ {failed} failed" if failed else "") + "\n"
                    "━━━━━━━━━━━━━━━━━━━━━",
                )
            except Exception:
                pass

        start_time2 = time.time()
        if node_count > 0:
            final_content = await stage2_resolve(decrypted_content, 480, progress_cb)
        else:
            final_content = decrypted_content
        stage2_time = round(time.time() - start_time2, 1)

        # ── Save & Send Result ──
        base_name = file_name.replace(".txt", "") if file_name.endswith(".txt") else file_name
        out_name = f"decrypted_{base_name}.txt"
        out_path = f"downloads/{out_name}"
        os.makedirs("downloads", exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(final_content)

        # Count final stats
        final_lines = [l for l in final_content.splitlines() if l.strip()]
        https_count = sum(1 for l in final_lines if "https://" in l or "http://" in l)
        fail_count = sum(1 for l in final_lines if "RESOLVE FAILED" in l)

        try: await status_msg.delete()
        except: pass

        caption = (
            "━━━━━━━━━━━━━━━━━━━━━\n"
            "✅ <b>Dᴇᴄʀʏᴘᴛɪᴏɴ Cᴏᴍᴘʟᴇᴛᴇ!</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"📊 <b>Tᴏᴛᴀʟ Lɪɴᴇs:</b> {len(final_lines)}\n"
            f"🔗 <b>Rᴇsᴏʟᴠᴇᴅ URLs:</b> {https_count}\n"
        )
        if fail_count:
            caption += f"❌ <b>Fᴀɪʟᴇᴅ:</b> {fail_count}\n"
        caption += (
            f"\n⏱ <b>Sᴛᴀɢᴇ 1:</b> {stage1_time}s | <b>Sᴛᴀɢᴇ 2:</b> {stage2_time}s\n"
            "━━━━━━━━━━━━━━━━━━━━━"
        )

        await client.send_document(
            chat_id=chat_id,
            document=out_path,
            caption=caption,
            file_name=out_name,
        )

        try: os.remove(out_path)
        except: pass

    except asyncio.TimeoutError:
        await client.send_message(chat_id, "⏰ Timeout! Please try again.")
    except Exception as e:
        logger.error(f"decrypt_txt_handler: {e}", exc_info=True)
        await client.send_message(chat_id, f"❌ Error: {e}")
