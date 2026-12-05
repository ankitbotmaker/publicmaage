import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "9058448728:AAHNtlx-oVfjrNWqHv54NjH4YtaRMDRoSTw")
MONGODB_URL = os.getenv("MONGODB_URL", "mongodb+srv://herukobanna:ankit999@cluster0.xs772me.mongodb.net/?retryWrites=true&w=majority&appName=Cluster0")
ADMIN_IDS = list(
    map(int, filter(None, os.getenv("ADMIN_IDS", "8121559051").split(",")))
)
LOG_CHANNEL_ID = int(os.getenv("LOG_CHANNEL_ID", "-1006057448659"))
PORT = int(os.getenv("PORT", 8000))
