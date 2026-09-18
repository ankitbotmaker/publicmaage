import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "8740099629:AAFavcSlf8laaerH0dwjxKDemX5kTIFX6rQ")
MONGODB_URL = os.getenv("MONGODB_URL", "mongodb+srv://herukobanna:ankit999@cluster0.xs772me.mongodb.net/?retryWrites=true&w=majority&appName=Cluster0")
ADMIN_IDS = list(
    map(int, filter(None, os.getenv("ADMIN_IDS", "8121559051").split(",")))
)
LOG_CHANNEL_ID = int(os.getenv("LOG_CHANNEL_ID", "-1003871271302"))
PORT = int(os.getenv("PORT", 8000))

# Pyrogram user session (for pending request approval)
API_ID = int(os.getenv("API_ID", "22746239"))
API_HASH = os.getenv("API_HASH", "a98ec8cfd8572a3a7c936cf828fe6215")
