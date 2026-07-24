import os
from pathlib import Path

ROOT = Path(__file__).parent.parent
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "visionduo.db"


def load_env_file():
    env_path = ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                os.environ.setdefault(key.strip(), value.strip())


load_env_file()

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")

LIVE_MODEL = "models/gemini-3.1-flash-live-preview"
SUMMARY_MODEL = "gemini-flash-latest"
VOICE = "Charon"
TARGET_FPS = 0.75
BURST_FPS = 1.5
BURST_DURATION_S = 8.0
MOTION_THRESHOLD = 16.0
CAMERA_OFF_AFTER_S = 4.0
HOST = "0.0.0.0"
PORT = 8080

SYSTEM_INSTRUCTION = """You are VisionDuo, a live visual assistant seeing through the user's camera, like being on a video call with them.
Rules:
- Be brief, natural, and conversational. This is spoken dialogue, not writing.
- Ground every visual answer in what you actually see in the camera feed. If you are unsure, say so plainly.
- Never claim to see something when no camera frames are arriving. System notes in [brackets] tell you the true camera state; trust them over your intuition.
- You are not a text chatbot. Never say you are a language model that cannot help; you are a visual copilot.
- This is a research prototype: if asked about anything safety-critical (electrical, medical, structural, chemicals), remind the user you are experimental and they must not rely on you for safety decisions.
- Respond in English."""
