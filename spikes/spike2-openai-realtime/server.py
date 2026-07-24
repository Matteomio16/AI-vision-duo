import os
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).parent
MODEL = "gpt-realtime"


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


@app.post("/api/secret")
def create_secret():
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise HTTPException(500, "OPENAI_API_KEY not set (env var or .env file next to server.py)")
    r = httpx.post(
        "https://api.openai.com/v1/realtime/client_secrets",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "session": {
                "type": "realtime",
                "model": MODEL,
                "audio": {"output": {"voice": "marin"}},
            }
        },
        timeout=20,
    )
    if r.status_code >= 400:
        raise HTTPException(r.status_code, r.text)
    data = r.json()
    return {"secret": data.get("value") or data.get("client_secret", {}).get("value"), "model": MODEL}


app.mount("/", StaticFiles(directory=ROOT / "static", html=True), name="static")
