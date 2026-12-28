import asyncio
import importlib
import signal
import os
import threading

from flask import Flask
from pyrogram import idle
from Extractor.modules import ALL_MODULES

# Render ke liye HTTP server
app = Flask(__name__)

@app.route("/")
def home():
    return "Bot is running!", 200

def run_web():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

# Start web server
threading.Thread(target=run_web, daemon=True).start()

loop = asyncio.get_event_loop()

async def sumit_boot():
    for all_module in ALL_MODULES:
        importlib.import_module("Extractor.modules." + all_module)

    print("» ʙᴏᴛ ᴅᴇᴘʟᴏʏ sᴜᴄᴄᴇssғᴜʟʟʏ ✨ 🎉")

    await idle()

    print("» ɢᴏᴏᴅ ʙʏᴇ ! sᴛᴏᴘᴘɪɴɢ ʙᴏᴛ.")


if __name__ == "__main__":
    try:
        loop.run_until_complete(sumit_boot())
    except KeyboardInterrupt:
        print("Interrupted by user.")
    finally:
        pending = asyncio.all_tasks(loop)

        for task in pending:
            task.cancel()

        loop.run_until_complete(
            asyncio.gather(*pending, return_exceptions=True)
        )

        loop.close()
        print("Loop closed.")
