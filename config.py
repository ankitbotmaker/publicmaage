import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
MONGODB_URL = os.getenv("MONGODB_URL", "")
ADMIN_IDS = list(
    map(int, filter(None, os.getenv("ADMIN_IDS", "").split(",")))
)
LOG_CHANNEL_ID = int(os.getenv("LOG_CHANNEL_ID", "0"))
PORT = int(os.getenv("PORT", 8000))
