import re, datetime, pytz, aiofiles, os, json
import httpx
from pyrogram import filters
from pyrogram.types import Message
from Extractor import app
from config import PREMIUM_LOGS
from Extractor.core.utils import forward_to_log

async def sanitize_bname(bname, max_length=50):
    bname = re.sub(r'[\\/:*?"<>|\t\n\r]+', '', bname).strip()
    return bname[:max_length]

async def fetch_post(url, json=None, headers=None):
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            res = await client.post(url, json=json, headers=headers)
            if res.status_code == 200:
                return res.json()
            else:
                print(f"HTTP Error {res.status_code}: {res.text}")
                return None
    except Exception as e:
        print(f"Error in fetch_post: {e}")
        return None

async def fetch_get(url, headers=None):
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            res = await client.get(url, headers=headers)
            if res.status_code == 200:
                return res.json()
            else:
                print(f"HTTP Error {res.status_code}: {res.text}")
                return None
    except Exception as e:
        print(f"Error in fetch_get: {e}")
        return None

async def save_and_send_file(app, m, all_urls, start_time, bname, batch_id):
    bname = await sanitize_bname(bname)
    txt_path = f"{bname}.txt"
    json_path = f"{bname}.json"
    local_time = datetime.datetime.now(pytz.timezone('Asia/Kolkata'))
    minutes, seconds = divmod((datetime.datetime.now() - start_time).total_seconds(), 60)

    all_text = "\n".join(all_urls)
    stats = {
        "video": len(re.findall(r'\.(m3u8|mpd|mp4)', all_text)),
        "pdf": len(re.findall(r'\.pdf', all_text)),
        "doc": len(re.findall(r'\.(doc|docx|ppt|pptx)', all_text)),
        "drm": len(re.findall(r'\.(videoid|mpd|testbook)', all_text))
    }

    caption = (
        f"🎓 COURSE EXTRACTED 🎓\n\n"
        f"📚 BATCH: {bname} (ID: {batch_id})\n"
        f"⏱ TIME: {int(minutes):02d}:{int(seconds):02d}\n"
        f"📅 DATE: {local_time.strftime('%d-%m-%Y %H:%M:%S')} IST\n\n"
        f"📊 STATS\n"
        f"├─ 🎬 Videos: {stats['video']}\n"
        f"├─ 📄 PDFs: {stats['pdf']}\n"
        f"├─ 📑 Docs: {stats['doc']}\n"
        f"└─ 🔐 Protected: {stats['drm']}\n\n"
        f"🚀 By: @{(await app.get_me()).username}\n"
        f"╾─• Golden Eagle •─╼"
    )

    async with aiofiles.open(txt_path, 'w', encoding='utf-8') as f:
        await f.writelines([url + '\n' for url in all_urls])

    with open(json_path, "w", encoding="utf-8") as jf:
        json.dump(all_urls, jf, indent=2, ensure_ascii=False)

    await m.reply_document(txt_path, caption=caption)
    await m.reply_document(json_path, caption=f"📦 JSON for: {bname}")
    await app.send_document(PREMIUM_LOGS, txt_path, caption=caption)
    await app.send_document(PREMIUM_LOGS, json_path, caption=f"📦 JSON for: {bname}")
    os.remove(txt_path)
    os.remove(json_path)

@app.on_message(filters.command(["iq"]))
async def handle_iq_logic(app, m: Message):
    try:
        prompt = await m.reply_text(
            "🔹 STUDY IQ EXTRACTOR 🔹\n\n"
            "Send your Phone Number to get OTP\n"
            "📱 Example: 9876543210"
        )
        input1 = await app.listen(m.chat.id)
        await forward_to_log(input1, "StudyIQ Extractor")
        await input1.delete()
        raw = input1.text.strip()
        
        # Validate phone number format
        if not raw or not raw.isdigit() or len(raw) != 10:
            return await prompt.edit("❌ Please enter a valid 10-digit phone number.")

        print(f"🔐 Attempting to send OTP for phone: {raw}")
        otp_res = await fetch_post("https://www.studyiq.net/api/web/userlogin", json={"mobile": raw})
        if not otp_res:
            print(f"❌ OTP request failed - response was None")
            return await prompt.edit("❌ Failed to connect to Study IQ servers. Please try again later.")
        
        print(f"📱 OTP response received: {otp_res}")
        user_id = otp_res.get('data', {}).get('user_id')
        if not user_id:
            print(f"❌ No user_id in OTP response: {otp_res}")
            return await prompt.edit("❌ Failed to send OTP. Try again.")

        await prompt.edit("📬 OTP sent. Reply with the OTP.")
        otp_input = await app.listen(m.chat.id)
        otp = otp_input.text.strip()
        await otp_input.delete()
        
        # Validate OTP format
        if not otp or not otp.isdigit() or len(otp) < 4:
            return await prompt.edit("❌ Please enter a valid OTP (at least 4 digits).")

        print(f"🔑 Attempting login with user_id: {user_id}, OTP: {otp}")
        login_res = await fetch_post("https://www.studyiq.net/api/web/web_user_login", json={"user_id": user_id, "otp": otp})
        if not login_res:
            print(f"❌ Login request failed - response was None")
            return await prompt.edit("❌ Failed to connect to Study IQ servers during login. Please try again later.")
        
        print(f"🔐 Login response received: {login_res}")
        token = login_res.get('data', {}).get('api_token')
        if not token:
            print(f"❌ No api_token in login response: {login_res}")
            return await prompt.edit("❌ Invalid OTP or login error.")

        await prompt.edit("✅ OTP Login successful.\n🔍 Fetching your courses...")
        headers = {"Authorization": f"Bearer {token}"}
        print(f"📚 Fetching courses with token: {token[:20]}...")
        courses = await fetch_get("https://backend.studyiq.net/app-content-ws/api/v1/getAllPurchasedCourses?source=WEB", headers)
        
        if not courses:
            print(f"❌ Courses fetch failed - response was None")
            return await prompt.edit("❌ Failed to fetch courses. Please try again later.")

        course_list = courses.get("data", [])
        if not course_list:
            return await prompt.edit("❌ No courses found in your account.")

        batch_text, ids = "", []
        for course in course_list:
            cid, name = course.get("courseId"), course.get("courseTitle", "Untitled")
            batch_text += f"{cid} - {name}\n"
            ids.append(str(cid))

        await prompt.edit(f"✅ Login Successful\n\n📚 Batches:\n\n{batch_text}")
        
        if not ids:
            return await prompt.edit("❌ No valid batch IDs found.")
            
        example_text = f"{ids[0]}&{ids[1]}" if len(ids) > 1 else str(ids[0])
        ask = await m.reply_text(f"Send Batch ID to extract (e.g. {example_text})")
        input2 = await app.listen(m.chat.id)
        await prompt.delete(), ask.delete(), input2.delete()
        batch_input = input2.text.strip()
        if not batch_input:
            return await m.reply_text("❌ No batch ID provided.")
        batch_ids = batch_input.split("&")

        processed_batches = 0
        for batch_id in batch_ids:
            batch_id = batch_id.strip()
            if not batch_id:
                continue
            start_time = datetime.datetime.now()
            status = await m.reply_text(f"⏳ Extracting: {batch_id}")
            course = await fetch_get(f"https://backend.studyiq.net/app-content-ws/v1/course/getDetails?courseId={batch_id}", headers)
            
            if not course:
                await status.edit(f"❌ Failed to fetch course details for batch {batch_id}. Skipping...")
                continue
                
            bname = course.get("courseTitle", f"Batch_{batch_id}")
            modules = course.get("data", [])
            all_urls = []

            for mod in modules:
                topic_id = mod.get("contentId")
                topic_name = mod.get("name")
                subdata = await fetch_get(f"https://backend.studyiq.net/app-content-ws/v1/course/getDetails?courseId={batch_id}&parentId={topic_id}", headers)
                
                if not subdata:
                    continue

                for sub in subdata.get("data", []):
                    sub_id, sub_name = sub.get("contentId"), sub.get("name")
                    lessons = await fetch_get(f"https://backend.studyiq.net/app-content-ws/v1/course/getDetails?courseId={batch_id}&parentId={topic_id}/{sub_id}", headers)
                    
                    if not lessons:
                        continue

                    for lesson in lessons.get("data", []):
                        name, url = lesson.get("name", "Untitled"), lesson.get("videoUrl")
                        if url:
                            all_urls.append(f"[{sub_name}] - {name}: {url}")
                        lid = lesson.get("contentId")
                        details = await fetch_get(f"https://backend.studyiq.net/app-content-ws/api/lesson/data?lesson_id={lid}&courseId={batch_id}", headers)
                        
                        if not details:
                            continue

                        for o in details.get("options", []):
                            for f in o.get("urls", []):
                                fname, furl = f.get("name", "Note"), f.get("url")
                                if furl:
                                    all_urls.append(f"[Notes] - {fname}: {furl}")

            await status.delete()
            if all_urls:
                await save_and_send_file(app, m, all_urls, start_time, bname, batch_id)
                processed_batches += 1
            else:
                await m.reply(f"⚠️ No content found in batch {batch_id}.")
        
        if processed_batches == 0:
            await m.reply("❌ No batches were successfully processed. Please check your batch IDs and try again.")
    except Exception as e:
        await m.reply(f"❌ Error:\n{e}")
