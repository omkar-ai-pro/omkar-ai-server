import os
import requests
from flask import Flask, request, jsonify
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

KEY = os.environ.get("GEMINI_API_KEY", "")
MODEL = "gemini-3.5-flash-lite"
URL = "https://generativelanguage.googleapis.com/v1beta/models/" + MODEL + ":generateContent"


@app.get("/")
def home():
    return "Omkar AI server chal raha hai"


@app.post("/chat")
def chat():
    body = request.get_json(silent=True)
    if not body:
        return jsonify({"error": "bad request"}), 400
    r = requests.post(URL, headers={"x-goog-api-key": KEY}, json=body, timeout=60)
    return jsonify(r.json()), r.status_code
