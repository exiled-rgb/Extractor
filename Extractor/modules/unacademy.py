import re
import json
import asyncio
import os
import html
from datetime import datetime, timedelta
from bs4 import BeautifulSoup
import httpx
from pyrogram import Client
from pyrogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton
from config import BOT_USERNAME, WITHOUT_LOGS

# HTTP Client with retry logic
class HTTPClient:
    def __init__(self):
        self._client = None
    
    async def get_client(self):
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=30.0,
                limits=httpx.Limits(
                    max_keepalive_connections=10,
                    max_connections=20
                ),
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
                }
            )
        return self._client
    
    async def close(self):
        if self._client:
            await self._client.aclose()
            self._client = None
    
    async def get_with_retry(self, url: str, retries: int = 3):
        client = await self.get_client()
        last_error = None
        
        for attempt in range(retries):
            try:
                response = await client.get(url)
                response.raise_for_status()
                return response
            except Exception as e:
                last_error = e
                if attempt < retries - 1:
                    await asyncio.sleep(2 ** attempt)  # Exponential backoff
        
        raise last_error

http_client = HTTPClient()

def generate_api_link(batch_url: str):
    """Extract batch ID from Unacademy URL and generate API link"""
    patterns = [
        r"https://unacademy\.com/batch/[^/]+/([A-Z0-9]+)",
        r"https://unacademy\.com/course/[^/]+/([A-Z0-9]+)"
    ]
    
    for pattern in patterns:
        match = re.search(pattern, batch_url)
        if match:
            batch_id = match.group(1)
            api_url = f"https://unacademy.com/api/v1/batch/{batch_id}/schedule/?timezone_difference=330&limit=100"
            return api_url, batch_id
    
    return None, None

async def extract_batch_name(batch_url: str, batch_id: str) -> str:
    """Extract batch name from API or webpage"""
    batch_name = "Unknown Batch"
    
    try:
        # Try API first
        response = await http_client.get_with_retry(
            f"https://unacademy.com/api/v1/batch/{batch_id}"
        )
        data = response.json()
        batch_name = data.get("name", "Unknown Batch").strip()
    except Exception as e:
        try:
            # Fallback to webpage scraping
            response = await http_client.get_with_retry(batch_url)
            soup = BeautifulSoup(response.text, 'html.parser')
            
            title_tag = soup.find('title')
            if title_tag:
                batch_name = title_tag.get_text().strip().split('|')[0].strip()
            else:
                for meta in soup.find_all('meta', attrs={'property': 'og:title'}):
                    batch_name = meta.get('content', 'Unknown Batch').strip()
        except Exception:
            pass
    
    # Sanitize batch name
    batch_name = re.sub(r'[^\w\s\(\)]', '', batch_name).strip() or "Unknown Batch"
    return batch_name

async def extract_subject_slugs(api_url: str, progress_msg: Message, app: Client):
    """Extract subject UIDs via API - fetches all subjects without limit"""
    subjects = []
    seen = set()
    offset = 0
    limit = 1000  # Increased batch size for efficiency
    
    page = 1
    while True:  # No page limit - fetch all
        try:
            url = f"{api_url}&offset={offset}"
            
            # Show progress without max pages
            await progress_msg.edit_text(
                f"⏳ Digging for subjects via API... Page {page} (fetching all)…"
            )
            
            response = await http_client.get_with_retry(url)
            data = response.json()
            results = data.get("results", [])
            
            if not results:
                break
            
            for item in results:
                try:
                    programme = item["properties"]["programme"]
                    name = programme.get("name", "Unknown Subject").strip()
                    uid = programme.get("uid")
                    
                    valid_subjects = {
                        "Biology", "Physics", "Physical Chemistry",
                        "Inorganic Chemistry", "Organic Chemistry", "Botany", "Zoology"
                    }
                    
                    if name not in valid_subjects:
                        name = next((s for s in valid_subjects if name.lower() in s.lower()), name)
                    
                    if uid and (name, uid) not in seen:
                        subjects.append((name, uid))
                        seen.add((name, uid))
                        
                except KeyError:
                    continue
            
            offset += limit
            page += 1
            
            if len(results) < limit:
                break
                
            await asyncio.sleep(0.5)  # Rate limiting
            
        except Exception:
            break
    
    return subjects

async def scrape_batch_uids(batch_url: str, progress_msg: Message, app: Client):
    """Scrape subject UIDs from webpage as fallback"""
    try:
        await progress_msg.edit_text("⏳ Scraping webpage for subjects [██████████]…")
        
        response = await http_client.get_with_retry(batch_url)
        soup = BeautifulSoup(response.text, 'html.parser')
        
        subjects = []
        seen = set()
        
        # Extract from JSON-LD
        for script in soup.find_all('script', type='application/ld+json'):
            try:
                data = json.loads(script.string)
                if isinstance(data, list):
                    for item in data:
                        if 'url' in item and 'name' in item:
                            match = re.search(r'/collection/([A-Z0-9]+)', item['url'])
                            if match:
                                uid = match.group(1)
                                name = item['name'].strip()
                                
                                if uid and (name, uid) not in seen:
                                    subjects.append((name, uid))
                                    seen.add((name, uid))
                elif 'url' in data and 'name' in data:
                    match = re.search(r'/collection/([A-Z0-9]+)', data['url'])
                    if match:
                        uid = match.group(1)
                        name = data['name'].strip()
                        
                        if uid and (name, uid) not in seen:
                            subjects.append((name, uid))
                            seen.add((name, uid))
            except Exception:
                continue
        
        # Extract from links
        for link in soup.find_all('a', href=True):
            href = link.get('href')
            match = re.search(r'/collection/([A-Z0-9]+)', href)
            if match:
                uid = match.group(1)
                name = link.get_text().strip() or "Unknown Subject"
                
                if uid and (name, uid) not in seen:
                    subjects.append((name, uid))
                    seen.add((name, uid))
        
        return subjects
        
    except Exception:
        return []

def parse_lecture_date(created_at: str) -> datetime:
    """Parse lecture date with proper timezone handling"""
    try:
        # Parse UTC time
        utc_time = datetime.fromisoformat(created_at.replace("Z", ""))
        
        # Convert to IST (UTC + 5:30)
        ist_time = utc_time + timedelta(hours=5, minutes=30)
        
        return ist_time
    except Exception:
        return None

async def fetch_lectures(codes: list, date_filter: bool, start_date, end_date, progress_msg: Message, app: Client):
    """Fetch lectures for given UIDs with optional date filtering - fetches all lectures without limit"""
    all_lectures = []
    total_videos = 0
    total_pdfs = 0
    filtered_count = 0
    
    for i, code in enumerate(codes):
        try:
            # Fetch all lectures with pagination
            offset = 0
            limit = 1000  # Increased batch size
            
            while True:
                url = f"https://unacademy.com/api/v3/collection/{code}/items?limit={limit}&offset={offset}"
            
                await progress_msg.edit_text(
                    f"⏳ Fetching lectures... Collection {i + 1}/{len(codes)} (offset: {offset})…"
                )
                
                response = await http_client.get_with_retry(url)
                data = response.json()
                results = data.get("results") or []
                
                if not results:
                    break  # No more results for this collection
                
                for item in results:
                    try:
                        value = item.get("value") or {}
                        title = (value.get("title") or "No Title").strip()
                        live_class = value.get("live_class") or {}
                        author = live_class.get("author") or {}
                        teacher = f"{author.get('first_name','')} {author.get('last_name','')}".strip() or "Unknown"
                        created_at = live_class.get("created_at") or ""
                        
                        lecture_date = parse_lecture_date(created_at)
                        date_str = lecture_date.strftime("%Y-%m-%d") if lecture_date else "Unknown"
                        
                        include = True
                        if date_filter and lecture_date:
                            if start_date and lecture_date.date() < start_date.date():
                                include = False
                                filtered_count += 1
                            if end_date and lecture_date.date() > end_date.date():
                                include = False
                                filtered_count += 1
                        
                        if not include:
                            continue
                        
                        video_url = live_class.get("video_url") or ""
                        downloadable_link = "Unavailable"
                        
                        if "uid=" in video_url:
                            try:
                                uid = video_url.split("uid=")[1].split("&")[0]
                                downloadable_link = f"https://uamedia.uacdn.net/lesson-raw/{uid}/output.webm"
                                total_videos += 1
                            except:
                                pass
                        
                        slides_pdf = live_class.get("slides_pdf") or {}
                        pdf_link = slides_pdf.get("with_annotation") or "Unavailable"
                        
                        if downloadable_link != "Unavailable":
                            clean_line = f"{title} »» #{teacher} »» {date_str} : {downloadable_link}"
                            all_lectures.append(clean_line)
                        
                        if pdf_link != "Unavailable":
                            clean_line = f"{title} : {pdf_link}"
                            all_lectures.append(clean_line)
                            total_pdfs += 1
                            
                    except Exception:
                        continue
                
                # Move to next batch
                offset += limit
                
                # If we got fewer results than limit, we've reached the end
                if len(results) < limit:
                    break
                    
                await asyncio.sleep(0.3)  # Rate limiting between batches
        
        except Exception:
            continue
    
    return all_lectures, total_videos, total_pdfs, filtered_count

def sanitize_filename(filename: str) -> str:
    """Sanitize filename to prevent path traversal and invalid characters"""
    filename = re.sub(r'[<>:"/\\|?*]', '_', filename)
    filename = re.sub(r'\.\.', '_', filename)
    filename = filename.strip('. ')
    
    if not filename.lower().endswith('.txt'):
        filename += '.txt'
    
    if not filename or filename == '.txt':
        filename = f"file_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
    
    if len(filename) > 255:
        name, ext = os.path.splitext(filename)
        filename = name[:251] + ext
    
    return filename

async def generate_txt_file(batch_name: str, lectures: list, output_dir: str = "downloads") -> str:
    """Generate text file with lectures and bot username footer"""
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)
    
    filename = sanitize_filename(f"{batch_name}.txt")
    filepath = os.path.join(output_dir, filename)
    
    with open(filepath, "w", encoding="utf-8") as f:
        for lecture in lectures:
            f.write(lecture + "\n")
        
        # Add footer with bot username
        f.write(f"\n\nExtracted by {BOT_USERNAME}\n")
    
    return filepath

# User state management
user_states = {}

async def unacademy_handler(app: Client, message: Message):
    """Main entry point for Unacademy extraction"""
    user_id = message.from_user.id
    
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📚 Extract UIDs", callback_data="una_extract_uids"),
            InlineKeyboardButton("📥 Grab Lectures", callback_data="una_grab_lectures")
        ],
        [InlineKeyboardButton("🔙 Back to Menu", callback_data="home_")]
    ])
    
    await message.reply_text(
        "🌟 **Welcome to Unacademy Extractor!** 🚀\n\n"
        "Ready to extract lectures? Pick an option below! 😎",
        reply_markup=keyboard
    )

async def handle_extract_uids(app: Client, callback_query):
    """Handle Extract UIDs button"""
    user_id = callback_query.from_user.id
    user_states[user_id] = {"state": "awaiting_batch_url", "messages": []}
    
    await callback_query.message.edit_text(
        "📚 **Extract UIDs** 🌟\n\n"
        "Drop your batch URL to extract subject UIDs! 🚀\n\n"
        "Example: `https://unacademy.com/batch/pgims-rohtak-crash-course/0KFLQAGZ`",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🛑 Cancel", callback_data="una_cancel")]
        ])
    )

async def handle_grab_lectures(app: Client, callback_query):
    """Handle Grab Lectures button"""
    user_id = callback_query.from_user.id
    user_states[user_id] = {"state": "awaiting_uids", "messages": []}
    
    await callback_query.message.edit_text(
        "📥 **Grab Lectures** 🌟\n\n"
        "Drop UIDs (comma-separated if multiple):\n"
        "`HTX44GDF,HKTPG5WY`",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🛑 Cancel", callback_data="una_cancel")]
        ])
    )

async def handle_batch_url_message(app: Client, message: Message):
    """Handle batch URL input"""
    user_id = message.from_user.id
    
    if user_id not in user_states or user_states[user_id].get("state") != "awaiting_batch_url":
        return
    
    batch_url = message.text.strip()
    
    if not re.match(r'^https://unacademy\.com/(batch|course)/[^/]+/[A-Z0-9]+$', batch_url):
        await message.reply_text(
            "❌ Invalid URL format! Send a valid Unacademy batch or course URL, e.g.,\n"
            "`https://unacademy.com/batch/pgims-rohtak-crash-course/0KFLQAGZ`",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🛑 Cancel", callback_data="una_cancel")]
            ])
        )
        return
    
    progress_msg = await message.reply_text("⏳ Processing batch URL…")
    
    # Track messages for later deletion
    if user_id not in user_states:
        user_states[user_id] = {"messages": []}
    user_states[user_id]["messages"].append(message.id)
    user_states[user_id]["messages"].append(progress_msg.id)
    
    api_url, batch_id = generate_api_link(batch_url)
    if not api_url:
        await progress_msg.edit_text(
            "⚠️ Couldn't extract batch ID! Check the URL and try again! 📚",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 Back to Menu", callback_data="home_")]
            ])
        )
        user_states.pop(user_id, None)
        return
    
    batch_name = await extract_batch_name(batch_url, batch_id)
    
    subjects = await extract_subject_slugs(api_url, progress_msg, app)
    
    if not subjects:
        await progress_msg.edit_text("⚠️ API returned no subjects, trying webpage scraping…")
        subjects = await scrape_batch_uids(batch_url, progress_msg, app)
    
    if not subjects:
        await progress_msg.edit_text(
            "⚠️ No subjects found in this batch! Verify the URL or try another! 📚",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 Back to Menu", callback_data="home_")]
            ])
        )
        user_states.pop(user_id, None)
        return
    
    # Store data for later use
    user_states[user_id].update({
        "state": "uids_extracted",
        "batch_name": batch_name,
        "subjects": subjects,
        "codes": [uid for _, uid in subjects]
    })
    
    uid_list = [uid for _, uid in subjects]
    subject_lines = [f"• {html.escape(name)}: `{uid}`" for name, uid in subjects]
    response = [
        f"🔍 Batch: {html.escape(batch_name)} Offered by Unacademy 🌟",
        "Subject UIDs:",
    ] + subject_lines + [
        f"\n📋 Copyable UIDs: `{','.join(uid_list)}`"
    ]
    
    await progress_msg.edit_text(
        "\n".join(response),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔙 Back to Menu", callback_data="home_")]
        ])
    )
    
    success_msg = await message.reply_text(
        "✅ UIDs extracted successfully! Use the Grab Lectures option to download lectures.",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("📥 Grab Lectures", callback_data="una_grab_lectures")],
            [InlineKeyboardButton("🔙 Back to Menu", callback_data="home_")]
        ])
    )
    user_states[user_id]["messages"].append(success_msg.id)

async def handle_uids_message(app: Client, message: Message):
    """Handle UIDs input"""
    user_id = message.from_user.id
    
    if user_id not in user_states or user_states[user_id].get("state") != "awaiting_uids":
        return
    
    user_input = message.text.strip()
    codes = [code.strip() for code in user_input.split(",") if code.strip()]
    
    if not codes:
        await message.reply_text(
            "❌ No valid UIDs provided! Send UIDs, comma-separated if multiple.\n"
            "`HTX44GDF,HKTPG5WY`",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🛑 Cancel", callback_data="una_cancel")]
            ])
        )
        return
    
    user_states[user_id]["codes"] = codes
    user_states[user_id]["state"] = "awaiting_dates"
    
    # Track messages
    user_states[user_id]["messages"].append(message.id)
    
    date_msg = await message.reply_text(
        "📅 **Pick a Date Range** 🌟\n\n"
        "Send date range:\n"
        "`DD-MM-YYYY to DD-MM-YYYY`\n"
        "Example: `25-07-2025 to 30-07-2025`\n"
        "Or `all` for all lectures",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🛑 Cancel", callback_data="una_cancel")]
        ])
    )
    user_states[user_id]["messages"].append(date_msg.id)

async def handle_date_range_message(app: Client, message: Message):
    """Handle date range input and fetch lectures"""
    user_id = message.from_user.id
    
    if user_id not in user_states or user_states[user_id].get("state") != "awaiting_dates":
        return
    
    user_input = message.text.strip().lower()
    codes = user_states[user_id].get("codes", [])
    batch_name = user_states[user_id].get("batch_name", "Unacademy_Lectures")
    
    if not codes:
        await message.reply_text(
            "⚠️ Error: No collection codes found! Start over!",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 Back to Menu", callback_data="home_")]
            ])
        )
        user_states.pop(user_id, None)
        return
    
    start_date = None
    end_date = None
    date_filter = False
    
    if user_input != "all":
        try:
            parts = user_input.split(" to ")
            if len(parts) != 2:
                raise ValueError("Invalid format")
            
            start_str, end_str = parts
            start_date = datetime.strptime(start_str, "%d-%m-%Y")
            end_date = datetime.strptime(end_str, "%d-%m-%Y")
            date_filter = True
            
            if start_date > end_date:
                await message.reply_text(
                    "❌ Start date can't be after end date! Try again! 📅",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("🛑 Cancel", callback_data="una_cancel")]
                    ])
                )
                return
        except Exception:
            await message.reply_text(
                "❌ Invalid date format! Use:\n"
                "`DD-MM-YYYY to DD-MM-YYYY`\n"
                "Example: `25-07-2025 to 30-07-2025`\n"
                "Or send `all`",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🛑 Cancel", callback_data="una_cancel")]
                ])
            )
            return
    
    progress_text = f"⏳ Fetching {len(codes)} collections"
    if date_filter:
        start_str = start_date.strftime("%d-%m-%Y") if start_date else "Beginning"
        end_str = end_date.strftime("%d-%m-%Y") if end_date else "Today"
        progress_text += f" ({start_str} to {end_str})"
    
    progress_msg = await message.reply_text(progress_text + "…")
    
    # Track messages
    user_states[user_id]["messages"].append(message.id)
    user_states[user_id]["messages"].append(progress_msg.id)
    
    lectures, total_videos, total_pdfs, filtered_count = await fetch_lectures(
        codes, date_filter, start_date, end_date, progress_msg, app
    )
    
    if not lectures:
        await progress_msg.edit_text(
            "⚠️ No valid lectures found! Try different UIDs or date range! 📥",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 Back to Menu", callback_data="home_")]
            ])
        )
        user_states.pop(user_id, None)
        return
    
    # Generate file
    filepath = await generate_txt_file(batch_name, lectures)
    
    caption_lines = [
        f"📚 **Batch Name**: {html.escape(batch_name)} 📖",
        f"🔗 **Total Links**: {len(lectures)} 🔗",
        f"🎬 **Videos**: {total_videos} 📹",
        f"📄 **PDFs**: {total_pdfs} 📄"
    ]
    
    if date_filter:
        start_str = start_date.strftime("%d-%m-%Y") if start_date else "Beginning"
        end_str = end_date.strftime("%d-%m-%Y") if end_date else "Today"
        caption_lines.append(f"📆 **Date Range**: {start_str} to {end_str} 📅")
        caption_lines.append(f"🗑️ **Filtered Out**: {filtered_count} 🗑️")
    
    caption_lines.append(f"\nGenerated at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} IST")
    
    await progress_msg.edit_text("📤 Uploading file…")
    
    try:
        # Send to user
        await app.send_document(
            chat_id=message.chat.id,
            document=filepath,
            caption="\n".join(caption_lines),
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 Back to Menu", callback_data="home_")]
            ])
        )
        
        # Send to logs channel
        try:
            await app.send_document(
                chat_id=WITHOUT_LOGS,
                document=filepath,
                caption="\n".join(caption_lines)
            )
        except Exception as e:
            print(f"Failed to send to logs channel: {e}")
        
        # Delete all previous messages
        messages_to_delete = user_states[user_id].get("messages", [])
        for msg_id in messages_to_delete:
            try:
                await app.delete_messages(chat_id=message.chat.id, message_ids=msg_id)
            except Exception as e:
                print(f"Failed to delete message {msg_id}: {e}")
        
        # Delete progress message
        try:
            await progress_msg.delete()
        except Exception as e:
            print(f"Failed to delete progress message: {e}")
        
        # Clean up file
        if os.path.exists(filepath):
            os.remove(filepath)
        
    except Exception as e:
        await progress_msg.edit_text(
            f"⚠️ Error sending file! Try again or contact admin! 🛠️",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 Back to Menu", callback_data="home_")]
            ])
        )
    
    user_states.pop(user_id, None)

async def handle_cancel(app: Client, callback_query):
    """Handle cancel button"""
    user_id = callback_query.from_user.id
    user_states.pop(user_id, None)
    
    await callback_query.message.delete()
