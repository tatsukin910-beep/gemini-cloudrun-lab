# Gemini Cloud Run Lab × tatsuki-nakamura.com 開発まとめ（Phase 2〜3）

作成日: 2026-12-09

## 1. 全体アーキテクチャ

```text
[ブラウザ] https://tatsuki-nakamura.com/lab/
    │  (同一オリジン通信: /api/lab/*)
    ▼
[Cloudflare Workers] tatsuki-nakamura-portal (src/worker.js)
    │  ・Workers Secret (LAB_API_KEY) を X-API-Key ヘッダーに付与
    │  ・API キーをブラウザ側に露出させないプロキシ構成
    ▼
[Cloud Run] gemini-cloudrun-lab-git (asia-northeast2)
    │  ・環境変数 API_KEY による X-API-Key 検証
    │  ・FastAPI + google-genai (Vertex AI / gemini-3.8-flash)
    ▼
[Vertex AI] Gemini 3.8 Flash
```

- **バックエンドリポジトリ**: `C:\Users\tatsu\.gemini\antigravity\scratch\gemini-cloudrun-lab`
  - GitHub: https://github.com/tatsukin910-beep/gemini-cloudrun-lab
  - Cloud Run URL: https://gemini-cloudrun-lab-git-909801399684.asia-northeast2.run.app
- **フロントエンドリポジトリ**: `C:\Users\tatsu\.gemini\antigravity\scratch\tatsuki-nakamura`
  - GitHub: https://github.com/tatsukin910-beep/tatsuki-nakamura
  - 本番公開ページ: https://tatsuki-nakamura.com/lab/

---

## 2. Phase 2：バックエンド API 拡張（`gemini-cloudrun-lab`）

### 主な変更ファイル
- `main.py`
- `ui.html`（単体テスト用 UI）

### 実装した機能
1. **CORS 設定（`CORSMiddleware`）**
   - `https://tatsuki-nakamura.com`、`https://www.tatsuki-nakamura.com`、`localhost` / `127.0.0.1`（ポート `3000`, `5173`, `8080`）をデフォルト許可
   - 環境変数 `ALLOWED_ORIGINS`（カンマ区切り）での上書きに対応
2. **`POST /chat` の拡張**
   - `system_instruction`（最大 2,000 文字）および `temperature`（`0.0`〜`2.0`）に対応
   - `prompt` の文字数上限を 4,000 文字に設定
3. **構造化出力エンドポイント `POST /summarize`**
   - `response_mime_type="application/json"` ＋ `response_schema=SummaryResult` を使用
   - `title` / `summary` / `key_points` / `tags` / `sentiment`（`positive` | `neutral` | `negative`）を JSON で返却
4. **CMA 研究専用エンドポイント `POST /cma-analyze`**
   - 複合的多層的虐待（CMA）5層モデル（正本 v2.1.1 表記）と非診断原則（`Experience ≠ Theory`）に基づく構造整理を JSON で返却
   - 用語表記（v2.1.1 統一済み）：
     - `L1 孤立・情報遮断`
     - `L2 依存固定`
     - `L3 正常化・ガスライティング`
     - `L4 制度的無応答`
     - `L5 身体・記憶の断片化［結果層］`
   - 出力スキーマ（`CmaAnalysisResult`）：`overview`, `relevant_layers`, `structural_dynamics`, `research_questions`, `non_diagnostic_note`
5. **簡易保護**
   - リクエスト各フィールドの `max_length` 制限
   - 環境変数 `API_KEY` 設定時のみ、`POST /chat`・`POST /summarize`・`POST /cma-analyze` で `X-API-Key` ヘッダーを検証（`secrets.compare_digest` 使用、不一致時は HTTP 401）
6. **単体テスト用 UI（`GET /ui`）**
   - `ui.html` を追加し、`GET /ui` からブラウザ上でエンドポイントを確認可能に

---

## 3. Phase 3：フロントエンド連携・プロキシ保護（`tatsuki-nakamura`）

### 主な変更ファイル
- `src/worker.js`
- `src/pages/lab.astro`
- `src/components/Header.astro`
- `src/pages/index.astro`
- `astro.config.mjs`

### 実装した機能
1. **Cloudflare Workers プロキシ（`src/worker.js`）**
   - `/api/lab/*`（`/health`, `/chat`, `/summarize`, `/cma-analyze` のみ許可）を Cloud Run へ中継
   - Workers Secret `LAB_API_KEY` をサーバー側で `X-API-Key` ヘッダーとして付与し、ブラウザへのキー露出を防止
2. **専用実験ページ `/lab/`（`src/pages/lab.astro`）**
   - サイトのデザインシステム（`PortalLayout`・CSS トークン・白黒反転対応）に統合
   - 3 タブ構成：**CMA 構造整理** / **対話 (`/chat`)**（CMA プリセット付き）/ **構造化要約 (`/summarize`)**
   - 非診断・研究支援の境界線注記を明記
   - 接続先切替（公開プロキシ `/api/lab`、Cloud Run 直結、`http://localhost:8080`）および `/health` チェック機能付き
3. **導線・サイトマップ**
   - `Header.astro` のナビゲーションおよび `index.astro` の主要ルート一覧に `AI Lab`（`/lab/`）を追加
   - `astro.config.mjs` のサイトマップ出力に含めるよう調整

---

## 4. デプロイ・動作確認状況

- **Cloud Run（`gemini-cloudrun-lab-git`）**
  - 環境変数 `API_KEY` を設定済み
  - `main` ブランチへプッシュ済み（最新コミット `8dc909d`：v2.1.1 用語統一）
- **Cloudflare Workers（`tatsuki-nakamura-portal`）**
  - Workers Secret `LAB_API_KEY` を登録済み
  - `npm run deploy` にて本番デプロイ済み（GitHub コミット `1cc9587`）
- **実機確認**
  - `https://tatsuki-nakamura.com/lab/` 上で `/api/lab/health`（HTTP 200）および `/api/lab/cma-analyze`（HTTP 200、`gemini-3.8-flash` 応答・画面レンダリング）の正常動作を確認済み

---

## 5. 運用・更新コマンド集（Google Cloud SDK Shell / PowerShell）

### バックエンド（`gemini-cloudrun-lab`）を更新するとき
```bat
cd /d C:\Users\tatsu\.gemini\antigravity\scratch\gemini-cloudrun-lab
git add .
git commit -m "Update backend"
git push
```

### フロントエンド（`tatsuki-nakamura`）を更新・デプロイするとき
```bat
cd /d C:\Users\tatsu\.gemini\antigravity\scratch\tatsuki-nakamura
npm run deploy
```

### API キーを変更するとき（Cloud Run と Workers の両方に同じ値を設定）
```bat
gcloud run services update gemini-cloudrun-lab-git --region=asia-northeast2 --update-env-vars=API_KEY=<新しいキー>
cd /d C:\Users\tatsu\.gemini\antigravity\scratch\tatsuki-nakamura
powershell -NoProfile -Command "[Console]::Write('<新しいキー>')" | npx wrangler secret put LAB_API_KEY
```
