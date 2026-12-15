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
- **GitHub**: https://github.com/tatsukin910-beep/gemini-cloudrun-lab
- **Cloud Run URL**: https://gemini-cloudrun-lab-git-909801399684.asia-northeast2.run.app
- **フロントエンドリポジトリ**: `C:\Users\tatsu\.gemini\antigravity\scratch\tatsuki-nakamura`
- **GitHub**: https://github.com/tatsukin910-beep/tatsuki-nakamura
- **本番公開ページ**: https://tatsuki-nakamura.com/lab/

## 2. Phase 2：バックエンド API 拡張（`gemini-cloudrun-lab`）
- **主な変更ファイル**: `main.py`, `ui.html`
- **CORS 設定（`CORSMiddleware`）**: `https://tatsuki-nakamura.com`, `https://www.tatsuki-nakamura.com`, `localhost` / `127.0.0.1`（3000, 5173, 8080）をデフォルト許可、`ALLOWED_ORIGINS` で上書き可
- **`POST /chat` 拡張**: `system_instruction`（最大 2,000 文字）、`temperature`（0.0〜2.0）、`prompt` 上限 4,000 文字
- **構造化出力 `POST /summarize`**: `response_mime_type="application/json"` + `response_schema=SummaryResult`（`title`, `summary`, `key_points`, `tags`, `sentiment`）
- **CMA 研究専用 `POST /cma-analyze`**: CMA 5層モデル（正本 v2.1.1 表記）と非診断原則（`Experience ≠ Theory`）に基づく構造整理を JSON で返却
  - `L1 孤立・情報遮断` / `L2 依存固定` / `L3 正常化・ガスライティング` / `L4 制度的無応答` / `L5 身体・記憶の断片化［結果層］`
  - `CmaAnalysisResult`: `overview`, `relevant_layers`, `structural_dynamics`, `research_questions`, `non_diagnostic_note`
- **簡易保護**: `max_length` 制限、環境変数 `API_KEY` 設定時は `X-API-Key` ヘッダー検証（`secrets.compare_digest`、不一致時 HTTP 401）
- **単体テスト用 UI**: `GET /ui`（`ui.html`）

## 3. Phase 3：フロントエンド連携・プロキシ保護（`tatsuki-nakamura`）
- **主な変更ファイル**: `src/worker.js`, `src/pages/lab.astro`, `src/components/Header.astro`, `src/pages/index.astro`, `astro.config.mjs`
- **Cloudflare Workers プロキシ（`src/worker.js`）**: `/api/lab/*`（`/health`, `/chat`, `/summarize`, `/cma-analyze` のみ許可）を Cloud Run へ中継し、Workers Secret `LAB_API_KEY` をサーバー側で `X-API-Key` に付与
- **専用実験ページ `/lab/`（`src/pages/lab.astro`）**: `PortalLayout`・白黒反転対応、3タブ構成（`CMA 構造整理` / `対話 (/chat)` / `構造化要約 (/summarize)`）、非診断注記、接続先切替・`/health` チェック付き
- **導線・サイトマップ**: `Header.astro` と `index.astro` に `AI Lab (/lab/)` 追加、`astro.config.mjs` サイトマップ反映

## 4. デプロイ・動作確認状況
- **Cloud Run（`gemini-cloudrun-lab-git`）**: 環境変数 `API_KEY` 設定済み、`main` 最新コミット `8dc909d`（v2.1.1 用語統一）
- **Cloudflare Workers（`tatsuki-nakamura-portal`）**: `LAB_API_KEY` 登録済み、`npm run deploy` 完了（コミット `1cc9587`）
- **実機確認**: `https://tatsuki-nakamura.com/lab/` 上で `/api/lab/health`（200）および `/api/lab/cma-analyze`（200、`gemini-3.8-flash` 応答・表示）確認済み

## 5. 運用・更新コマンド集
- **バックエンド更新**: `cd /d C:\Users\tatsu\.gemini\antigravity\scratch\gemini-cloudrun-lab` → `git add .` → `git commit -m "Update backend"` → `git push`
- **フロントエンド更新・デプロイ**: `cd /d C:\Users\tatsu\.gemini\antigravity\scratch\tatsuki-nakamura` → `npm run deploy`
- **API キー変更**:
  - `gcloud run services update gemini-cloudrun-lab-git --region=asia-northeast2 --update-env-vars=API_KEY=<新しいキー>`
  - `cd /d C:\Users\tatsu\.gemini\antigravity\scratch\tatsuki-nakamura` → `powershell -NoProfile -Command "[Console]::Write('<新しいキー>')" | npx wrangler secret put LAB_API_KEY`
