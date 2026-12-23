import os
import time
import threading
import requests
from flask import Flask, request, jsonify, Response, stream_with_context
from flask_cors import CORS

app = Flask(__name__)
CORS(app)  # baad mein: CORS(app, origins=["https://aapki-site.netlify.app"])
app.config["MAX_CONTENT_LENGTH"] = 12 * 1024 * 1024  # 12MB se bada request nahi

KEY = os.environ.get("GEMINI_API_KEY", "")
BASE = "https://generativelanguage.googleapis.com/v1beta/models/"

# Sirf yahi models allowed hain (koi aur model nahi chalega)
ALLOWED = {"gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash-image"}
DEFAULT = "gemini-3.5-flash-lite"

# Rate limit: ek IP se 1 minute mein kitne message
LIMIT = 20
WINDOW = 60
hits = {}
lock = threading.Lock()


def client_ip():
    fwd = request.headers.get("X-Forwarded-For", request.remote_addr) or "?"
    return fwd.split(",")[0].strip()


def too_many():
    ip = client_ip()
    now = time.time()
    with lock:
        if len(hits) > 5000:
            hits.clear()
        arr = [t for t in hits.get(ip, []) if now - t < WINDOW]
        if len(arr) >= LIMIT:
            hits[ip] = arr
            return True
        arr.append(now)
        hits[ip] = arr
    return False


def limit_reply():
    return jsonify({"error": {"status": "LOCAL_LIMIT", "message": "too many requests"}}), 429


def prepare():
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("contents"), list):
        return None, None
    model = body.get("model")
    if model not in ALLOWED:
        model = DEFAULT
    clean = {k: body[k] for k in ("contents", "systemInstruction", "generationConfig") if k in body}
    return model, clean


@app.get("/")
def home():
    return "Omkar AI server chal raha hai"


@app.post("/chat")
def chat():
    if too_many():
        return limit_reply()
    model, body = prepare()
    if not body:
        return jsonify({"error": {"message": "bad request"}}), 400
    try:
        r = requests.post(BASE + model + ":generateContent",
                          headers={"x-goog-api-key": KEY}, json=body, timeout=90)
    except requests.RequestException:
        return jsonify({"error": {"message": "upstream error"}}), 502
    return Response(r.content, status=r.status_code, mimetype="application/json")


@app.post("/chat-stream")
def chat_stream():
    if too_many():
        return limit_reply()
    model, body = prepare()
    if not body:
        return jsonify({"error": {"message": "bad request"}}), 400
    try:
        r = requests.post(BASE + model + ":streamGenerateContent?alt=sse",
                          headers={"x-goog-api-key": KEY}, json=body, stream=True, timeout=90)
    except requests.RequestException:
        return jsonify({"error": {"message": "upstream error"}}), 502
    if r.status_code != 200:
        return Response(r.content, status=r.status_code, mimetype="application/json")

    def gen():
        try:
            for chunk in r.iter_content(chunk_size=None):
                if chunk:
                    yield chunk
        finally:
            r.close()

    return Response(stream_with_context(gen()), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


IMAGE_MODEL = "gemini-nano-banana-3"


@app.post("/image")
def image():
    if too_many():
        return limit_reply()
    body = request.get_json(silent=True)
    prompt = body.get("prompt") if isinstance(body, dict) else None
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 1000:
        return jsonify({"error": {"message": "bad request"}}), 400
    hd = bool(body.get("hd"))
    basic = {"model": IMAGE_MODEL, "input": [{"type": "text", "text": prompt.strip()}]}

    def call(payload):
        return requests.post("https://generativelanguage.googleapis.com/v1beta/interactions",
                             headers={"x-goog-api-key": KEY, "Content-Type": "application/json",
                                      "Api-Revision": "2026-05-20"},
                             json=payload, timeout=110)

    try:
        if hd:
            # HD mode: search + zyada thinking + 2K size (8K bahut bhaari aur mehnga hota hai)
            adv = dict(basic)
            adv["tools"] = [{"type": "google_search", "search_types": ["web_search", "image_search"]}]
            adv["generation_config"] = {"thinking_level": "high", "image_config": {"image_size": "2K"}}
            adv["response_modalities"] = ["image"]
            r = call(adv)
            if r.status_code == 400:  # agar ye format na chale to simple tareeka
                r = call(basic)
        else:
            r = call(basic)
    except requests.RequestException:
        return jsonify({"error": {"message": "upstream error"}}), 502
    return Response(r.content, status=r.status_code, mimetype="application/json")


# ---------------- VIDEO (Gemini Omni) ----------------
VIDEO_MODEL = "gemini-omni-1.2-flash"
VIDEO_PER_HOUR = 3      # ek insaan ek ghante mein itne video
VIDEO_DAILY_CAP = 20    # poori site par ek din mein itne video (kharcha control)
video_hits = {}
video_day = {"d": None, "n": 0}


def video_blocked():
    now = time.time()
    ip = client_ip()
    with lock:
        day = time.strftime("%Y-%m-%d", time.gmtime(now))
        if video_day["d"] != day:
            video_day["d"], video_day["n"] = day, 0
        if video_day["n"] >= VIDEO_DAILY_CAP:
            return "DAILY_CAP"
        arr = [t for t in video_hits.get(ip, []) if now - t < 3600]
        if len(arr) >= VIDEO_PER_HOUR:
            video_hits[ip] = arr
            return "VIDEO_LIMIT"
        arr.append(now)
        video_hits[ip] = arr
        video_day["n"] += 1
    return None


@app.post("/video")
def video():
    body = request.get_json(silent=True)
    prompt = body.get("prompt") if isinstance(body, dict) else None
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 800:
        return jsonify({"error": {"message": "bad request"}}), 400
    try:
        seconds = int(body.get("seconds", 8))
    except (TypeError, ValueError):
        seconds = 8
    seconds = max(3, min(15, seconds))
    why = video_blocked()
    if why:
        return jsonify({"error": {"status": why, "message": "limit"}}), 429
    basic = {"model": VIDEO_MODEL,
             "input": [{"type": "text", "text": prompt.strip()}],
             "response_format": {"type": "video", "duration": str(seconds) + "s"}}

    def call(payload):
        return requests.post("https://generativelanguage.googleapis.com/v1beta/interactions",
                             headers={"x-goog-api-key": KEY, "Content-Type": "application/json"},
                             json=payload, timeout=220)

    try:
        adv = dict(basic)
        adv["response_modalities"] = ["video"]
        r = call(adv)
        if r.status_code == 400:  # agar ye format na chale to simple tareeka
            r = call(basic)
    except requests.RequestException:
        return jsonify({"error": {"message": "upstream error"}}), 502
    return Response(r.content, status=r.status_code, mimetype="application/json")
