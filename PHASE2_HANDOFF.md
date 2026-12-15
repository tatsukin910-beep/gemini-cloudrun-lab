# gemini-cloudrun-lab Phase 2 引き継ぎメモ（2026-12-09）

新しいチャットでは、このファイル（または下の内容）をそのまま渡して再開してください。

---

## Phase 1 完了状態（現在の環境）
- **ローカルリポジトリ**: `C:\Users\tatsu\.gemini\antigravity\scratch\gemini-cloudrun-lab`（`main` ブランチ）
- **GitHub**: https://github.com/tatsukin910-beep/gemini-cloudrun-lab
- **Cloud Run 本番 URL（`asia-northeast2`）**: https://gemini-cloudrun-lab-git-lb3peiopjq-dt.a.run.app
- **自動デプロイ**: `main` ブランチへの `git push` で Cloud Build 経由の自動更新が稼働中（`roles/aiplatform.user` 権限設定済み）

---

## Phase 2 で実装予定の内容（おすすめ順）
1. **CORS 設定の追加（`fastapi.middleware.cors.CORSMiddleware`）**
   - Phase 3 で `https://tatsuki-nakamura.com` やローカル UI からブラウザ経由で API を呼べるよう `allow_origins` を設定する。
2. **システムプロンプト・パラメータ対応**
   - `ChatRequest` に `system_instruction` や `temperature` を追加、または用途別の専用プロンプトを持たせる。
3. **構造化出力（JSON 応答）エンドポイントの追加**
   - `pydantic` モデルを定義し、`google-genai` の `response_mime_type="application/json"` ＋ `response_schema` で UI 側がそのままパースできる JSON を返す（例：`POST /structured` や `POST /summarize`）。
4. **簡易保護（任意）**
   - 文字数上限（`max_length`）や環境変数ベースの `X-API-Key` チェックを追加する。

---

## 再開コマンド（PowerShell）

### ローカルで開発・テスト
```powershell
cd C:\Users\tatsu\.gemini\antigravity\scratch\gemini-cloudrun-lab
.\.venv\Scripts\uvicorn.exe main:app --reload --port 8080
```

### 変更を本番 Cloud Run へ反映
```powershell
git add .
git commit -m "Phase 2: <変更内容>"
git push
```
