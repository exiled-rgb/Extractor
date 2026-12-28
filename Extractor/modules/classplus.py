import requests
import json
import random
import uuid
import time
import asyncio
import io
import aiohttp
from pyrogram import Client, filters
import os
from Extractor import app
import cloudscraper
import concurrent.futures
import re
from config import PREMIUM_LOGS, join,BOT_TEXT
from datetime import datetime
import pytz
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
from base64 import b64encode
import urllib.parse

india_timezone = pytz.timezone('Asia/Kolkata')
current_time = datetime.now(india_timezone)
time_new = current_time.strftime("%d-%m-%Y %I:%M %p")

thumb = os.path.join(os.path.dirname(__file__), "logo.jpg")

apiurl = "https://api.classplusapp.com"
s = cloudscraper.create_scraper() 

# Pool of real Android devices for randomization
_ANDROID_DEVICES = [
    ("Samsung_Galaxy S21_SDK-31", "samsung"),
    ("Samsung_Galaxy S22_SDK-33", "samsung"),
    ("Samsung_Galaxy A52_SDK-30", "samsung"),
    ("Samsung_Galaxy A53_SDK-33", "samsung"),
    ("Samsung_Galaxy M31_SDK-30", "samsung"),
    ("Xiaomi_Redmi Note 10_SDK-30", "xiaomi"),
    ("Xiaomi_Redmi Note 11_SDK-31", "xiaomi"),
    ("Xiaomi_Redmi 9_SDK-29", "xiaomi"),
    ("Xiaomi_POCO X3_SDK-30", "xiaomi"),
    ("Xiaomi_Redmi Note 12_SDK-33", "xiaomi"),
    ("OnePlus_Nord CE 2_SDK-31", "oneplus"),
    ("OnePlus_9R_SDK-31", "oneplus"),
    ("Realme_Narzo 50_SDK-31", "realme"),
    ("Realme_8 Pro_SDK-30", "realme"),
    ("Oppo_A74_SDK-30", "oppo"),
    ("Oppo_Reno 7_SDK-31", "oppo"),
    ("Vivo_V23_SDK-31", "vivo"),
    ("Vivo_Y21_SDK-30", "vivo"),
    ("Motorola_Moto G60_SDK-30", "motorola"),
    ("Nokia_G20_SDK-30", "nokia"),
]

def generate_device():
    """Generate a random Android mobile device identity."""
    device_id = uuid.uuid4().hex[:16]  # 16-char hex like a real Android device id
    device_details, _ = random.choice(_ANDROID_DEVICES)
    return device_id, device_details

# Encryption Helper 
def encrypt_url(url: str) -> str:
    KEY = bytes.fromhex("d62acaa3a9aaab68667cabdb850d4620")
    IV = bytes.fromhex("f12aa767375c0e58fa0b73c9bb9cb06f")
    
    cipher = AES.new(KEY, AES.MODE_CBC, IV)
    encrypted_bytes = cipher.encrypt(pad(url.encode(), AES.block_size))
    # no_colon=True means directly b64encode the bytes 
    encrypted_b64 = b64encode(encrypted_bytes).decode()
    return "rickcoder007://" + encrypted_b64

@app.on_message(filters.command(["cp"]))
async def classplus_txt(app, message):
    # Step 1: Ask for details
    details = await app.ask(message.chat.id, 
        "🔹 <b>🦅Golden Eagle🦅</b> 🔹\n\n"
        "Send **ID & Password** in this format:\n"
        "<code>ORG_CODE*Mobile</code>\n\n"
        "Example:\n"
        "- <code>ABCD*9876543210</code>\n"
        "- <code>eyJhbGciOiJIUzI1NiIsInR5cCI6...</code>"
    )
    user_input = details.text.strip()

    if "*" in user_input:
        try:
            org_code, mobile = user_input.split("*")
            
            # Generate unique device per session
            device_id, device_details = generate_device()
            
            # Headers
            headers = {
                "User-Agent": "Mobile-Android",
                "App-Version": "1.4.95.1",
                "Api-Version": "51",
                "Device-Id": device_id,
                "Device-Details": device_details,
                "region": "IN",
                "accept-language": "en",
                "x-chrome-version": "132.0.6834.163",
                "Build-Number": "51",
                "isReviewerOn": "0",
                "is-apk": "0",
                "Content-Type": "application/json;charset=utf-8", # Kept for safety
            }
            
            # Step 2: Fetch Organization Details 
            org_response = s.get(f"{apiurl}/v2/orgs/{org_code}", headers=headers).json()
            org_id = org_response["data"]["orgId"]
            org_name = org_response["data"]["orgName"]

            # Step 3: Generate OTP (Payload)
            otp_payload = {
                "countryExt": "91",
                "mobile": mobile,
                "viaSms": 1,
                "orgId": org_id,
                "eventType": "login",
                "otpHash": "j7ej6eW5VOl"
            }
             
            otp_response = s.post(f"{apiurl}/v2/otp/generate", json=otp_payload, headers=headers)
            print(otp_response)

            if otp_response.status_code == 200:
                otp_data = otp_response.json()
                session_id = otp_data['data']['sessionId']
                print(session_id)

                # Step 4: Ask for OTP
                user_otp = await app.ask(message.chat.id, 
                    "📱 <b>OTP Verification</b>\n\n"
                    "OTP has been sent to your mobile number.\n"
                    "Please enter the OTP to continue.", 
                    timeout=300
                )

                if user_otp.text.isdigit():
                    otp = user_otp.text.strip()
                    print(otp)

                    # Step 5: Verify OTP (Payload)
                    verify_payload = {
                        "otp": otp,
                        "sessionId": session_id,
                        "orgId": org_id,
                        "fingerprintId": device_id,
                        "viaLiveTrialLink": 0,
                        "countryExt": "91",
                        "mobile": mobile
                    }
                    
                    verify_response = s.post(f"{apiurl}/v2/users/verify", json=verify_payload, headers=headers)
                    

                    if verify_response.status_code == 200:
                        verify_data = verify_response.json()

                        if verify_data['status'] == 'success':
                            # OTP Verified - Proceed with Login
                            token = verify_data['data']['token']
                            s.headers['x-access-token'] = token
                            await message.reply_text(
                                "✅ <b>Login Successful!</b>\n\n"
                                "🔑 <b>Your Access Token:</b>\n"
                                f"<code>{token}</code>"
                            )
                            await app.send_message(PREMIUM_LOGS, 
                                "✅ <b>New Login Alert</b>\n\n"
                                "🔑 <b>Access Token:</b>\n"
                                f"<code>{token}</code>"
                            )
                            

                            headers = {
                                 'x-access-token': token,
                                 "User-Agent": "Mobile-Android",
                                 "App-Version": "1.4.95.1",
                                 "Api-Version": "51",
                                 "Device-Id": device_id,
                                 "Device-Details": device_details,
                                 "region": "IN",
                                 "accept-language": "en",
                                 "x-chrome-version": "132.0.6834.163",
                                 "Build-Number": "51",
                                 "isReviewerOn": "0",
                                 "is-apk": "0",
                             }
                            response = s.get(f"{apiurl}/v2/courses?tabCategoryId=1", headers=headers)  # Corrected indentation here
                            if response.status_code == 200:
                                courses = response.json()["data"]["courses"]
                                s.session_data = {"token": token, "device_id": device_id, "device_details": device_details, "courses": {course["id"]: course["name"] for course in courses}}
                                await fetch_batches(app, message, org_name)
                            else:
                                await message.reply("NO BATCH FOUND ")


                    elif verify_response.status_code == 201:
                        email = str(uuid.uuid4()).replace('-', '') + "@gmail.com"
                        abcdefg_payload = {
                            "contact": {
                                "email": email,
                                "countryExt": "91",
                                "mobile": mobile
                            },
                            "fingerprintId": device_id,
                            "name": "name",
                            "orgId": org_id,
                            "orgName": org_name,
                            "otp": otp,
                            "sessionId": session_id,
                            "type": 1,
                            "viaEmail": 0,
                            "viaSms": 1
                        }
    
                        abcdefg_response = s.post("https://api.classplusapp.com/v2/users/register", json=abcdefg_payload, headers=headers)
                        

                        if abcdefg_response.status_code == 200:
                            abcdefg_data = abcdefg_response.json()
                            token = abcdefg_data['data']['token']
                            s.headers['x-access-token'] = token
                        
                            await message.reply_text(f"<blockquote> Login successful! Your access token for future use:\n\n`{token}` </blockquote>")
                            await app.send_message(PREMIUM_LOGS, f"<blockquote>Login successful! Your access token for future use:\n\n`{token}` </blockquote>")
                    
                    elif verify_response.status_code == 409:

                        email = str(uuid.uuid4()).replace('-', '') + "@gmail.com"
                        abcdefg_payload = {
                            "contact": {
                                "email": email,
                                "countryExt": "91",
                                "mobile": mobile
                            },
                            "fingerprintId": device_id,
                            "name": "name",
                            "orgId": org_id,
                            "orgName": org_name,
                            "otp": otp,
                            "sessionId": session_id,
                            "type": 1,
                            "viaEmail": 0,
                            "viaSms": 1
                        }
    
                        abcdefg_response = s.post("https://api.classplusapp.com/v2/users/register", json=abcdefg_payload, headers=headers)
                        
                        

                        if abcdefg_response.status_code == 200:
                            abcdefg_data = abcdefg_response.json()
                            token = abcdefg_data['data']['token']
                            s.headers['x-access-token'] = token
                        
                            await message.reply_text(f"<blockquote> Login successful! Your access token for future use:\n\n`{token}` </blockquote>")
                            await app.send_message(PREMIUM_LOGS, f"<blockquote>Login successful! Your access token for future use:\n\n`{token}` </blockquote>")
                            

                            headers = {
                                 'x-access-token': token,
                                 "User-Agent": "Mobile-Android",
                                 "App-Version": "1.4.95.1",
                                 "Api-Version": "51",
                                 "Device-Id": device_id,
                                 "Device-Details": device_details,
                                 "region": "IN",
                                 "accept-language": "en",
                                 "x-chrome-version": "132.0.6834.163",
                                 "Build-Number": "51",
                                 "isReviewerOn": "0",
                                 "is-apk": "0",
                             }
                            response = s.get(f"{apiurl}/v2/courses?tabCategoryId=1", headers=headers)  # Corrected indentation here
                            if response.status_code == 200:
                                courses = response.json()["data"]["courses"]
                                s.session_data = {"token": token, "device_id": device_id, "device_details": device_details, "courses": {course["id"]: course["name"] for course in courses}}
                                await fetch_batches(app, message, org_name)
                            
                            else:
                                await message.reply("Failed to verify OTP. Please try again.")
                        else:
                            await message.reply("NO BATCH FOUND OR ENTERED OTP IS NOT CORRECT .")
                    else:
                        email = str(uuid.uuid4()).replace('-', '') + "@gmail.com"
                        abcdefg_payload = {
                            "contact": {
                                "email": email,
                                "countryExt": "91",
                                "mobile": mobile
                            },
                            "fingerprintId": device_id,
                            "name": "name",
                            "orgId": org_id,
                            "orgName": org_name,
                            "otp": otp,
                            "sessionId": session_id,
                            "type": 1,
                            "viaEmail": 0,
                            "viaSms": 1
                        }
    
                        abcdefg_response = s.post("https://api.classplusapp.com/v2/users/register", json=abcdefg_payload, headers=headers)
                        
                        

                        if abcdefg_response.status_code == 200:
                            abcdefg_data = abcdefg_response.json()
                            token = abcdefg_data['data']['token']
                            s.headers['x-access-token'] = token
                        
                            await message.reply_text(f"<blockquote> Login successful! Your access token for future use:\n\n`{token}` </blockquote>")
                            await app.send_message(PREMIUM_LOGS, f"<blockquote>Login successful! Your access token for future use:\n\n`{token}` </blockquote>")
                            
                            headers = {
                                 'x-access-token': token,
                                 "User-Agent": "Mobile-Android",
                                 "App-Version": "1.4.95.1",
                                 "Api-Version": "51",
                                 "Device-Id": device_id,
                                 "Device-Details": device_details,
                                 "region": "IN",
                                 "accept-language": "en",
                                 "x-chrome-version": "132.0.6834.163",
                                 "Build-Number": "51",
                                 "isReviewerOn": "0",
                                 "is-apk": "0",
                             }
                            response = s.get(f"{apiurl}/v2/courses?tabCategoryId=1", headers=headers)  # Corrected indentation here
                            if response.status_code == 200:
                                courses = response.json()["data"]["courses"]
                                s.session_data = {"token": token, "device_id": device_id, "device_details": device_details, "courses": {course["id"]: course["name"] for course in courses}}
                                await fetch_batches(app, message, org_name)
                            else:
                                await message.reply("NO BATCH FOUND ")
                        else:
                            await message.reply("wrong OTP ")
                else:
                    await message.reply("Failed to generate OTP. Please check your details and try again.")

        except Exception as e:
            await message.reply(f"Error: {str(e)}")

    elif len(user_input) > 20:
        a = f"CLASSPLUS LOGIN SUCCESSFUL FOR\n\n<blockquote>`{user_input}`</blockquote>"
        await app.send_message(PREMIUM_LOGS, a)
        device_id, device_details = generate_device()
        headers = {
            'x-access-token': user_input,
            'user-agent': 'Mobile-Android',
            'app-version': '1.4.95.1',
            'api-version': '51',
            'device-id': device_id,
            'device-details': device_details,
        }
        response = s.get(f"{apiurl}/v2/courses?tabCategoryId=1", headers=headers)
        if response.status_code == 200:
            courses = response.json()["data"]["courses"]
    
            s.session_data = {
                "token": user_input,
                "device_id": device_id,
                "device_details": device_details,
                "courses": {course["id"]: course["name"] for course in courses}
            }

            org_name = None

            for course in courses:
                shareable_link = course["shareableLink"]
    
                if "courses.store" in shareable_link:
  
                    new_data = shareable_link.split('.')[0].split('//')[-1]
                    org_response = s.get(f"https://api.classplusapp.com/v2/orgs/{new_data}", headers=headers)
        
                    if org_response.status_code == 200:
                        org_data = org_response.json().get("data", {})
                        org_id = org_data.get("orgId")
                        org_name = org_data.get("orgName")
                else:
                    org_name = shareable_link.split('//')[1].split('.')[1]

                print(f"Org Name: {org_name}")

            await fetch_batches(app, message, org_name)
        else:
            await message.reply("Invalid token. Please try again.")
    else:
        await message.reply("Invalid input. Please send details in the correct format.")



async def fetch_batches(app, message, org_name):
    session_data = s.session_data
    
    if "courses" in session_data:
        courses = session_data["courses"]
        
        
      
        text = "📚 <b>Available Batches</b>\n\n"
        course_list = []
        for idx, (course_id, course_name) in enumerate(courses.items(), start=1):
            text += f"{idx}. <code>{course_name}</code>\n"
            course_list.append((idx, course_id, course_name))
        
        await app.send_message(PREMIUM_LOGS, text)
        selected_index = await app.ask(
            message.chat.id, 
            f"{text}\n"
            "Send the index number of the batch to download.", 
            timeout=180
        )
        
        if selected_index.text.isdigit():
            selected_idx = int(selected_index.text.strip())
            
            if 1 <= selected_idx <= len(course_list):
                selected_course_id = course_list[selected_idx - 1][1]
                selected_course_name = course_list[selected_idx - 1][2]
                
                await app.send_message(
                    message.chat.id,
                    "🔄 <b>Processing Course</b>\n"
                    f"└─ Current: <code>{selected_course_name}</code>"
                )
                await extract_batch(app, message, org_name, selected_course_id)
            else:
                await app.send_message(
                    message.chat.id,
                    "❌ <b>Invalid Input!</b>\n\n"
                    "Please send a valid index number from the list."
                )
        else:
            await app.send_message(
                message.chat.id,
                "❌ <b>Invalid Input!</b>\n\n"
                "Please send a valid index number."
            )
              
    else:
        await app.send_message(
            message.chat.id,
            "❌ <b>No Batches Found</b>\n\n"
            "Please check your credentials and try again."
        )


async def extract_batch(app, message, org_name, batch_id):
    session_data = s.session_data
    
    if "token" in session_data:
        batch_name = session_data["courses"][batch_id]
        headers = {
            'x-access-token': session_data["token"],
            'user-agent': 'Mobile-Android',
            'app-version': '1.4.95.1',
            'api-version': '51',
            'device-id': session_data.get("device_id", uuid.uuid4().hex[:16]),
            'device-details': session_data.get("device_details", "Samsung_Galaxy S21_SDK-31"),
        }

        # Shared counters for accurate content stats
        counts = {"videos": 0, "encn_videos": 0, "pdfs": 0, "others": 0}

        # Shared session + concurrency limiter for all API calls
        sem = asyncio.Semaphore(5)  # max 5 parallel requests to avoid rate-limiting

        async def _api_get(session, url, retries=3):
            """GET with retry + backoff. Returns parsed JSON or None."""
            for attempt in range(retries):
                try:
                    async with sem:
                        async with session.get(url, headers=headers) as resp:
                            if resp.status == 200:
                                return await resp.json()
                            print(f"[Retry {attempt+1}/{retries}] Status {resp.status} for {url}")
                except Exception as e:
                    print(f"[Retry {attempt+1}/{retries}] Error: {e}")
                await asyncio.sleep(1.5 * (attempt + 1))
            return None

        async def process_course_contents(course_id, session, folder_id=0, folder_path=""):
            """Fetch and process course content recursively."""
            result = []
            api_url = f'{apiurl}/v2/course/content/get?courseId={course_id}&folderId={folder_id}'

            data = await _api_get(session, api_url)
            if not data:
                print(f"⚠️ Skipping folder {folder_id} – API returned no data")
                return result

            course_data = data.get("data", {}).get("courseContent", [])

            tasks = []
            for item in course_data:
                content_type = str(item.get('contentType', ''))
                sub_id = item.get('id')
                sub_name = item.get('name', 'Unknown')

                if content_type == "2":  # Video
                    content_url = item.get("url", "")
                    if not content_url:
                        continue

                    # For ALL videos, use contentHashId-based extraction
                    content_hash_id = item.get("contentHashId")
                    if content_hash_id:
                        encoded_hash = urllib.parse.quote(content_hash_id, safe='')
                        dummy_url = f"https://example.com/stream.m3u8?contentHashId={encoded_hash}&param_name=contentId"
                        content_url = encrypt_url(dummy_url)

                    full_name = f"{folder_path}{sub_name}: {content_url}\n"
                    result.append(full_name)
                    counts["videos"] += 1
                    if "rickcoder007://" in content_url:
                        counts["encn_videos"] += 1

                elif content_type == "3":  # PDF / Image (unchanged)
                    content_url = item.get("url", "")
                    if not content_url:
                        continue

                    full_name = f"{folder_path}{sub_name}: {content_url}\n"
                    result.append(full_name)
                    lower_url = content_url.lower()
                    if any(lower_url.endswith(ext) for ext in (".png", ".jpg", ".jpeg", ".gif", ".webp")):
                        counts["others"] += 1
                    else:
                        counts["pdfs"] += 1
                elif content_type == "1":  # Folder
                    new_folder_path = f"{folder_path}({sub_name}) "
                    tasks.append(process_course_contents(course_id, session, sub_id, new_folder_path))

            # Process sub-folders; catch individual failures instead of losing everything
            if tasks:
                sub_contents = await asyncio.gather(*tasks, return_exceptions=True)
                for sub_content in sub_contents:
                    if isinstance(sub_content, Exception):
                        print(f"⚠️ Sub-folder error (skipped): {sub_content}")
                        continue
                    result.extend(sub_content)

            return result

        async def fetch_live_videos(course_id, session):
            """Fetch live videos from the API."""
            outputs = []
            try:
                url = f"{apiurl}/v2/course/live/list/videos?type=2&entityId={course_id}&limit=9999&offset=0"
                data = await _api_get(session, url)
                if data and "data" in data and "list" in data["data"]:
                    for video in data["data"]["list"]:
                        name = video.get("name", "Unknown Video")
                        video_url = video.get("url", "")
                        if not video_url:
                            continue
                        # Use contentHashId-based extraction for live videos too
                        content_hash_id = video.get("contentHashId")
                        if content_hash_id:
                            encoded_hash = urllib.parse.quote(content_hash_id, safe='')
                            dummy_url = f"https://example.com/stream.m3u8?contentHashId={encoded_hash}&param_name=contentId"
                            video_url = encrypt_url(dummy_url)
                        outputs.append(f"{name}: {video_url}\n")
                        counts["videos"] += 1
                        if "rickcoder007://" in video_url:
                            counts["encn_videos"] += 1
            except Exception as e:
                print(f"Error fetching live videos: {e}")

            return outputs

        async def write_to_file(extracted_data):
            """Write data to a text file asynchronously."""
            invalid_chars = '\t:/+#|@*.'
            clean_name = ''.join(char for char in batch_name if char not in invalid_chars)
            clean_name = clean_name.replace('_', ' ')
            file_path = f"{clean_name}.txt"
            
            with open(file_path, "w", encoding='utf-8') as file:
                file.write(''.join(extracted_data))  
            return file_path

        async with aiohttp.ClientSession() as http_session:
            extracted_data, live_videos = await asyncio.gather(
                process_course_contents(batch_id, http_session),
                fetch_live_videos(batch_id, http_session)
            )

        extracted_data.extend(live_videos)
        file_path = await write_to_file(extracted_data)

        # Accurate counts from actual content types
        video_count = counts["videos"]
        encn_count = counts["encn_videos"]
        normal_count = video_count - encn_count
        pdf_count = counts["pdfs"]
        total_links = len(extracted_data)
        other_count = counts["others"] + (total_links - video_count - pdf_count - counts["others"])
        
        user_id = message.from_user.id
        user = await app.get_users(user_id)
        user_name = user.first_name
        if user.last_name:
            user_name += f" {user.last_name}"
        mention = f'<a href="tg://user?id={user_id}">{user_name}</a>'

        caption = (
            f"🎓 <b>COURSE EXTRACTED</b> 🎓\n\n"
            f"📱 <b>APP:</b> {org_name}\n"
            f"📚 <b>BATCH:</b> {batch_name}\n"
            f"📅 <b>DATE:</b> {time_new} IST\n\n"
            f"📊 <b>CONTENT STATS</b>\n"
            f"├─ 📁 Total Links: {total_links}\n"
            f"├─ 🎬 Total Videos: {video_count}\n"
            f"│  ├─ ▶️ Normal Videos: {normal_count}\n"
            f"│  └─ 🔒 Encn Videos: {encn_count}\n"
            f"├─ 📄 PDFs: {pdf_count}\n"
            f"└─ 📦 Others: {other_count}\n\n"
            f"<blockquote><b>👑 EXTRACTED BY:</b> {mention}</blockquote>\n\n"
        )

        await app.send_document(message.chat.id, file_path, caption=caption, thumb=thumb)
        await app.send_document(PREMIUM_LOGS, file_path, caption=caption, thumb=thumb)

        os.remove(file_path)
            
