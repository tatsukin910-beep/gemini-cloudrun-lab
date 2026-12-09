from functools import lru_cache
import os
from pathlib import Path
import secrets
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT", "project-4cf3a8a0-1851-404f-a33")
LOCATION = os.getenv("GOOGLE_CLOUD_LOCATION", "global")
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
API_KEY = os.getenv("API_KEY", "").strip()

DEFAULT_ALLOWED_ORIGINS = [
    "https://tatsuki-nakamura.com",
    "https://www.tatsuki-nakamura.com",
    "http://localhost:3000",
    "http://localhost:5173",
    "http://localhost:8080",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:8080",
]


def _get_allowed_origins() -> list[str]:
    """環境変数 ALLOWED_ORIGINS があればそれを、無ければデフォルト一覧を返す。"""
    raw = os.getenv("ALLOWED_ORIGINS", "").strip()
    if not raw:
        return DEFAULT_ALLOWED_ORIGINS
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


app = FastAPI(
    title="Gemini Cloud Run Lab",
    description="FastAPI + google-genai (Vertex AI) バックエンド",
    version="0.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_get_allowed_origins(),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def verify_api_key(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> None:
    """環境変数 API_KEY が設定されている場合のみ X-API-Key ヘッダーを検証する。"""
    if not API_KEY:
        return
    if not x_api_key or not secrets.compare_digest(x_api_key, API_KEY):
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")


@lru_cache(maxsize=1)
def get_genai_client() -> genai.Client:
    """ADC 認証を使って Vertex AI 経由で Gemini に接続するクライアントを返す。"""
    return genai.Client(
        vertexai=True,
        project=PROJECT_ID,
        location=LOCATION,
    )


def _build_generate_config(
    *,
    system_instruction: str | None = None,
    temperature: float | None = None,
    response_mime_type: str | None = None,
    response_schema: type[BaseModel] | None = None,
) -> types.GenerateContentConfig | None:
    """指定されたパラメータのみを含む GenerateContentConfig を組み立てる。"""
    kwargs: dict[str, object] = {}
    if system_instruction:
        kwargs["system_instruction"] = system_instruction
    if temperature is not None:
        kwargs["temperature"] = temperature
    if response_mime_type:
        kwargs["response_mime_type"] = response_mime_type
    if response_schema is not None:
        kwargs["response_schema"] = response_schema
    return types.GenerateContentConfig(**kwargs) if kwargs else None


class ChatRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=4000, description="Gemini へ送るプロンプト")
    system_instruction: str | None = Field(
        default=None,
        max_length=2000,
        description="モデルの役割や出力形式を指定するシステムプロンプト",
    )
    temperature: float | None = Field(
        default=None,
        ge=0.0,
        le=2.0,
        description="出力のランダム性 (0.0〜2.0)",
    )


class ChatResponse(BaseModel):
    model: str
    reply: str


class SummarizeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=8000, description="要約・構造化したいテキスト")
    language: str = Field(default="ja", max_length=20, description="出力言語（例: ja, en）")
    temperature: float | None = Field(
        default=0.2,
        ge=0.0,
        le=2.0,
        description="出力のランダム性 (0.0〜2.0)",
    )


class SummaryResult(BaseModel):
    title: str = Field(..., description="内容を表す簡潔なタイトル")
    summary: str = Field(..., description="全体の要約（2〜3文）")
    key_points: list[str] = Field(..., description="重要なポイントの箇条書き（3〜5個）")
    tags: list[str] = Field(..., description="関連キーワード・タグ（3〜5個）")
    sentiment: Literal["positive", "neutral", "negative"] = Field(
        ..., description="全体のトーン"
    )


class SummarizeResponse(BaseModel):
    model: str
    result: SummaryResult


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
  <span class="badge">Phase 2: Ready</span>
  <h1>Hello World from Gemini Cloud Run Lab</h1>
  <p>FastAPI + <code>google-genai</code> (Vertex AI) のバックエンドが稼働しています。</p>

  <h2>設定</h2>
  <ul>
    <li>Project: <code>{PROJECT_ID}</code></li>
    <li>Location: <code>{LOCATION}</code></li>
    <li>Model: <code>{MODEL_NAME}</code></li>
    <li>API Key 保護: <code>{"有効" if API_KEY else "無効（API_KEY 未設定）"}</code></li>
  </ul>

  <h2>エンドポイント</h2>
  <ul>
    <li><code>GET /</code> — この稼働確認ページ</li>
    <li><code>GET /ui</code> — <a href="/ui">テスト用フロントエンド UI（/chat・/summarize）</a></li>
    <li><code>GET /health</code> — ヘルスチェック（<code>{{"status": "ok"}}</code>）</li>
    <li><code>POST /chat</code> — テキスト生成（<code>system_instruction</code> / <code>temperature</code> 対応）</li>
    <li><code>POST /summarize</code> — 構造化出力 JSON 応答（タイトル・要約・箇条書き・タグ・トーン）</li>
    <li><code>GET /docs</code> — <a href="/docs">Swagger UI（ブラウザから API を試せます）</a></li>
  </ul>

  <h2>テスト例（curl）</h2>
  <pre>curl -X POST /chat \\
  -H "Content-Type: application/json" \\
  -d '{{"prompt": "Cloud Run について1文で教えて"}}'</pre>
</body>
</html>
"""


@app.get("/ui", response_class=FileResponse)
def ui() -> FileResponse:
    return FileResponse(Path(__file__).with_name("ui.html"), media_type="text/html")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/chat", response_model=ChatResponse, dependencies=[Depends(verify_api_key)])
def chat(request: ChatRequest) -> ChatResponse:
    try:
        client = get_genai_client()
        config = _build_generate_config(
            system_instruction=request.system_instruction,
            temperature=request.temperature,
        )
        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=request.prompt,
            config=config,
        )
        return ChatResponse(
            model=MODEL_NAME,
            reply=(response.text or "").strip(),
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Gemini API error: {exc}") from exc


@app.post("/summarize", response_model=SummarizeResponse, dependencies=[Depends(verify_api_key)])
def summarize(request: SummarizeRequest) -> SummarizeResponse:
    try:
        client = get_genai_client()
        config = _build_generate_config(
            system_instruction=(
                f"与えられたテキストを分析し、指定の JSON スキーマに従って {request.language} で構造化してください。"
            ),
            temperature=request.temperature,
            response_mime_type="application/json",
            response_schema=SummaryResult,
        )
        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=request.text,
            config=config,
        )
        raw_text = (response.text or "").strip()
        if not raw_text:
            raise ValueError("Empty response from Gemini API")
        result = SummaryResult.model_validate_json(raw_text)
        return SummarizeResponse(model=MODEL_NAME, result=result)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Gemini API error: {exc}") from exc
