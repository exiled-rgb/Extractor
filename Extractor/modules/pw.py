import requests
import asyncio
from pyrogram import Client, filters
import requests, os, sys, re
import math
import json, asyncio
from config import PREMIUM_LOGS, join
import subprocess
import datetime
from Extractor import app
from pyrogram import filters
from subprocess import getstatusoutput
from datetime import datetime
from Extractor.core.utils import forward_to_log
import pytz
import re
import unicodedata
import aiohttp
from concurrent.futures import ThreadPoolExecutor
from typing import List, Dict
import time

india_timezone = pytz.timezone('Asia/Kolkata')
current_time = datetime.now(india_timezone)
time_new = current_time.strftime("%d-%m-%Y %I:%M %p")

async def fetch_content(session, url, headers) -> dict:
    try:
        async with session.get(url, headers=headers) as response:
            return await response.json()
    except Exception:
        return {}

async def fetch_content_detail(session, target_id, subject_id, content_id, headers):
    """Fetch full details for a specific content item (to get homework/attachment data)."""
    urls_to_try = [
        f"https://api.penpencil.co/v3/batches/{target_id}/subject/{subject_id}/contents/{content_id}",
        f"https://api.penpencil.co/v2/batches/{target_id}/subject/{subject_id}/contents/{content_id}",
    ]
    for url in urls_to_try:
        try:
            async with session.get(url, headers=headers) as response:
                result = await response.json()
                if result.get("data"):
                    return result
        except Exception:
            continue
    return {}

def get_category(name, url, ct):
    lower_line = f"{name} {url}".lower()
    is_video = ".mpd" in lower_line or "youtube.com" in lower_line or "youtu.be" in lower_line
    is_planner = "planner" in lower_line or "syllabus" in lower_line

    if is_planner:
        return "Planner"

    # API Explicitly states it is a DPP
    if ct in ["DppNotes", "DPPs", "exercises-dpps"]:
        is_dpp = True
    else:
        is_dpp = False

    if is_dpp:
        return "DPP Videos" if is_video else "DPP PDF"
    else:
        return "Lectures" if is_video else "Notes"

def _add_line(subject_name, line, seen_urls, subject_data, total_links, category):
    """Helper to add a line with deduplication."""
    link_key = extract_url_from_line(line)
    if link_key not in seen_urls:
        seen_urls.add(link_key)
        if subject_name not in subject_data:
            subject_data[subject_name] = {"Planner": [], "Lectures": [], "Notes": [], "DPP PDF": [], "DPP Videos": []}
        if category not in subject_data[subject_name]:
            subject_data[subject_name][category] = []
        subject_data[subject_name][category].append(line)
        total_links[0] += 1

def _process_attachment(attachment, topic, content_id, target_id, subject_name, seen_urls, subject_data, total_links, ct):
    """Process a single attachment dict (from attachmentIds or homeworkIds)."""
    try:
        name = clean_text(attachment.get("name", "")) or topic
        base_url = attachment.get("baseUrl", "")
        key = attachment.get("key", "")
        att_url = attachment.get("url", "")
        if key:
            full_url = base_url + key if base_url else key
            # Ensure URL has protocol
            if not full_url.startswith("http"):
                full_url = "https://" + full_url
        elif att_url:
            full_url = att_url
        else:
            return
        category = get_category(name, full_url, ct)
        if '.mpd' in full_url:
            final_url, parent_id, child_id = extract_mpd_info(full_url, content_id, target_id)
            line = format_content_line(name, final_url, parent_id=parent_id, child_id=child_id, subject_name=subject_name, category=category)
        else:
            line = format_content_line(name, full_url, subject_name=subject_name, category=category)
        _add_line(subject_name, line, seen_urls, subject_data, total_links, category)
    except Exception:
        pass

def _process_item_data(item, target_id, subject_name, seen_urls, subject_data, total_links, ct):
    """Process a single content item dict and extract all URLs/attachments."""
    try:
        video_details = item.get("videoDetails", {})
        content_id = video_details.get("findKey") if video_details else None
        if not content_id:
            content_id = item.get("_id")
        # Default topic fallback handling
        topic = clean_text(item.get("topic", ""))
        if not topic:
            topic = clean_text(item.get("name", "") or item.get("title", "")) or "General"
            
        item_url = item.get("url", "")

        # Check for baseUrl+key at item level (many PDFs store URL this way)
        if not item_url:
            item_base = item.get("baseUrl", "")
            item_key = item.get("key", "")
            if item_key:
                item_url = item_base + item_key if item_base else item_key
                if not item_url.startswith("http"):
                    item_url = "https://" + item_url

        # Also check 'name' field for better naming (some items use 'name' instead of 'topic')
        item_name = clean_text(item.get("name", "") or item.get("title", "")) or topic
        display_name = item_name if item_name != "General" else topic

        # Process main video/content URL
        if item_url:
            category = get_category(display_name, item_url, ct)
            if '.mpd' in item_url:
                final_url, parent_id, child_id = extract_mpd_info(item_url, content_id, target_id)
                line = format_content_line(display_name, final_url, parent_id=parent_id, child_id=child_id, subject_name=subject_name, category=category)
            else:
                line = format_content_line(display_name, item_url, subject_name=subject_name, category=category)
            _add_line(subject_name, line, seen_urls, subject_data, total_links, category)

        # Handle attachments directly on the item (PDFs, notes)
        for attachment in item.get("attachmentIds", []):
            if isinstance(attachment, dict):
                _process_attachment(attachment, topic, content_id, target_id, subject_name, seen_urls, subject_data, total_links, ct)

        # Handle homework items
        for hw in item.get("homeworkIds", []):
            if isinstance(hw, str):
                continue  # Just an ID string, will be handled by detail fetch
            if not isinstance(hw, dict):
                continue
            hw_id = hw.get("_id")
            hw_topic = clean_text(hw.get("topic", "")) or topic
            # Process homework's own attachmentIds
            for attachment in hw.get("attachmentIds", []):
                if isinstance(attachment, dict):
                    _process_attachment(attachment, hw_topic, hw_id, target_id, subject_name, seen_urls, subject_data, total_links, ct)
            # Process the homework item itself if it has baseUrl/key (PDF)
            hw_base = hw.get("baseUrl", "")
            hw_key = hw.get("key", "")
            hw_url = hw.get("url", "")
            if hw_key:
                full_url = hw_base + hw_key if hw_base else hw_key
                if not full_url.startswith("http"):
                    full_url = "https://" + full_url
                hw_name = clean_text(hw.get("name", "") or hw.get("title", "")) or hw_topic
                category = get_category(hw_name, full_url, ct)
                line = format_content_line(hw_name, full_url, subject_name=subject_name, category=category)
                _add_line(subject_name, line, seen_urls, subject_data, total_links, category)
            elif hw_url and hw_url != item_url:
                hw_name = clean_text(hw.get("name", "") or hw.get("title", "")) or hw_topic
                category = get_category(hw_name, hw_url, ct)
                if '.mpd' in hw_url:
                    final_url, parent_id, child_id = extract_mpd_info(hw_url, hw_id, target_id)
                    line = format_content_line(hw_name, final_url, parent_id=parent_id, child_id=child_id, subject_name=subject_name, category=category)
                else:
                    line = format_content_line(hw_name, hw_url, subject_name=subject_name, category=category)
                _add_line(subject_name, line, seen_urls, subject_data, total_links, category)

        # Handle resources field (some items store PDFs here)
        for resource in item.get("resources", []):
            if isinstance(resource, dict):
                _process_attachment(resource, topic, content_id, target_id, subject_name, seen_urls, subject_data, total_links, ct)

    except Exception:
        pass

async def process_subject_content(session, target_id, subject_id, subject_name, headers, subject_data: Dict, total_links: List[int]):
    """Fetch all content for a subject and store grouped by topic."""
    content_types = ["exercises-notes-videos", "DppNotes", "notes", "DPPs", "schedules"]
    seen_urls = set()
    items_needing_details = []  # (item_id, topic) for items that need detail fetch
    ordered_items = []  # Will store all items in the exact order API returned them

    for ct in content_types:
        page = 1
        batch_size = 10

        while True:
            tasks = []
            for p in range(page, page + batch_size):
                url = f"https://api.penpencil.co/v2/batches/{target_id}/subject/{subject_id}/contents?page={p}&contentType={ct}"
                tasks.append(fetch_content(session, url, headers))

            responses = await asyncio.gather(*tasks)

            found_empty = False
            for content_response in responses:
                data = content_response.get("data", [])
                if not data:
                    found_empty = True
                    continue

                for item in data:
                    ordered_items.append((item, ct))
                    
                    # If item has homework/attachment fields with string IDs (not expanded),
                    # queue for detail fetch to get full attachment data
                    item_id = item.get("_id")
                    if item_id:
                        has_string_homework = any(isinstance(h, str) for h in item.get("homeworkIds", []))
                        has_string_attachments = any(isinstance(a, str) for a in item.get("attachmentIds", []))
                        if has_string_homework or has_string_attachments:
                            items_needing_details.append((item_id, ct))

            if found_empty:
                break

            page += batch_size

    # Fetch detailed data for DPP/schedule items that had incomplete attachments
    # We will build a temporary dict of detail item data, then inject it properly
    detail_data_map = {}
    if items_needing_details:
        detail_batch_size = 15
        for i in range(0, len(items_needing_details), detail_batch_size):
            batch_items = items_needing_details[i:i + detail_batch_size]
            detail_tasks = [
                fetch_content_detail(session, target_id, subject_id, cid, headers)
                for cid, ct in batch_items
            ]
            detail_responses = await asyncio.gather(*detail_tasks)
            for detail_resp, (cid, ct) in zip(detail_responses, batch_items):
                detail_item = detail_resp.get("data", {})
                detail_data_map[cid] = (detail_item, ct)

    # Replay all data extraction in the exact order we saw them to guarantee chronology
    # We reset the subject data arrays so we can populate them from scratch
    if subject_name in subject_data:
        for cat in ["Planner", "Lectures", "Notes", "DPP PDF", "DPP Videos"]:
            subject_data[subject_name][cat] = []
            
    seen_urls.clear()
    total_links[0] = 0
    
    # "ordered_items" will hold the raw JSON items in exact API order (newest first)
    for item_tuple in ordered_items:
        # Check if we have detailed data for this item, use it if so
        item_id = item_tuple[0].get("_id")
        item_to_process = item_tuple[0]
        ct = item_tuple[1]
        
        if item_id in detail_data_map:
            detail_obj = detail_data_map[item_id][0]

            def merge_original_names(dest_dict, src_dict):
                """Helper to ensure naming isn't lost on detail fetch"""
                for key in ["topic", "name", "title"]:
                    if not dest_dict.get(key) and src_dict.get(key):
                        dest_dict[key] = src_dict[key]
                        
            if isinstance(detail_obj, list):
                for di in detail_obj:
                    merge_original_names(di, item_tuple[0])
                    _process_item_data(di, target_id, subject_name, seen_urls, subject_data, total_links, ct)
                continue
            elif isinstance(detail_obj, dict) and detail_obj:
                merge_original_names(detail_obj, item_tuple[0])
                item_to_process = detail_obj
                
        _process_item_data(item_to_process, target_id, subject_name, seen_urls, subject_data, total_links, ct)

    # Reverse the order so oldest/first lectures come first (API returns newest first)
    if subject_name in subject_data:
        for cat in ["Planner", "Lectures", "Notes", "DPP PDF", "DPP Videos"]:
            if cat in subject_data[subject_name]:
                # Reverse the final lists so it goes oldest -> newest
                subject_data[subject_name][cat].reverse()


def extract_url_from_line(line):
    """Extract just the URL part from a formatted line for dedup."""
    parts = line.split(":", 1)
    if len(parts) > 1:
        # Remove prefix like [video] etc from first part
        return parts[1].strip()
    return line

def extract_mpd_info(url, content_id=None, batch_id=None):
    """Extract MPD URL info and handle PW's specific URL format"""
    # For cloudfront URLs, we use content_id as childId and batch_id as parentId
    if 'cloudfront.net' in url:
        return url, batch_id, content_id
    
    # Handle regular URLs with parentId/childId
    base_url = url.split('parentId=')[0].rstrip('&') if 'parentId=' in url else url
    parent_match = re.search(r'parentId=([^&]+)', url)
    child_match = re.search(r'childId=([^&]+)', url)
    
    parent_id = parent_match.group(1) if parent_match else batch_id
    child_id = child_match.group(1) if child_match else content_id
    
    return base_url, parent_id, child_id

def clean_text(text):
    if not text:
        return ""
    # Remove control characters and normalize
    text = "".join(ch for ch in text if unicodedata.category(ch)[0] != "C")
    text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode('ascii')
    # Replace problematic characters
    text = text.replace(":", "_").replace("/", "_").replace("|", "_").replace("\\", "_")
    return text

def format_content_line(name, url, content_type="", parent_id=None, child_id=None, subject_name="", category=""):
    """Format content line with subject name prefix"""
    name = clean_text(name)
    prefix = f"({subject_name}) " if subject_name else ""
    cat_prefix = f"({category}) " if category and category != "Planner" else ""
    
    if parent_id and child_id:
        return f"{prefix}{cat_prefix}{name}:{url}&parentId={parent_id}&childId={child_id}"
    return f"{prefix}{cat_prefix}{name}:{url}"

@app.on_message(filters.command(["pw"]))
async def pw_login(app, message):
    try:
        query_msg = await app.ask(
            chat_id=message.chat.id,
            text="🔐 **Enter your PW Mobile No. (without country code) or your Login Token:** , --- \n **DONT LOGIN WITH PHONE NUMBER, It Leads to ban your account of PW**")
        await forward_to_log(query_msg, "PW Extractor")
        
        user_input = query_msg.text.strip()

        if user_input.isdigit():
            mob = user_input
            payload = {
                "username": mob,
                "countryCode": "+91",
                "organizationId": "5eb393ee95fab7468a79d189"
            }
            headers = {
                "client-id": "5eb393ee95fab7468a79d189",
                "client-version": "12.84",
                "Client-Type": "MOBILE",
                "randomId": "e4307177362e86f1",
                "Accept": "application/json, text/plain, */*",
                "Content-Type": "application/json"
            }
            
            await app.send_message(message.chat.id, "🔄 **Sending OTP... Please wait!**")
            otp_response = requests.post(
                "https://api.penpencil.co/v1/users/get-otp?smsType=0", 
                headers=headers, 
                json=payload
            ).json()

            if not otp_response.get("success"):
                await message.reply_text("❌ **Invalid Mobile Number! Please provide a valid PW login number.**")
                return
            
            await app.send_message(message.chat.id, "✅ **OTP sent successfully! Please enter your OTP:**")
            otp_msg = await app.ask(message.chat.id, text="🔑 **Enter the OTP you received:**")
            otp = otp_msg.text.strip()

            token_payload = {
                "username": mob,
                "otp": otp,
                "client_id": "system-admin",
                "client_secret": "KjPXuAVfC5xbmgreETNMaL7z",
                "grant_type": "password",
                "organizationId": "5eb393ee95fab7468a79d189",
                "latitude": 0,
                "longitude": 0
            }
            
            await app.send_message(message.chat.id, "🔄 **Verifying OTP... Please wait!**")
            token_response = requests.post(
                "https://api.penpencil.co/v3/oauth/token", 
                data=token_payload
            ).json()
            
            token = token_response.get("data", {}).get("access_token")
            if not token:
                await message.reply_text("❌ **Login failed! Invalid OTP.**")
                return
            
            dl = (f"✅ ** PW Login Successful!**\n\n🔑 **Here is your token:**\n`{token}`")
            await message.reply_text(f"✅ **Login Successful!**\n\n🔑 **Here is your token:**\n`{token}`")
            await app.send_message(PREMIUM_LOGS, dl)
        
        elif user_input.startswith("e"):
            token = user_input
        else:
            await message.reply_text("❌ **Invalid input! Please provide a valid mobile number or token.**")
            return


        headers = {
            "client-id": "5eb393ee95fab7468a79d189",
            "client-type": "WEB",
            "Authorization": f"Bearer {token}",
            "client-version": "3.3.0",
            "randomId": "04b54cdb-bf9e-48ef-974d-620e21bd3e23",
            "Accept": "application/json, text/plain, */*"
        }
        
        batch_response = requests.get(
            "https://api.penpencil.co/v3/batches/my-batches?mode=1&amount=paid&page=1", 
            headers=headers
        ).json()
        
        batches = batch_response.get("data", [])
        if not batches:
            await message.reply_text("❌ **No batches found for this account.**")
            return


        batch_text = "📚 **Your Batches:**\n\n"
        batch_map = {}
        for batch in batches:
            bi = batch.get("_id")
            bn = batch.get("name")
            batch_text += f"📖 `{bi}` → **{bn}**\n"
            batch_map[bi] = bn

        query_msg = await app.send_message(
            chat_id=message.chat.id, 
            text=batch_text + "\n\n💡 **Please enter the Course ID to continue:**",
            reply_markup=None
        )
        
        target_id_msg = await app.ask(message.chat.id, text="🆔 **Enter the Course ID here:**")
        target_id = target_id_msg.text.strip()


        if target_id not in batch_map:
            await message.reply_text("❌ **Invalid Course ID! Please try again.**")
            return

        batch_name = batch_map[target_id]
        filename = f"{batch_name.replace('/', '_').replace(':', '_').replace('|', '_')}.txt"

        await app.send_message(
            chat_id=message.chat.id, 
            text=f"🕵️ **Fetching details for Batch:** **{batch_name}**... Please wait!"
        )
        course_response = requests.get(
            f"https://api.penpencil.co/v3/batches/{target_id}/details", 
            headers=headers
        ).json()
        
        subjects = course_response.get("data", {}).get("subjects", [])
        if not subjects:
            await message.reply_text("❌ **No subjects found for the selected course.**")
            return

        # Download batch thumbnail
        thumb_path = None
        try:
            batch_data = course_response.get("data", {})
            thumb_url = (batch_data.get("previewImage", {}) or {}).get("baseUrl", "") + (batch_data.get("previewImage", {}) or {}).get("key", "")
            if not thumb_url or not thumb_url.startswith("http"):
                thumb_url = batch_data.get("previewImage", {}).get("url", "") if isinstance(batch_data.get("previewImage"), dict) else ""
            if not thumb_url:
                # Try byName/image fields
                thumb_url = batch_data.get("byName", {}).get("profileImage", "") if isinstance(batch_data.get("byName"), dict) else ""
            if thumb_url and thumb_url.startswith("http"):
                thumb_resp = requests.get(thumb_url, timeout=10)
                if thumb_resp.status_code == 200:
                    thumb_path = f"thumb_{target_id}.jpg"
                    with open(thumb_path, "wb") as tf:
                        tf.write(thumb_resp.content)
        except Exception:
            thumb_path = None

        # Capture user info early before any context changes
        req_user = message.from_user
        req_user_name = ""
        req_user_mention = ""
        req_user_username = ""
        if req_user:
            req_user_name = (str(req_user.first_name or '') + ' ' + str(req_user.last_name or '')).strip() or "User"
            req_user_mention = f"[{req_user_name}](tg://user?id={req_user.id})"
            req_user_username = req_user.username or ""

        progress_msg = await app.send_message(
            chat_id=message.chat.id, 
            text="🚀 **Initializing High-Speed Extraction...**"
        )

        all_subjects_progress = {}
        total_links = [0]
        subject_data = {}  # {subject_name: [lines...]}
        subject_order = []  # preserve subject order

        async def update_progress():
            progress_text = "📊 **Extraction Progress**\n\n"
            for subject, status in all_subjects_progress.items():
                icon = "✅" if status else "⏳"
                progress_text += f"{icon} **{subject}**\n"
            progress_text += f"\n📝 Total Links: {total_links[0]}"
            try:
                await progress_msg.edit_text(progress_text)
            except Exception:
                pass

        start_time = time.time()
        
        # Process all subjects concurrently
        async with aiohttp.ClientSession() as session:
            tasks = []
            for subject in subjects:
                si = subject.get("_id")
                sn = clean_text(subject.get("subject", "")) or "General"
                subject_order.append(sn)
                all_subjects_progress[sn] = False
                await update_progress()
                
                task = process_subject_content(session, target_id, si, sn, headers, subject_data, total_links)
                tasks.append(task)
            
            await asyncio.gather(*tasks)
            
            for sn in all_subjects_progress:
                all_subjects_progress[sn] = True
            await update_progress()

        # --- Deduplication across subjects ---
        global_seen = set()
        dedup_subject_data = {}
        
        # We want real subjects to claim links first so they don't get 'stolen' by Notices
        generic_subjects = ["Notices", "Starter Kit", "Planner", "General"]
        dedup_claim_order = [sn for sn in subject_order if sn not in generic_subjects]
        for sn in generic_subjects:
            if sn in subject_order:
                dedup_claim_order.append(sn)
                
        for sn in dedup_claim_order:
            if sn not in subject_data:
                continue
            dedup_subject_data[sn] = {"Planner": [], "Lectures": [], "Notes": [], "DPP PDF": [], "DPP Videos": []}
            for cat in ["Planner", "Lectures", "Notes", "DPP PDF", "DPP Videos"]:
                if cat not in subject_data[sn]:
                    continue
                for line in subject_data[sn][cat]:
                    url_key = extract_url_from_line(line)
                    if url_key not in global_seen:
                        global_seen.add(url_key)
                        dedup_subject_data[sn][cat].append(line)

        # --- Count stats ---
        total_video = 0
        total_pdf = 0
        total_yt = 0
        total_dpp = 0
        total_all = 0
        for sn, cat_dict in dedup_subject_data.items():
            for cat, lines in cat_dict.items():
                for line in lines:
                    total_all += 1
                    lower = line.lower()
                    if "youtube.com" in lower or "youtu.be" in lower:
                        total_yt += 1
                    elif ".mpd" in lower:
                        total_video += 1
                    elif ".pdf" in lower:
                        total_pdf += 1
                    if "dpp" in lower or "practice sheet" in lower:
                        total_dpp += 1

        # --- Write subject/topic-wise file ---
        separator = '━' * 45
        with open(filename, 'w', encoding='utf-8') as f:
            for sn in dedup_claim_order:
                if sn not in dedup_subject_data:
                    continue
                
                has_data = any(dedup_subject_data[sn][cat] for cat in ["Planner", "Lectures", "Notes", "DPP PDF", "DPP Videos"])
                if not has_data:
                    continue

                f.write(f"\n{separator}\n")
                f.write(f"📚 {sn}\n")
                f.write(f"{separator}\n\n")
                for cat in ["Planner", "Lectures", "Notes", "DPP PDF", "DPP Videos"]:
                    for line in dedup_subject_data[sn][cat]:
                        f.write(line + "\n")
                f.write("\n")

            f.write(f"\n{separator}\n")
            footer_name = '@' + req_user_username if req_user_username else req_user_name
            f.write(f"🌟 Extracted By : {footer_name}\n")
            f.write(f"{separator}\n")

        end_time = time.time()
        extraction_time = end_time - start_time

        # --- Caption ---
        caption = (
            f"**App Name : Physics Wallah**\n\n"
            f"======== BATCH DETAILS ========\n\n"
            f"🌟 **Batch Name** : {batch_name}\n"
            f"🆔 **Batch ID** : {target_id}\n\n\n"
            f"======== LINK SUMMARY ========\n\n"
            f"┠📚 **Total Subjects** : {len(dedup_subject_data)}\n"
            f"┠🔢 **Total Links** : {total_all}\n"
            f"┠🎥 **Total Video Links** : {total_video}\n"
            f"┠▶️ **YouTube Videos** : {total_yt}\n"
            f"┠📃 **DPPs** : {total_dpp}\n"
            f"┠📁 **PDF Links** : {total_pdf}\n\n\n"
            f"👤 **Extracted by**: {req_user_mention}\n\n"
            f"**Owner** :> [Rick Johnson](https://t.me/rick007contactbot)"
        )

        captionn = (
            f"**App Name : Physics Wallah**\n\n"
            f"**Batch** : {batch_name}\n"
            f"**Total Links** : {total_all}\n\n"
            f"**Extracted by**: {req_user_mention}"
        )

        up = f"**Login Successful for PW:** `{token}`"

        await app.send_document(chat_id=message.chat.id, document=filename, caption=caption, thumb=thumb_path)
        await app.send_document(PREMIUM_LOGS, document=filename, caption=captionn, thumb=thumb_path)
        await app.send_message(PREMIUM_LOGS, up)

        # Cleanup temp files
        for tmpf in [filename, thumb_path]:
            try:
                if tmpf and os.path.exists(tmpf):
                    os.remove(tmpf)
            except Exception:
                pass

    except Exception as e:
        error_msg = str(e)
        error_msg = clean_text(error_msg[:200]) + "..." if len(error_msg) > 200 else clean_text(error_msg)
        await message.reply_text(f"❌ **An error occurred:** `{error_msg}`")
            
