import os, time
import requests
from config import GEMINI_MODELS, GEMINI_TIMEOUT

BASE = "https://generativelanguage.googleapis.com/v1beta"

class GeminiError(Exception):
    pass

def generate(system_text, user_text, post=None, sleep=time.sleep):
    """Calls Gemini over REST. The key goes in a header, never in the URL or the logs."""
    post = post or requests.post
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise GeminiError("GEMINI_API_KEY is not set")
    body = {"systemInstruction": {"parts": [{"text": system_text}]},
            "contents": [{"role": "user", "parts": [{"text": user_text}]}],
            "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"}}
    headers = {"x-goog-api-key": key, "Content-Type": "application/json"}
    last = ""
    for model in GEMINI_MODELS:
        url = f"{BASE}/models/{model}:generateContent"
        for attempt in range(3):
            try:
                r = post(url, headers=headers, json=body, timeout=GEMINI_TIMEOUT)
            except requests.RequestException as e:
                last = f"network error ({type(e).__name__})"
                sleep(5 * (attempt + 1))
                continue
            if r.status_code == 200:
                try:
                    parts = r.json()["candidates"][0]["content"]["parts"]
                    return "".join(p.get("text", "") for p in parts)
                except Exception:
                    raise GeminiError(f"Unexpected Gemini reply: {r.text[:200]}")
            if r.status_code == 404:          # this model name is not available: try the next one
                last = f"model {model} not found"
                break
            if r.status_code in (429, 500, 502, 503, 504):
                last = f"HTTP {r.status_code}"
                sleep(15 * (attempt + 1))
                continue
            raise GeminiError(f"HTTP {r.status_code}: {r.text[:200]}")
    raise GeminiError(f"Gemini failed ({last})")

def list_models(get=None):
    get = get or requests.get
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise GeminiError("GEMINI_API_KEY is not set")
    r = get(f"{BASE}/models", headers={"x-goog-api-key": key}, timeout=30)
    if r.status_code != 200:
        raise GeminiError(f"HTTP {r.status_code}: {r.text[:200]}")
    return [m["name"].replace("models/", "") for m in r.json().get("models", [])
            if "generateContent" in m.get("supportedGenerationMethods", [])]
