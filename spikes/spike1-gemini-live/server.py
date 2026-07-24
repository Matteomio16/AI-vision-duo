import datetime
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from google import genai

ROOT = Path(__file__).parent


def load_env_file():
    env_path = ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                os.environ.setdefault(key.strip(), value.strip())


load_env_file()

app = FastAPI()


@app.post("/api/token")
def create_token():
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise HTTPException(500, "GEMINI_API_KEY not set (env var or .env file next to server.py)")
    client = genai.Client(api_key=api_key, http_options={"api_version": "v1alpha"})
    now = datetime.datetime.now(tz=datetime.timezone.utc)
    token = client.auth_tokens.create(
        config={
            "uses": 1,
            "expire_time": now + datetime.timedelta(minutes=30),
            "new_session_expire_time": now + datetime.timedelta(minutes=5),
            "http_options": {"api_version": "v1alpha"},
        }
    )
    return {"token": token.name}


app.mount("/", StaticFiles(directory=ROOT / "static", html=True), name="static")
