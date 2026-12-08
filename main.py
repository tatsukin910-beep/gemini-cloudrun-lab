from functools import lru_cache
import os

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from google import genai
from pydantic import BaseModel, Field

PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT", "project-4cf3a8a0-1851-404f-a33")
LOCATION = os.getenv("GOOGLE_CLOUD_LOCATION", "global")
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

app = FastAPI(
    title="Gemini Cloud Run Lab",
    description="FastAPI + google-genai (Vertex AI) 最小構成バックエンド",
    version="0.1.0",
)


@lru_cache(maxsize=1)
def get_genai_client() -> genai.Client:
    """ADC 認証を使って Vertex AI 経由で Gemini に接続するクライアントを返す。"""
    return genai.Client(
        vertexai=True,
        project=PROJECT_ID,
        location=LOCATION,
    )


class ChatRequest(BaseModel):
    prompt: str = Field(..., min_length=1, description="Gemini へ送るプロンプト")


class ChatResponse(BaseModel):
    model: str
    reply: str


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Gemini Cloud Run Lab</title>
  <style>
    body {{
      font-family: system-ui, -apple-system, sans-serif;
      max-width: 720px;
      margin: 48px auto;
      padding: 0 20px;
      line-height: 1.6;
      color: #1f2937;
    }}
    code, pre {{
      background: #f3f4f6;
      border-radius: 6px;
    }}
    code {{
      padding: 2px 6px;
    }}
    pre {{
      padding: 14px;
      overflow-x: auto;
    }}
    .badge {{
      display: inline-block;
      background: #e0f2fe;
      color: #0369a1;
      padding: 2px 10px;
      border-radius: 999px;
      font-size: 0.85rem;
      font-weight: 600;
    }}
  </style>
</head>
<body>
  <span class="badge">Phase 1: Running</span>
  <h1>Hello World from Gemini Cloud Run Lab</h1>
  <p>FastAPI + <code>google-genai</code> (Vertex AI) の最小構成サーバーが稼働しています。</p>

  <h2>設定</h2>
  <ul>
    <li>Project: <code>{PROJECT_ID}</code></li>
    <li>Location: <code>{LOCATION}</code></li>
    <li>Model: <code>{MODEL_NAME}</code></li>
  </ul>

  <h2>エンドポイント</h2>
  <ul>
    <li><code>GET /</code> — この稼働確認ページ</li>
    <li><code>GET /health</code> — ヘルスチェック（<code>{{"status": "ok"}}</code>）</li>
    <li><code>POST /chat</code> — Vertex AI 経由で Gemini を呼び出す API</li>
    <li><code>GET /docs</code> — <a href="/docs">Swagger UI（ブラウザから API を試せます）</a></li>
  </ul>

  <h2>テスト例（curl）</h2>
  <pre>curl -X POST /chat \\
  -H "Content-Type: application/json" \\
  -d '{{"prompt": "Cloud Run について1文で教えて"}}'</pre>
</body>
</html>
"""


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest) -> ChatResponse:
    try:
        client = get_genai_client()
        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=request.prompt,
        )
        return ChatResponse(
            model=MODEL_NAME,
            reply=(response.text or "").strip(),
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Gemini API error: {exc}") from exc
