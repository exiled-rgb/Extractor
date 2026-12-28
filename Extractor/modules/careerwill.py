
import os
import requests
import threading
import asyncio
import json
import time
import random
import uuid
from bs4 import BeautifulSoup
from pyrogram import Client, filters
from pyrogram.types import Message
from config import PREMIUM_LOGS, BOT_TEXT, THUMB_URL
from Extractor import app
from Extractor.core.utils import forward_to_log
import shutil
import cloudscraper
import base64
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

# Global Scraper
session = cloudscraper.create_scraper()

# AES Logic for cwkey
def generate_cwkey():
    try:
        key = b"E12K7l97Z7wCo3Gu" # 16 chars
        iv = b"mOk15J2m12qZ2tKI"  # 16 chars
        
        # Plaintext: timestamp_ms + "||" + "crwillweb@4598"
        ts = str(int(time.time() * 1000))
        plaintext = f"{ts}||crwillweb@4598".encode('utf-8')
        
        cipher = AES.new(key, AES.MODE_CBC, iv)
        # JS uses default padding (PKCS7 block padding which pad() does)
        encrypted = cipher.encrypt(pad(plaintext, AES.block_size))
        
        return base64.b64encode(encrypted).decode('utf-8')
    except Exception as e:
        print(f"cwkey Error: {e}")
        return "2Eyql/aHgwksnU/BipuEnCr+2963fL2NvnzTF1RkHUM=" # Fallback (likely expired)

def update_headers():
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Origin": "https://web.careerwill.com",
        "Referer": "https://web.careerwill.com/",
        "cwkey": generate_cwkey(),
        "appver": "1",
        "apptype": "web"
    })

# Initialize headers
update_headers()

# API Endpoints
LOGIN_URL = "https://wbspec.crwilladmin.com/api/v1/login"
WEB_BASE = "https://web.careerwill.com"

# Helper to get Build ID
def get_build_id():
    try:
        r = session.get(f"{WEB_BASE}/login")
        soup = BeautifulSoup(r.text, 'html.parser')
        next_data = soup.find("script", id="__NEXT_DATA__")
        if next_data:
            data = json.loads(next_data.string)
            return data['buildId']
        return None
    except Exception as e:
        print(f"Error getting Build ID: {e}")
        return None

# Download thumbnail
def download_thumbnail(url):
    try:
        response = session.get(url)
        if response.status_code == 200:
            thumb_path = f"thumb_{uuid.uuid4().hex}.jpg"
            with open(thumb_path, "wb") as f:
                f.write(response.content)
            return thumb_path
        return None
    except Exception:
        return None

# Helper to get VdoCrypt Stream URL
def get_vdocrypt_stream(vid, device_imei):
    try:
        token = session.cookies.get("token", domain="web.careerwill.com")
        if not token:
            # Try getting from wbspec domain if not in web
            token = session.cookies.get("token")
            
        if not token:
            print("VdoCrypt Error: No token found in cookies")
            return None

        url = "https://wbspec.crwilladmin.com/api/v1/livestreamToken"
        params = {
            "vid": vid,
            "type": "vdocrypt",
            "module": "batch",
            "deviceType": "1",
            "deviceId": device_imei,
            "version": "2",
            "deviceName": "Chrome"
        }
        
        # Ensure headers are fresh
        headers = session.headers.copy()
        headers["token"] = token
        
        r = session.get(url, params=params, headers=headers)
        if r.status_code == 200:
            data = r.json()
            # Path: data -> meta -> link -> file_url
            if "data" in data and "meta" in data["data"] and "link" in data["data"]["meta"]:
                 return data["data"]["meta"]["link"].get("file_url")
        else:
            print(f"VdoCrypt API Error {r.status_code}: {r.text}")
            
        return None
    except Exception as e:
        print(f"Error fetching VdoCrypt stream for {vid}: {e}")
        return None

# -------------------- Downloader Function ---------------------
async def careerdl(app, message, build_id, batch_id, topic_ids, prog, batch_name, device_imei):
    result_text = ""
    total_videos = 0
    total_notes = 0
    total_topics = len(topic_ids)
    current_topic_count = 0
    start_time = time.time()
    
    # Download thumbnail
    thumb_path = download_thumbnail(THUMB_URL)

    # Base URL for course content
    # https://web.careerwill.com/_next/data/{build_id}/class.json?type=class&id={batch_id}&view=Grid&batch_type=my
    base_data_url = f"{WEB_BASE}/_next/data/{build_id}/class.json"

    for topic_id in topic_ids:
        current_topic_count += 1
        try:
            params = {
                "type": "class",
                "id": batch_id,
                "view": "Grid",
                "batch_type": "my",
                "topic_id": topic_id
            }
            
            response = session.get(base_data_url, params=params)
            if response.status_code != 200:
                continue
                
            data = response.json()
            page_props = data.get("pageProps", {})
            
            # Get Topic Name
            active_topic = page_props.get("activeTopic", {})
            topic_name = active_topic.get("name", f"Topic {topic_id}")
            
            # Process Videos
            batch_class_data = page_props.get("batchClassData", {})
            classes = batch_class_data.get("classes", [])
            classes.reverse()

            
            # Update Progress
            elapsed_time = time.time() - start_time
            if current_topic_count > 0:
                avg_time = elapsed_time / current_topic_count
                eta = avg_time * (total_topics - current_topic_count)
            else:
                eta = 0
                
            elapsed_str = f"{int(elapsed_time//60)}m {int(elapsed_time%60)}s"
            eta_str = f"{int(eta//60)}m {int(eta%60)}s"

            progress_msg = (
                "🔄 <b>Processing Course</b>\n"
                f"├─ Batch: {batch_name}\n"
                f"├─ Topic: {current_topic_count}/{total_topics}\n"
                f"├─ Current: <code>{topic_name}</code>\n"
                f"├─ Extracted: {total_videos + total_notes}\n"
                f"├─ Time: {elapsed_str}\n"
                f"└─ ETA: {eta_str}"
            )
            try:
                await prog.edit_text(progress_msg)
            except:
                pass

            # Extract Videos
            curr_videos = 0
            for video in classes:
                lesson_name = video.get("lessonName", "Untitled")
                lesson_ext = video.get("lessonExt", "")
                lesson_url = video.get("lessonUrl", "")
                
                vid_link = ""
                # Handle vdocrypt or empty lessonUrl
                if lesson_ext == "vdocrypt":
                     # For VdoCrypt, we need to fetch the actual m3u8 link using the API
                     v_id = video.get('id')
                     
                     if v_id:
                         m3u8_url = get_vdocrypt_stream(v_id, device_imei)
                         if m3u8_url:
                             vid_link = m3u8_url
                         else:
                             vid_link = f"[Error-VdoCrypt] ID: {v_id} (Fetch Failed)"
                     else:
                         vid_link = f"[Error-VdoCrypt] No ID found" 
                        
                elif lesson_ext == "youtube":
                    vid_link = f"https://www.youtube.com/embed/{lesson_url}"
                else:
                    vid_link = lesson_url

                if vid_link:
                    result_text += f"{lesson_name}: {vid_link}\n"
                    curr_videos += 1
            
            total_videos += curr_videos
            
            # Extract Notes
            notes_data = page_props.get("notesData", {})
            notes_list = notes_data.get("notesDetails", [])
            
            for note in reversed(notes_list):
                 doc_title = note.get("docTitle", "Untitled Note")
                 doc_url = note.get("docUrl", "")
                 if doc_url:
                     line = f"{doc_title}: {doc_url}\n"
                     if line not in result_text:
                         result_text += line
                         total_notes += 1

        except Exception as e:
            print(f"Error fetching topic {topic_id}: {e}")
            continue

    # Save and Send
    if not result_text:
        await prog.edit_text("❌ No content found or extraction failed.")
        return

    file_name = f"{batch_name.replace('/', '_').replace(':', '')}.txt"
    with open(file_name, 'w', encoding='utf-8') as f:
        f.write(result_text)

    caption = (
        "🎓 <b>COURSE EXTRACTED</b> 🎓\n\n"
        "📱 <b>APP:</b> CareerWill (Web)\n"
        f"📚 <b>BATCH:</b> {batch_name}\n"
        f"📊 <b>STATS:</b> {total_videos} Videos | {total_notes} PDFs\n"
        f"🚀 <b>Extracted by:</b> @{(await app.get_me()).username}\n\n"
        f"<code>╾───• {BOT_TEXT} •───╼</code>"
    )

    try:
        await app.send_document(
            message.chat.id,
            document=file_name,
            caption=caption,
            thumb=thumb_path
        )
        if PREMIUM_LOGS:
             # Check if CHANNEL_ID is int or str and valid
             try:
                 await app.send_document(
                    PREMIUM_LOGS,
                    document=file_name,
                    caption=caption,
                    thumb=thumb_path
                )
             except Exception as ch_err:
                 print(f"Channel Upload Info: {ch_err}")

    except Exception as e:
        await prog.edit_text(f"Error uploading: {e}")
    finally:
        await prog.delete()
        if os.path.exists(file_name):
            os.remove(file_name)
        if thumb_path and os.path.exists(thumb_path):
            os.remove(thumb_path)

# -------------------- Main Command Handler ---------------------
@app.on_message(filters.command("cw") & filters.private)
async def career_will(app: Client, message: Message):
    try:
        welcome_msg = (
            "🔹 <b>CareerWill Extractor (Web) + CloudScraper</b> 🔹\n\n"
            "Send <b>Phone*Password</b>\n"
            "Example: <code>9876543210*mypassword</code>"
        )
        input1 = await app.ask(message.chat.id, welcome_msg)
        await forward_to_log(input1, "Careerwill Extractor")
        raw_text = input1.text.strip()
        
        if "*" not in raw_text:
            await message.reply("❌ Invalid Format. Use Phone*Password")
            return
            
        user, pwd = raw_text.split("*", 1)
        
        # Refresh Headers (New cwkey timestamp)
        update_headers()
        
        # LOGIN
        msg = await message.reply("🔄 Logging in...")
        
        build_id = get_build_id()
        if not build_id:
            await msg.edit("❌ Failed to fetch Build ID from website.")
            return

        login_payload = {
            "userid": user,
            "pwd": pwd,
            "deviceIMEI": uuid.uuid4().hex,
            "deviceModel": "ChromeCDM",
            "deviceType": "web",
            "deviceVersion": "120.0.0.0"
        }
        
        try:
            # Using cloudscraper session
            r = session.post(LOGIN_URL, json=login_payload)
            
            # Debugging Output if not 200
            if r.status_code != 200:
                # Print first 200 chars of response to see if it's HTML or error msg
                debug_text = r.text[:200]
                await msg.edit(f"❌ Login Failed [Status {r.status_code}]: {debug_text}")
                return
                
            r_json = r.json()
            
            # SESSION COOKIE FIX:
            # The Web API (Next.js) needs the 'token' cookie which is returned in the JSON body
            # but NOT automatically set as a cookie by the wbspec backend.
            if 'data' in r_json and 'token' in r_json['data']:
                token = r_json['data']['token']
                session.cookies.set("token", token, domain="web.careerwill.com")
            else:
                 await msg.edit("❌ Login Success but Token not found in response.")
                 return

        except json.JSONDecodeError:
            await msg.edit(f"❌ JSON Error. Raw Response: {r.text[:200]}")
            return
        except Exception as e:
            await msg.edit(f"❌ Login Request Error: {e}")
            return
            
        # FETCH BATCHES
        await msg.edit("🔄 Fetching Batches...")
        
        batch_list_url = f"{WEB_BASE}/_next/data/{build_id}/live-classes.json"
        try:
            r_batches = session.get(batch_list_url, params={
                "view": "Grid",
                "interface_id": "1",
                "batch_type": "my"
            })
            
            if r_batches.status_code != 200:
                await msg.edit(f"❌ Failed to fetch batches. Status: {r_batches.status_code}")
                return
                
            batch_data = r_batches.json()
            my_batches = batch_data.get("pageProps", {}).get("myBatchData", [])
            
            if not my_batches:
                await msg.edit("❌ No Batches Found.")
                return
                
            # List Batches
            batch_text = "📚 <b>Your Batches</b>\n\n"
            batch_map = {}
            for b in my_batches:
                bid = str(b.get("id"))
                name = b.get("batchName", "Unknown")
                batch_text += f"<code>{bid}</code> : {name}\n"
                batch_map[bid] = name
                
            await message.reply(batch_text)
            
        except Exception as e:
            await msg.edit(f"❌ Error listing batches: {e}")
            return
            
        # SELECT BATCH
        input2 = await app.ask(message.chat.id, "🆔 Send the <b>Batch ID</b>:")
        batch_id = input2.text.strip()
        
        if batch_id not in batch_map:
            await message.reply("⚠️ Warning: ID not in list, trying anyway...")
            batch_name = "Unknown Batch"
        else:
            batch_name = batch_map[batch_id]
            
        # FETCH TOPICS
        class_url = f"{WEB_BASE}/_next/data/{build_id}/class.json"
        
        try:
           r_topics = session.get(class_url, params={
               "type": "class",
               "id": batch_id,
               "view": "Grid",
               "batch_type": "my"
           })
           
           topic_data = r_topics.json()
           topics_list = topic_data.get("pageProps", {}).get("topics", [])
           
           topic_msg = "📑 <b>Topics</b>\n\n"
           all_topic_ids = []
           
           for t in topics_list:
               tid = t.get("id")
               tname = t.get("topicName")
               topic_msg += f"<code>{tid}</code> : {tname}\n"
               all_topic_ids.append(str(tid))
               
           all_topics_str = "&".join(all_topic_ids)
           topic_msg += f"\nUsage: <code>{all_topics_str}</code> (Auto-Generated ALL)"
           
           await message.reply(topic_msg)
           
        except Exception as e:
            await message.reply(f"❌ Error fetching topics: {e}")
            return
            
        # SELECT TOPICS
        input3 = await app.ask(message.chat.id, "📝 Send <b>Topic IDs</b> separated by `&`:")
        topic_input = input3.text.strip()
        topic_ids = topic_input.split("&")
        
        # START EXTRACTION
        prog = await message.reply("🚀 Starting Extraction...")
        
        threading.Thread(target=lambda: asyncio.run(
            careerdl(app, message, build_id, batch_id, topic_ids, prog, batch_name, login_payload["deviceIMEI"])
        )).start()
        
    except Exception as e:
        await message.reply(f"❌ Critical Error: {e}")
