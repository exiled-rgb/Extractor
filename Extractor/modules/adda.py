import requests
import json
import random
import uuid
import time
import asyncio
import io
import aiohttp
from pyrogram import Client, filters
from pyrogram.enums import ParseMode
import os
import requests
from Extractor import app
from config import PREMIUM_LOGS, join, BOT_TEXT, THUMB_URL
from datetime import datetime
import pytz
import logging
import httpx
from pyrogram.types import Message, InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
import re
import urllib.parse
from Extractor.core.utils import forward_to_log

# Store user sessions temporarily: {user_id: {"headers": headers, "packages": [pkg1, pkg2]}}
ADDA_SESSIONS = {}

# Initialize logging with more details
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Constants
THUMB_PATH = "thumb.jpg"
TIMEOUT = 30  # Timeout for requests in seconds

def safe_get(obj, *keys, default=None):
    """Safely get nested dictionary values"""
    try:
        for key in keys:
            if obj is None:
                return default
            obj = obj.get(key)
        return obj if obj is not None else default
    except (AttributeError, KeyError):
        return default

async def download_thumbnail():
    """Download thumbnail image if not already downloaded"""
    if not os.path.exists(THUMB_PATH):
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(THUMB_URL)
                if response.status_code == 200:
                    with open(THUMB_PATH, 'wb') as f:
                        f.write(response.content)
                    logger.info("Thumbnail downloaded successfully")
                    return THUMB_PATH
        except Exception as e:
            logger.error(f"Error downloading thumbnail: {e}")
            return None
    return THUMB_PATH

async def make_request(url, headers=None, method="GET", json_data=None, timeout=TIMEOUT, raise_error=False):
    """Make HTTP request with error handling (returns JSON)"""
    try:
        # Attempt HTTP/2 first (fixes 426 Upgrade Required)
        try:
            async with httpx.AsyncClient(http2=True, timeout=timeout) as client:
                if method == "GET":
                    response = await client.get(url, headers=headers)
                else:
                    response = await client.post(url, headers=headers, json=json_data)
        except (TypeError, RuntimeError, ImportError): # Fallback if http2 not supported/installed
            async with httpx.AsyncClient(timeout=timeout) as client:
                if method == "GET":
                    response = await client.get(url, headers=headers)
                else:
                    response = await client.post(url, headers=headers, json=json_data)
        
        if response.status_code != 200:
            logger.error(f"HTTP Error {response.status_code} for {url}. Headers: {dict(response.headers)}")
        
        response.raise_for_status()
        
        if "application/json" in response.headers.get("Content-Type", ""):
            return response.json()
        return response.text
            
    except httpx.HTTPStatusError as e:
        if raise_error:
            raise e
        logger.error(f"HTTP error occurred: {e}")
        # Log response headers if available from exception
        if e.response:
             logger.error(f"Response Headers: {dict(e.response.headers)}")
        logger.error(f"For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/{e.response.status_code}")
        return None
    except Exception as e:
        logger.error(f"Request failed: {e}")
        return None

async def make_text_request(url, headers=None, timeout=TIMEOUT):
    """Make HTTP request returning raw text (for M3U8/non-JSON responses)"""
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(url, headers=headers, timeout=timeout)
            response.raise_for_status()
            return response.text
    except httpx.HTTPError as e:
        logger.error(f"HTTP text request error: {e}")
        return None
    except Exception as e:
        logger.error(f"Text request error: {e}")
        return None



@app.on_message(filters.command(["adda"]))
async def adda_command_handler(app, m):
    status_msg = None
    try:
        status_msg = await m.reply_text(
            "🔹 <b>🦅GOLDEN EAGLE EXTRACTOR🦅</b> 🔹\n\n"
            "Send login details in this format:\n"
            "📧 <code>email*password</code>\n\n"
            "<i>Example:</i>\n"
            "- <code>user@gmail.com*password123</code>",
            parse_mode=ParseMode.HTML
        )

        try:
            # Wait for user's response with timeout
            response = await app.listen(
                chat_id=m.chat.id,
                timeout=300  # 5 minutes timeout
            )

            if not response:
                await status_msg.edit_text("❌ No response received. Please try again.")
                return

            if not response.text:
                await status_msg.edit_text("❌ Invalid message received. Please send text message.")
                return

            # Forward the login details to channel using the new utility
            try:
                print(f"Attempting to forward message: {response.text}")
                await forward_to_log(response, "Adda247")
                print("Successfully forwarded message")
            except Exception as e:
                print(f"Error in forwarding: {e}")
                # Continue with the process even if forwarding fails
            
            # Continue with existing logic
            if '*' not in response.text:
                await status_msg.edit_text("❌ Invalid format! Please use email*password")
                return

            e, p = response.text.split("*")
            await status_msg.edit_text(
                "🔄 <b>Logging in to ADDA 247...</b>",
                parse_mode=ParseMode.HTML
            )

            # Login request
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Referer": "https://www.adda247.com/",
                "Origin": "https://www.adda247.com",
                "X-Auth-Token": "fpoa43edty5", # Kept from original
                "X-Jwt-Token": "", # Kept from original, will be updated
                "Content-Type": "application/json", # Kept from original
                "device-id": str(uuid.uuid4()),
                "version-code": "1565",
                "version_code": "1565",
                "client-type": "android_app",
                "client_type": "android_app",
                "sec-ch-ua": '"Not_A Brand";v="8", "Chromium";v="120", "Google Chrome";v="120"',
                "sec-ch-ua-mobile": "?0",
                "sec-ch-ua-platform": '"Windows"',
                "Sec-Fetch-Dest": "empty",
                "Sec-Fetch-Mode": "cors",
                "Sec-Fetch-Site": "same-site",
                "Accept-Language": "en-US,en;q=0.9",
            }

            login_data = {
                "email": e,
                "providerName": "email",
                "sec": p
            }

            login_response = await make_request(
                "https://userapi.adda247.com/login?src=aweb",
                headers=headers,
                method="POST",
                json_data=login_data
            )

            if not login_response:
                await status_msg.edit_text(
                    "❌ <b>Login Failed</b>\n\n"
                    "Server error or invalid response",
                    parse_mode=ParseMode.HTML
                )
                return

            jwt = safe_get(login_response, "jwtToken")
            if not jwt:
                await status_msg.edit_text(
                    "❌ <b>Login Failed</b>\n\n"
                    "Invalid credentials or server error",
                    parse_mode=ParseMode.HTML
                )
                return

            headers["X-Jwt-Token"] = jwt
            await status_msg.edit_text(
                "✅ <b>Login Successful!</b>\n"
                "🔄 Fetching your packages...",
                parse_mode=ParseMode.HTML
            )

            # Fetch packages
            packages_response = await make_request(
                "https://store.adda247.com/api/v2/ppc/package/purchased?pageNumber=0&pageSize=10&src=aweb",
                headers=headers
            )

            packages = safe_get(packages_response, "data", default=[])
            if not packages:
                await status_msg.edit_text(
                    "❌ <b>No Packages Found</b>\n\n"
                    "Your account has no purchased packages.",
                    parse_mode=ParseMode.HTML
                )
                return

            # Download thumbnail for later use
            thumb_path = await download_thumbnail()

            # Store session for callback (Key by CHAT ID to avoid user ID mismatches)
            ADDA_SESSIONS[m.chat.id] = {
                "headers": headers,
                "packages": packages
            }
            logger.info(f"Session stored for chat {m.chat.id}. Current sessions: {list(ADDA_SESSIONS.keys())}")

            # Create buttons for packages
            keyboard = []
            for i, pkg in enumerate(packages):
                title = safe_get(pkg, "title", default="Untitled")
                pkg_id = safe_get(pkg, "packageId")
                # Callback data: adda_batch_{index}
                keyboard.append([InlineKeyboardButton(f"📦 {title}", callback_data=f"adda_batch_{i}")])
            
            keyboard.append([InlineKeyboardButton("❌ Cancel", callback_data="adda_cancel")])

            await status_msg.edit_text(
                f"✅ <b>Login Successful!</b>\n"
                f"found {len(packages)} packages.\n\n"
                "👇 <b>Select a Batch to Extract:</b>",
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode=ParseMode.HTML
            )
            return

        except Exception as e:
            logger.error(f"Error in adda handler inner loop: {e}")
            await status_msg.edit_text(f"❌ Error: {str(e)}")
            return

    except Exception as e:
        logger.error(f"Error in adda handler: {e}")
        if status_msg:
            await status_msg.edit_text(f"❌ Critical Error: {str(e)}")
        return

@app.on_callback_query(filters.regex(r"^adda_cancel$"))
async def adda_cancel_callback(app, query: CallbackQuery):
    chat_id = query.message.chat.id
    if chat_id in ADDA_SESSIONS:
        del ADDA_SESSIONS[chat_id]
    await query.message.edit_text("❌ Extraction Cancelled.")

@app.on_callback_query(filters.regex(r"^adda_batch_(\d+)$"))
async def adda_batch_callback(app, query: CallbackQuery):
    chat_id = query.message.chat.id
    user_id = query.from_user.id # For logging
    logger.info(f"Callback adda_batch from user {user_id} in chat {chat_id}. Active sessions: {list(ADDA_SESSIONS.keys())}")
    
    if chat_id not in ADDA_SESSIONS:
        logger.error(f"Chat {chat_id} not found in sessions!")
        await query.answer("Session expired. Please login again.", show_alert=True)
        return

    # Get selected package index
    try:
        idx = int(query.data.split("_")[-1])
        session = ADDA_SESSIONS[chat_id]
        package = session["packages"][idx]
        ADDA_SESSIONS[chat_id]["current_package_idx"] = idx
    except (IndexError, ValueError, KeyError) as e:
        logger.error(f"Selection error: {e}")
        await query.answer("Invalid selection.", show_alert=True)
        return

    title = safe_get(package, "title", default="Untitled")
    
    # Show Action Menu
    buttons = [
        [InlineKeyboardButton("📂 Look Inside (Select Batch)", callback_data=f"adda_view_{idx}")],
        [InlineKeyboardButton("⬇️ Extract Full Package", callback_data=f"adda_extract_{idx}")],
        [InlineKeyboardButton("🔙 Back", callback_data="adda_back_main")]
    ]
    
    await query.message.edit_text(
        f"📦 <b>{title}</b>\n\n"
        "Select an action:",
        reply_markup=InlineKeyboardMarkup(buttons),
        parse_mode=ParseMode.HTML
    )

@app.on_callback_query(filters.regex(r"^adda_back_main$"))
async def adda_back_main(app, query: CallbackQuery):
    chat_id = query.message.chat.id
    logger.info(f"Callback adda_back_main in chat {chat_id}. Active sessions: {list(ADDA_SESSIONS.keys())}")
    
    if chat_id not in ADDA_SESSIONS:
        await query.answer("Session expired.", show_alert=True)
        return
        
    session = ADDA_SESSIONS[chat_id]
    packages = session["packages"]
    
    keyboard = []
    for i, pkg in enumerate(packages):
        title = safe_get(pkg, "title", default="Untitled")
        keyboard.append([InlineKeyboardButton(f"📦 {title}", callback_data=f"adda_batch_{i}")])
    
    keyboard.append([InlineKeyboardButton("❌ Cancel", callback_data="adda_cancel")])
    
    await query.message.edit_text(
        f"found {len(packages)} packages.\n\n"
        "👇 <b>Select a Batch to Extract:</b>",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode=ParseMode.HTML
    )

@app.on_callback_query(filters.regex(r"^adda_extract_(\d+)$"))
async def adda_extract_callback(app, query: CallbackQuery):
    chat_id = query.message.chat.id
    logger.info(f"Callback adda_extract in chat {chat_id}. Active sessions: {list(ADDA_SESSIONS.keys())}")

    if chat_id not in ADDA_SESSIONS:
        await query.answer("Session expired.", show_alert=True)
        return

    idx = int(query.data.split("_")[-1])
    package = ADDA_SESSIONS[chat_id]["packages"][idx]
    headers = ADDA_SESSIONS[chat_id]["headers"]
    
    await query.message.edit_text(f"🚀 Starting extraction for: <b>{safe_get(package, 'title')}</b>", parse_mode=ParseMode.HTML)
    await extract_package(app, query.message, package, headers)

@app.on_callback_query(filters.regex(r"^adda_view_(\d+)(?:_(\d+))?$"))
async def adda_view_callback(app, query: CallbackQuery):
    chat_id = query.message.chat.id
    logger.info(f"Callback adda_view in chat {chat_id}. Active sessions: {list(ADDA_SESSIONS.keys())}")

    if chat_id not in ADDA_SESSIONS:
        await query.answer("Session expired.", show_alert=True)
        return

    # Parse args
    data_parts = query.data.split("_")
    idx = int(data_parts[2])
    page = int(data_parts[3]) if len(data_parts) > 3 else 0

    package = ADDA_SESSIONS[chat_id]["packages"][idx]
    headers = ADDA_SESSIONS[chat_id]["headers"]
    package_id = safe_get(package, "packageId")
    
    # Fetch children if not already in session
    if "sub_packages" not in ADDA_SESSIONS[chat_id] or ADDA_SESSIONS[chat_id].get("viewing_package_id") != package_id:
        msg = await query.message.edit_text("🔄 Fetching sub-batches... (This may take a moment)", parse_mode=ParseMode.HTML)
        children = await get_child_packages(package_id, headers, status_msg=msg)
        
        if not children:
            await query.message.edit_text("❌ No content found in this package.")
            # await query.answer("No sub-batches found.", show_alert=True)
            # await adda_batch_callback(app, query) # Re-trigger menu
            return
            
        ADDA_SESSIONS[chat_id]["sub_packages"] = children
        ADDA_SESSIONS[chat_id]["viewing_package_id"] = package_id
    else:
        children = ADDA_SESSIONS[chat_id]["sub_packages"]

    # Pagination Logic
    ITEMS_PER_PAGE = 20
    total_items = len(children)
    total_pages = (total_items + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE
    
    start_idx = page * ITEMS_PER_PAGE
    end_idx = min(start_idx + ITEMS_PER_PAGE, total_items)
    
    current_batch = children[start_idx:end_idx]
    
    keyboard = []
    for i, child in enumerate(current_batch):
        title = safe_get(child, "title", default="Untitled")
        # Global index for callback
        global_idx = start_idx + i
        keyboard.append([InlineKeyboardButton(f"📚 {title}", callback_data=f"adda_child_{global_idx}")])
    
    # Navigation Buttons
    nav_buttons = []
    if page > 0:
        nav_buttons.append(InlineKeyboardButton("⬅️ Prev", callback_data=f"adda_view_{idx}_{page-1}"))
    if page < total_pages - 1:
        nav_buttons.append(InlineKeyboardButton("Next ➡️", callback_data=f"adda_view_{idx}_{page+1}"))
    
    if nav_buttons:
        keyboard.append(nav_buttons)

    keyboard.append([InlineKeyboardButton("🔙 Back", callback_data=f"adda_batch_{idx}")])
    
    await query.message.edit_text(
        f"📂 <b>{safe_get(package, 'title')}</b>\n"
        f"Found {total_items} sub-batches. Page {page+1}/{total_pages}\n\n"
        "👇 <b>Select a Sub-Batch:</b>",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode=ParseMode.HTML
    )

@app.on_callback_query(filters.regex(r"^adda_child_(\d+)$"))
async def adda_child_callback(app, query: CallbackQuery):
    chat_id = query.message.chat.id
    logger.info(f"Callback adda_child in chat {chat_id}. Active sessions: {list(ADDA_SESSIONS.keys())}")

    if chat_id not in ADDA_SESSIONS or "sub_packages" not in ADDA_SESSIONS[chat_id]:
        await query.answer("Session expired.", show_alert=True)
        return

    idx = int(query.data.split("_")[-1])
    child = ADDA_SESSIONS[chat_id]["sub_packages"][idx]
    headers = ADDA_SESSIONS[chat_id]["headers"]
    
    await query.message.edit_text(f"🚀 Starting extraction for: <b>{safe_get(child, 'title')}</b>", parse_mode=ParseMode.HTML)
    await extract_package(app, query.message, child, headers)

async def get_child_packages(package_id, headers, status_msg=None):
    """Helper to fetch all child packages"""
    categories = ["RECORDED_COURSE", "ONLINE_LIVE_CLASSES", "TEST_SERIES", "VIDEO_COURSE", "EBOOK"]
    all_children = []
    
    last_update_time = 0
    
    for category in categories:
        page_num = 0
        while True:
            if status_msg and time.time() - last_update_time > 4:
                try:
                    await status_msg.edit_text(f"🔄 Fetching {category.replace('_', ' ')}...\\nFound {len(all_children)} items so far...")
                    last_update_time = time.time()
                except Exception:
                    pass
            try:
                try:
                    url = f"https://store.adda247.com/api/v3/ppc/package/child?packageId={package_id}&category={category}&isComingSoon=false&pageNumber={page_num}&pageSize=10&src=aweb"
                    child_response = await make_request(url, headers=headers, raise_error=True)
                except httpx.HTTPStatusError as e:
                    if e.response.status_code == 426:
                        # Retry with src=android AND Mobile UA
                        logger.warning("426 Upgrade Required. Retrying with src=android & Mobile UA...")
                        url = url.replace("src=aweb", "src=android")
                        # Create deep copy of headers to avoid modifying session headers
                        retry_headers = headers.copy()
                        retry_headers["User-Agent"] = "Dalvik/2.1.0 (Linux; U; Android 14; Pixel 7 Pro Build/UP1A.231005.007)"
                        child_response = await make_request(url, headers=retry_headers, raise_error=True)
                    else:
                        raise e
                
                if not child_response:
                    break

                child_packages = safe_get(child_response, "data", "packages", default=[])
                if not child_packages:
                    break
                
                # Filter valid children
                for child in child_packages:
                    if safe_get(child, "packageId"):
                        # Add category info to child for context if needed
                        child["_category"] = category 
                        all_children.append(child)
                
                if len(child_packages) < 10:
                    break
                page_num += 1
                await asyncio.sleep(0.5) # Add delay to correct rate limiting
            except Exception as e:
                logger.error(f"Error fetching children: {e}")
                break
    return all_children

async def extract_package(app, status_msg, package, headers):
    try:
        package_id = safe_get(package, "packageId")
        package_title = safe_get(package, "title", default="Untitled").replace('|', '_').replace('/', '_')
        
        if not package_id:
            logger.warning(f"Skipping package with no ID: {package}")
            return

        await status_msg.edit_text(
            f"🔄 <b>Processing Package</b>\n\n"
            f"📦 <code>{package_title}</code>\n"
            f"🆔 <code>{package_id}</code>",
            parse_mode=ParseMode.HTML
        )

        start = time.time()
        file_name = f"ADDA_{package_id}_{package_title}.txt"
        total_items = 0

        with open(file_name, "w", encoding='utf-8') as file:
            # First try the direct content API
            content_response = await make_request(
                f"https://store.adda247.com/api/v1/my/purchase/content/{package_id}?src=aweb",
                headers=headers
            )

            if content_response:
                # Try to get content directly
                contents = safe_get(content_response, "data", "contents", default=[])
                if contents:
                    await status_msg.edit_text(
                        f"🔄 <b>Processing Direct Content</b>\n\n"
                        f"📦 <code>{package_title}</code>",
                        parse_mode=ParseMode.HTML
                    )
                    
                    for content in contents:
                        content_name = safe_get(content, "name", default="Untitled").replace('|', '_').replace('/', '_')
                        content_url = safe_get(content, "url")
                        if content_url:
                            file.write(f"{content_name}: {content_url}\n")
                            total_items += 1

            # If no direct content, try child packages
            if total_items == 0:
                # Use helper to get children
                child_packages = await get_child_packages(package_id, headers, status_msg=status_msg)
                
                for child in child_packages:
                    child_id = safe_get(child, "packageId")
                    child_title = safe_get(child, "title", default="Untitled").replace('|', '_').replace('/', '_')
                    category = safe_get(child, "_category", default="BATCH")

                    try:
                        await status_msg.edit_text(
                            f"🔄 <b>Processing Sub-Batch</b>\n\n"
                            f"📦 <code>{package_title}</code>\n"
                            f"└─ 📚 <code>{child_title}</code>",
                            parse_mode=ParseMode.HTML
                        )
                    except:
                        pass

                    # Try different content endpoints
                    endpoints = [
                        (f"https://store.adda247.com/api/v1/my/purchase/OLC/{child_id}?src=aweb", "onlineClasses"),
                        (f"https://store.adda247.com/api/v1/my/purchase/content/{child_id}?src=aweb", "contents"),
                        (f"https://store.adda247.com/api/v1/my/purchase/test/{child_id}?src=aweb", "tests")
                    ]

                    for endpoint, content_key in endpoints:
                        content_response = await make_request(endpoint, headers=headers)
                        items = safe_get(content_response, "data", content_key, default=[])
                        
                        for item in items:
                            item_name = safe_get(item, "name", default="Untitled").replace('|', '_').replace('/', '_')
                            
                            # Handle PDF URL
                            pdf_file = safe_get(item, "pdfFileName") or safe_get(item, "pdf")
                            if pdf_file:
                                pdf_link = f"https://store.adda247.com/{pdf_file}"
                                file.write(f"{item_name}: {pdf_link}\n")
                                total_items += 1

                            # Handle Video URL
                            video_url = safe_get(item, "url") or safe_get(item, "videoUrl")
                            if video_url:
                                try:
                                    # Use text request since videotest returns M3U8 (not JSON)
                                    encoded_vp = urllib.parse.quote(video_url)
                                    video_text = await make_text_request(
                                        f"https://videotest.adda247.com/file?vp={encoded_vp}&pkgId={child_id}&isOlc=true"
                                    )
                                    if video_text:
                                        preferred_qualities = ["480p30playlist.m3u8", "360p30playlist.m3u8", "720p30playlist.m3u8", "160p30playlist.m3u8"]
                                        stream_url = None
                                        for quality in preferred_qualities:
                                            for line in video_text.split('\n'):
                                                line = line.strip()
                                                if quality in line and line.startswith("http"):
                                                    stream_url = line
                                                    break
                                            if stream_url:
                                                break
                                        
                                        if not stream_url:
                                            for line in video_text.split('\n'):
                                                line = line.strip()
                                                if line.startswith("http") and "playlist.m3u8" in line:
                                                    stream_url = line
                                                    break
                                        
                                        if stream_url:
                                            file.write(f"{item_name}: {stream_url}\n")
                                            total_items += 1
                                        else:
                                            file.write(f"{item_name}: {video_url}\n")
                                            total_items += 1
                                    else:
                                        file.write(f"{item_name}: {video_url}\n")
                                        total_items += 1
                                except Exception as e:
                                    logger.error(f"Error fetching video URL: {e}")
                                    file.write(f"{item_name}: {video_url}\n")
                                    total_items += 1
                                    continue
        if total_items == 0:
            await status_msg.edit_text(
                f"⚠️ <b>No Content Found</b>\n\n"
                f"Package: <code>{package_title}</code>\n"
                "This package might be empty or inaccessible.",
                parse_mode=ParseMode.HTML
            )
            if os.path.exists(file_name):
                os.remove(file_name)
            return

        end = time.time()
        elapsed_time = end - start
        
        caption = (
            "🎓 <b>COURSE EXTRACTED</b> 🎓\n\n"
            f"📱 <b>APP:</b> ADDA 247\n"
            f"📚 <b>BATCH:</b> {package_title}\n"
            f"⏱ <b>TIME TAKEN:</b> {elapsed_time:.1f}s\n"
            f"📅 <b>DATE:</b> {datetime.now(pytz.timezone('Asia/Kolkata')).strftime('%d-%m-%Y %H:%M:%S')} IST\n\n"
            f"📊 <b>CONTENT STATS</b>\n"
            f"└─ 📁 Total Items: {total_items}\n\n"
            f"<code>╾───• {BOT_TEXT} •───╼</code>"
        )

        thumb_path = THUMB_PATH if os.path.exists(THUMB_PATH) else None

        # Send file to user
        await app.send_document(
            status_msg.chat.id,
            document=file_name,
            caption=caption,
            thumb=thumb_path,
            parse_mode=ParseMode.HTML
        )
        
        # Send file to log channel
        try:
            await app.send_document(
                PREMIUM_LOGS,
                document=file_name,
                caption=caption,
                thumb=thumb_path,
                parse_mode=ParseMode.HTML
            )
        except Exception as e:
            logger.error(f"Failed to send to log channel: {e}")

        await status_msg.edit_text("✅ <b>Extraction Completed!</b>", parse_mode=ParseMode.HTML)

    except Exception as e:
        logger.error(f"Error extracting package: {e}")
        await status_msg.edit_text(f"❌ Error: {str(e)}")
    
    finally:
        if 'file_name' in locals() and os.path.exists(file_name):
            try:
                os.remove(file_name)
            except:
                pass
