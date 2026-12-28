import os
from os import getenv



# ------------------------------------------------
API_ID = int(os.environ.get("API_ID", "26713214"))
# ------------------------------------------------
API_HASH = os.environ.get("API_HASH","fc87c0fb26949deb0bc940dd35c1658d")
# ------------------------------------------------
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
# ------------------------------------------------
BOT_USERNAME = os.environ.get("BOT_USERNAME", "@xtarytbot")
BOT_TEXT = "GoJo"
# ------------------------------------------------
OWNER_ID = int(os.environ.get("OWNER_ID", "8101099417"))
# ------------------------------------------------
# //LOG CHANNEL ID 
CHANNEL_ID = int(os.environ.get("CHANNEL_ID", "-1003541673"))

# //FORCE_CHANNEL_ID
CHANNEL_ID2 = int(os.environ.get("CHANNEL_ID2", "-1003541773")) 
# ------------------------------------------------
MONGO_URL = os.environ.get("MONGO_URL", "mongodb+srv://itsgoluAPI:jrMHSipToKUEnmcp@cpprivateapi.ghhp3oz.mongodb.net/?apnpName=CpprivateApi")
DATABASE_URL = MONGO_URL
# -----------------------------------------------
WITHOUT_LOGS = int(os.environ.get("WITHOUT_LOGS", "-1003592866"))
PREMIUM_LOGS = int(os.environ.get("PREMIUM_LOGS", "-1003591866"))
# -----------------------------------------------
join = '<a href="https://t.me/GoJo"> GoJo </a>'
# -----------------------------------------------

# -----------------------------------------------
ADMIN_BOT_USERNAME = "xtarytbot" #without @

THUMB_URL = os.environ.get("THUMB_URL", "https://i.postimg.cc/dQ66Xx2K/IMG-20260814-110013-408.jpg")

# -----------------------------------------------
# AppX Sign-URL API base (deploy "My api" to Vercel and set this)
SIGN_API_BASE = os.environ.get("SIGN_API_BASE", "https://appxsignurl-dusky.vercel.app")
# -----------------------------------------------
