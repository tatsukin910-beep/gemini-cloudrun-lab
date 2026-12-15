from datetime import datetime, timedelta, timezone
from functools import lru_cache
import os
import secrets
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Response
import google.auth
from google import genai
from googleapiclient.discovery import build

router = APIRouter()

JST = timezone(timedelta(hours=9))
DEFAULT_SITE_URL = "https://tatsuki-nakamura.com/"
PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT", "project-4cf3a8a0-1851-404f-a33")
LOCATION = os.getenv("GOOGLE_CLOUD_LOCATION", "global")
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

# ブランド検索語（除外対象）
BRAND_EXCLUSIONS = [
    "中村達希",
    "中村 達希",
    "Tatsuki Nakamura",
    "tatsuki-nakamura",
    "CMA",
    "複合的多層的虐待",
    "Complex Multilayered Abuse",
]


def _get_site_url() -> str:
    return os.getenv("GSC_SITE_URL", DEFAULT_SITE_URL).strip() or DEFAULT_SITE_URL


def _get_internal_api_key() -> str:
    """LAB_API_KEY を優先し、未設定の場合は既存の API_KEY にフォールバックする。"""
    return (os.getenv("LAB_API_KEY") or os.getenv("API_KEY") or "").strip()


@lru_cache(maxsize=1)
def get_genai_client() -> genai.Client:
    """ADC 認証を使って Vertex AI 経由で Gemini に接続するクライアントを返す（main.py と同一設定）。"""
    return genai.Client(
        vertexai=True,
        project=PROJECT_ID,
        location=LOCATION,
    )


def _verify_access(x_api_key: str | None, authorization: str | None) -> None:
    """
    Cloud Scheduler からの OIDC Authorization ヘッダ、
    または管理用の X-API-Key のいずれかが存在することを検証する。
    （Cloud Run の IAM 認証と併用する二重防御）
    """
    if authorization and authorization.startswith("Bearer ") and authorization[7:].strip():
        return
    internal_api_key = _get_internal_api_key()
    if internal_api_key and x_api_key and secrets.compare_digest(x_api_key, internal_api_key):
        return
    raise HTTPException(status_code=401, detail="Unauthorized internal endpoint access")


def fetch_non_brand_queries(days: int = 28, row_limit: int = 50) -> dict[str, Any]:
    """Search Console API から過去28日間の非ブランドクエリを取得する。"""
    site_url = _get_site_url()
    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/webmasters.readonly"]
    )
    service = build("searchconsole", "v1", credentials=credentials, cache_discovery=False)

    # Search Console のデータ確定遅延（約2〜3日）を考慮した期間設定
    end_date = (datetime.now(JST) - timedelta(days=3)).date()
    start_date = end_date - timedelta(days=days - 1)

    filters = [
        {
            "dimension": "query",
            "operator": "notContains",
            "expression": term,
        }
        for term in BRAND_EXCLUSIONS
    ]

    request_body = {
        "startDate": start_date.isoformat(),
        "endDate": end_date.isoformat(),
        "dimensions": ["query"],
        "dimensionFilterGroups": [
            {
                "groupType": "and",
                "filters": filters,
            }
        ],
        "rowLimit": row_limit,
    }

    response = (
        service.searchanalytics()
        .query(siteUrl=site_url, body=request_body)
        .execute()
    )

    rows = []
    for row in response.get("rows", []):
        rows.append(
            {
                "query": row["keys"][0],
                "clicks": row.get("clicks", 0),
                "impressions": row.get("impressions", 0),
                "ctr": round(row.get("ctr", 0.0) * 100, 2),
                "position": round(row.get("position", 0.0), 1),
            }
        )

    return {
        "site_url": site_url,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "total_queries": len(rows),
        "queries": rows,
    }


def analyze_queries_with_gemini(gsc_data: dict[str, Any]) -> str:
    """取得した非ブランドクエリ群を Gemini API で分析し Markdown レポートを生成する。"""
    if not gsc_data["queries"]:
        return (
            f"### 週次非ブランド検索レポート（{gsc_data['start_date']} 〜 {gsc_data['end_date']}）\n\n"
            "対象期間内の非ブランド検索クエリはまだ 0 件です。"
            "引き続き X（@tatsu97910）や note での日常発信・導線蓄積を継続してください。"
        )

    client = get_genai_client()

    query_lines = "\n".join(
        f"- 「{q['query']}」: 表示 {q['impressions']}回 / クリック {q['clicks']}回 / 平均順位 {q['position']}位"
        for q in gsc_data["queries"]
    )

    prompt = f"""あなたは独立研究者・中村達希（Tatsuki Nakamura）の研究広報・SEOアナリストです。
公式サイト（https://tatsuki-nakamura.com/）は「複合的多層的虐待（CMA：Complex Multilayered Abuse）Theory Definition v2.1.1」の一次アーカイブであり、非診断の構造分析フレームワーク（Experience ≠ Theory）を扱っています。

以下は Google Search Console から取得した過去28日間（{gsc_data['start_date']} 〜 {gsc_data['end_date']}）の「非ブランド検索クエリ（指名検索を除外した一般の検索語）」一覧です。

【非ブランド検索クエリ一覧】
{query_lines}

このデータをもとに、以下の3項目を簡潔かつ実践的な日本語 Markdown でまとめてください。
なお、医療・心理の診断や臨床助言と誤認される表現は避け、非診断・構造分析のトーンを維持してください。

1. **検索ニーズの傾向要約（3点以内）**
  - どのような言葉・悩み・構造的疑問からサイトが見つけられているか。
2. **次に note（https://note.com/tatsu97910）で書くべき解説記事テーマ案（3本）**
  - 上記の検索クエリに自然に答えつつ、一次定義の参照先として公式サイト（/framework/ または /research/）へリンクをつなぐためのタイトル案と構成メモ。
3. **既存ページの改善・導線チェック（1〜2点）**
  - サイト全体の凍結方針（コード改修は最小限）を尊重しつつ、メタ説明や外部発信で意識すべきポイント。
"""

    response = client.models.generate_content(
        model=MODEL_NAME,
        contents=prompt,
    )
    return (response.text or "").strip()


@router.post("/internal/weekly-seo")
def run_weekly_seo_report(
    response: Response,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    _verify_access(x_api_key, authorization)
    response.headers["Cache-Control"] = "no-store"

    try:
        gsc_data = fetch_non_brand_queries(days=28, row_limit=50)
        report_markdown = analyze_queries_with_gemini(gsc_data)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Weekly SEO report error: {exc}") from exc

    return {
        "status": "ok",
        "generated_at": datetime.now(JST).isoformat(),
        "period": {
            "start_date": gsc_data["start_date"],
            "end_date": gsc_data["end_date"],
        },
        "total_queries": gsc_data["total_queries"],
        "top_queries": gsc_data["queries"][:10],
        "report_markdown": report_markdown,
    }
