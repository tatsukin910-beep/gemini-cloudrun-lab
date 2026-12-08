# gemini-cloudrun-lab

Python（FastAPI + `google-genai`）で構築する、Cloud Run × Vertex AI の最小構成学習・開発ベースリポジトリです。
Cloud Run 上ではサービスアカウントの ADC（Application Default Credentials）で Vertex AI に接続するため、API キーをコードに埋め込む必要がありません。

---

## ファイル構成

| ファイル | 役割 |
|---|---|
| `main.py` | FastAPI アプリ本体（`GET /`, `GET /health`, `POST /chat`） |
| `requirements.txt` | 依存パッケージ（`fastapi`, `uvicorn`, `google-genai`） |
| `Dockerfile` | Cloud Run の `$PORT` 環境変数でリッスンする最小コンテナ定義 |
| `README.md` | 構成・ローカル確認・今後の拡張メモ |

---

## エンドポイント

- `GET /`: 稼働確認用の Hello World ページ
- `GET /health`: ヘルスチェック（`{"status": "ok"}`）
- `POST /chat`: Vertex AI 経由で `gemini-3.8-flash` を呼び出す API
- `GET /docs`: FastAPI 自動生成の Swagger UI（ブラウザ上で `/chat` をテスト可能）

### 環境変数（任意）

デフォルト値は `main.py` に設定済みですが、Cloud Run の環境変数で上書きできます。

- `GOOGLE_CLOUD_PROJECT`（デフォルト: `project-4cf3a8a0-1851-404f-a33`）
- `GOOGLE_CLOUD_LOCATION`（デフォルト: `global`）
- `GEMINI_MODEL`（デフォルト: `gemini-3.8-flash`）

---

## ローカル確認手順（Windows / PowerShell）

### 1. 仮想環境の作成と依存インストール

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

> ※ ローカルから Vertex AI を呼ぶ場合は、事前に `gcloud auth application-default login` で ADC を設定しておきます。

### 2. サーバー起動

```powershell
uvicorn main:app --reload --port 8080
```

ブラウザで以下を開いて確認できます：
- Hello World: http://127.0.0.1:8080/
- ヘルスチェック: http://127.0.0.1:8080/health
- Swagger UI: http://127.0.0.1:8080/docs

### 3. `/chat` エンドポイントのテスト

```powershell
$body = @{ prompt = "Cloud Run について1文で教えて" } | ConvertTo-Json
Invoke-RestMethod -Uri "http://127.0.0.1:8080/chat" -Method Post -ContentType "application/json" -Body $body
```

---

## GitHub → Developer Connect → Cloud Run へのデプロイ手順

1. GitHub に新規リポジトリ（例：`gemini-cloudrun-lab`）を作成し、このディレクトリをプッシュする
   - ※ ローカルで `.venv` を作成した場合は、プッシュ前に `.venv/` と `__pycache__/` を `.gitignore` に追加しておくとクリーンです
2. Cloud Run のコンソールで **継続的デプロイ（GitHub / Developer Connect）** からリポジトリを選択
3. ビルドタイプに **Dockerfile** を指定してデプロイ
4. Cloud Run の実行用サービスアカウントに **Vertex AI ユーザー（`roles/aiplatform.user`）** ロールが付与されていることを確認

---

## 今後の拡張メモ

- **Phase 1（現在）**: Hello World + 最小 `/chat` API を GitHub → Developer Connect → Cloud Run へ自動デプロイ
- **Phase 2**: 構造化出力（JSON 応答）、システムプロンプト、CORS 設定を追加して実用 API 化
- **Phase 3**: フロントエンド（実験用 UI や Cloudflare Workers）からこの Cloud Run API を呼び出して連携
