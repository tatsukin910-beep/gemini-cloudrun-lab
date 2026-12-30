from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import json
import os
import secrets
import time
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from fastapi import APIRouter, Header, HTTPException, Response
import google.auth
from google import genai
from googleapiclient.discovery import build

router = APIRouter()

JST = timezone(timedelta(hours=9))
DEFAULT_SITE_URL = "https://tatsuki-nakamura.com/"
PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT", "project-4cf3a8a0-1851-404f-a33")
LOCATION = os.getenv("GOOGLE_CLOUD_LOCATION", "global")
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-helium")
HEALTH_CHECK_TIMEOUT_SECONDS = 5.0
MAX_LOG_ENTRY_BYTES = 200_000
HEALTH_CHECK_PATHS = [
    "/",
    "/.well-known/health",
    "/llms.txt",
    "/sitemap-index.xml",
]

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
        enterprise=True,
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


def _build_searchconsole_service() -> Any:
    """Google Search Console API v1 クライアントを生成する。"""
    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/webmasters.readonly"]
    )
    return build("searchconsole", "v1", credentials=credentials, cache_discovery=False)


def _fetch_non_brand_queries_for_range(
    service: Any,
    site_url: str,
    start_date: date,
    end_date: date,
    row_limit: int = 50,
) -> dict[str, Any]:
    """指定期間（start_date 〜 end_date）の非ブランド検索クエリを取得する。"""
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


def fetch_non_brand_queries(
    days: int = 28,
    row_limit: int = 50,
    *,
    end_offset_days: int = 3,
    service: Any | None = None,
) -> dict[str, Any]:
    """Search Console API から指定日数分の非ブランドクエリを取得する。"""
    site_url = _get_site_url()
    gsc_service = service or _build_searchconsole_service()

    # Search Console のデータ確定遅延（約2〜3日）を考慮した期間設定
    end_date = (datetime.now(JST) - timedelta(days=end_offset_days)).date()
    start_date = end_date - timedelta(days=days - 1)

    return _fetch_non_brand_queries_for_range(
        service=gsc_service,
        site_url=site_url,
        start_date=start_date,
        end_date=end_date,
        row_limit=row_limit,
    )


def compute_weekly_query_diff(
    recent_data: dict[str, Any],
    previous_data: dict[str, Any],
) -> dict[str, Any]:
    """直近7日間と前々週7日間の非ブランドクエリを比較し、新着・増加クエリを抽出する。"""
    previous_map = {
        q["query"]: q for q in previous_data.get("queries", [])
    }

    new_queries: list[dict[str, Any]] = []
    increased_queries: list[dict[str, Any]] = []

    for q in recent_data.get("queries", []):
        prev = previous_map.get(q["query"])
        if prev is None:
            new_queries.append(
                {
                    "query": q["query"],
                    "impressions": q["impressions"],
                    "clicks": q["clicks"],
                    "ctr": q["ctr"],
                    "position": q["position"],
                }
            )
            continue

        impressions_diff = q["impressions"] - prev["impressions"]
        if impressions_diff > 0:
            increased_queries.append(
                {
                    "query": q["query"],
                    "previous_impressions": prev["impressions"],
                    "recent_impressions": q["impressions"],
                    "impressions_diff": impressions_diff,
                    "clicks": q["clicks"],
                    "clicks_diff": q["clicks"] - prev["clicks"],
                    "position": q["position"],
                }
            )

    new_queries.sort(key=lambda item: (-item["impressions"], -item["clicks"], item["query"]))
    increased_queries.sort(
        key=lambda item: (-item["impressions_diff"], -item["recent_impressions"], item["query"])
    )

    return {
        "recent_period": {
            "start_date": recent_data["start_date"],
            "end_date": recent_data["end_date"],
        },
        "previous_period": {
            "start_date": previous_data["start_date"],
            "end_date": previous_data["end_date"],
        },
        "recent_total_queries": recent_data["total_queries"],
        "previous_total_queries": previous_data["total_queries"],
        "new_queries": new_queries,
        "increased_queries": increased_queries,
    }


def fetch_weekly_query_diff(
    row_limit: int = 50,
    *,
    service: Any | None = None,
) -> dict[str, Any]:
    """直近7日間（3日前〜9日前）と前々週7日間（10日前〜16日前）の差分を取得する。"""
    gsc_service = service or _build_searchconsole_service()
    recent_data = fetch_non_brand_queries(
        days=7,
        row_limit=row_limit,
        end_offset_days=3,
        service=gsc_service,
    )
    previous_data = fetch_non_brand_queries(
        days=7,
        row_limit=row_limit,
        end_offset_days=10,
        service=gsc_service,
    )
    return compute_weekly_query_diff(recent_data, previous_data)


def check_public_urls_health(
    base_url: str | None = None,
    timeout: float = HEALTH_CHECK_TIMEOUT_SECONDS,
) -> list[dict[str, Any]]:
    """主要公開URLに対して軽量な GET 死活チェックを行い、HTTP ステータス一覧を返す。"""
    raw_base = (base_url or _get_site_url()).strip()
    if raw_base.startswith("sc-domain:"):
        raw_base = "https://" + raw_base[len("sc-domain:"):].lstrip("/")
    base = raw_base.rstrip("/")
    results: list[dict[str, Any]] = []

    for path in HEALTH_CHECK_PATHS:
        url = f"{base}{path}"
        req = Request(
            url,
            method="GET",
            headers={"User-Agent": "gemini-cloudrun-lab-weekly-seo/1.0"},
        )
        started = time.monotonic()
        status_code: int | None = None
        ok = False
        error: str | None = None

        try:
            with urlopen(req, timeout=timeout) as resp:
                status_code = getattr(resp, "status", None) or resp.getcode()
                ok = status_code is not None and 200 <= status_code < 400
        except HTTPError as exc:
            status_code = exc.code
            ok = False
            error = f"HTTP {exc.code}: {exc.reason}"
            exc.close()
        except Exception as exc:
            status_code = None
            ok = False
            error = str(exc)

        elapsed_ms = round((time.monotonic() - started) * 1000)
        results.append(
            {
                "path": path,
                "url": url,
                "status_code": status_code,
                "ok": ok,
                "elapsed_ms": elapsed_ms,
                "error": error,
            }
        )

    return results


def _format_weekly_diff_lines(weekly_diff: dict[str, Any] | None) -> str:
    """7日間差分データをプロンプト・フォールバック出力用のテキストに整形する。"""
    if not weekly_diff:
        return "差分データ未取得"

    recent_p = weekly_diff["recent_period"]
    prev_p = weekly_diff["previous_period"]
    new_queries = weekly_diff.get("new_queries", [])
    increased_queries = weekly_diff.get("increased_queries", [])

    lines = [
        f"比較期間: 直近7日間（{recent_p['start_date']} 〜 {recent_p['end_date']}） vs 前々週7日間（{prev_p['start_date']} 〜 {prev_p['end_date']}）",
        "",
        "【今週新しく出現したクエリ（前週0件→今週出現）】",
    ]
    if new_queries:
        for q in new_queries:
            lines.append(
                f"- 「{q['query']}」: 表示 {q['impressions']}回 / クリック {q['clicks']}回 / 平均順位 {q['position']}位"
            )
    else:
        lines.append("- 該当なし（0件）")

    lines.append("")
    lines.append("【表示回数が増えたクエリ（前週比増加）】")
    if increased_queries:
        for q in increased_queries:
            lines.append(
                f"- 「{q['query']}」: 表示 {q['previous_impressions']}回 → {q['recent_impressions']}回（+{q['impressions_diff']}回） / クリック {q['clicks']}回 / 平均順位 {q['position']}位"
            )
    else:
        lines.append("- 該当なし（0件）")

    return "\n".join(lines)


def _format_health_check_lines(health_checks: list[dict[str, Any]] | None) -> str:
    """主要公開URLの死活チェック結果をプロンプト・フォールバック出力用のテキストに整形する。"""
    if not health_checks:
        return "- 死活チェック未実施"

    lines = []
    for item in health_checks:
        status_label = f"HTTP {item['status_code']}" if item["status_code"] is not None else "ERROR"
        state_label = "OK" if item["ok"] else "NG"
        detail = f"（{item['error']}）" if item.get("error") else ""
        lines.append(
            f"- {item['url']} : {status_label} [{state_label}] ({item['elapsed_ms']}ms){detail}"
        )
    return "\n".join(lines)


def analyze_queries_with_gemini(
    gsc_data: dict[str, Any],
    weekly_diff: dict[str, Any] | None = None,
    health_checks: list[dict[str, Any]] | None = None,
) -> str:
    """取得した非ブランドクエリ群・週次差分・URL死活チェックを Gemini API で分析し Markdown レポートを生成する。"""
    diff_text = _format_weekly_diff_lines(weekly_diff)
    health_text = _format_health_check_lines(health_checks)

    if not gsc_data["queries"]:
        return (
            f"### 週次非ブランド検索レポート（{gsc_data['start_date']} 〜 {gsc_data['end_date']}）\n\n"
            "対象期間内の非ブランド検索クエリはまだ 0 件です。"
            "引き続き X（@tatsu97910）や note での日常発信・導線蓄積を継続してください。\n\n"
            "#### 4. 今週の新着・急上昇クエリ速報\n"
            f"{diff_text}\n\n"
            "#### 5. 公式サイト・SEOファイル稼働チェック結果\n"
            f"{health_text}"
        )

    client = get_genai_client()

    query_lines = "\n".join(
        f"- 「{q['query']}」: 表示 {q['impressions']}回 / クリック {q['clicks']}回 / 平均順位 {q['position']}位"
        for q in gsc_data["queries"]
    )

    prompt = f"""あなたは独立研究者・中村達希（Tatsuki Nakamura）の研究広報・SEOアナリストです。
公式サイト（https://tatsuki-nakamura.com/）は「複合的多層的虐待（CMA：Complex Multilayered Abuse）Theory Definition v2.1.1」の一次アーカイブであり、非診断の構造分析フレームワーク（Experience ≠ Theory）を扱っています。

以下は Google Search Console から取得した過去28日間（{gsc_data['start_date']} 〜 {gsc_data['end_date']}）の「非ブランド検索クエリ（指名検索を除外した一般の検索語）」一覧、直近7日間と前々週7日間の差分データ、および主要公開URLの軽量死活チェック結果です。

【非ブランド検索クエリ一覧（過去28日間）】
{query_lines}

【7日間 vs 前7日間のクエリ差分】
{diff_text}

【主要公開URLの軽量死活チェック結果（GET / タイムアウト5秒）】
{health_text}

このデータをもとに、以下の5項目を簡潔かつ実践的な日本語 Markdown でまとめてください。
なお、医療・心理の診断や臨床助言と誤認される表現は避け、非診断・構造分析のトーンを維持してください。

1. **検索ニーズの傾向要約（3点以内）**
  - どのような言葉・悩み・構造的疑問からサイトが見つけられているか。
2. **次に note（https://note.com/tatsu97910）で書くべき解説記事テーマ案（3本）**
  - 上記の検索クエリに自然に答えつつ、一次定義の参照先として公式サイト（/framework/ または /research/）へリンクをつなぐためのタイトル案と構成メモ。
3. **既存ページの改善・導線チェック（1〜2点）**
  - サイト全体の凍結方針（コード改修は最小限）を尊重しつつ、メタ説明や外部発信で意識すべきポイント。
4. **今週の新着・急上昇クエリ速報**
  - 直近7日間と前々週7日間の差分に基づき、「今週新しく出現したクエリ」と「表示回数が増えたクエリ」を整理し、構造分析フレームワークへの関心動向を簡潔にまとめる（該当なしの場合はその旨を明記）。
5. **公式サイト・SEOファイル稼働チェック結果**
  - 主要公開URL（`/`、`/.well-known/health`、`/llms.txt`、`/sitemap-index.xml`）の HTTP ステータス一覧を表または箇条書きで示し、稼働状況と異常時の確認ポイントを簡潔に報告する。
"""

    interaction = client.interactions.create(
        model=MODEL_NAME,
        input=prompt,
        store=False,
    )
    return (interaction.output_text or "").strip()


def _truncate_utf8(text: str, max_bytes: int) -> str:
    """UTF-8 バイト上限内に収まるように安全に文字列を切り詰める。"""
    if max_bytes <= 0:
        return ""
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    suffix = "\n...(truncated)"
    suffix_bytes = len(suffix.encode("utf-8"))
    if max_bytes <= suffix_bytes:
        return encoded[:max_bytes].decode("utf-8", errors="ignore")
    trimmed = encoded[: max_bytes - suffix_bytes].decode("utf-8", errors="ignore")
    return trimmed + suffix


def _emit_weekly_seo_log(payload: dict[str, Any], max_bytes: int = MAX_LOG_ENTRY_BYTES) -> None:
    """Cloud Logging 向けの構造化 1 行 JSON ログを stdout へ出力する（シークレットは一切含めない）。"""
    report_body: dict[str, Any] = {
        "period": payload.get("period"),
        "total_queries": payload.get("total_queries"),
        "top_queries": payload.get("top_queries", []),
        "weekly_diff": payload.get("weekly_diff"),
        "health_checks": payload.get("health_checks", []),
        "report_markdown": payload.get("report_markdown", ""),
    }
    log_entry: dict[str, Any] = {
        "severity": "INFO",
        "event": "weekly_seo_report",
        "generated_at": payload.get("generated_at"),
        "report": report_body,
    }

    serialized = json.dumps(log_entry, ensure_ascii=False, separators=(",", ":"))
    if len(serialized.encode("utf-8")) > max_bytes:
        weekly_diff = report_body.get("weekly_diff")
        if isinstance(weekly_diff, dict):
            trimmed_diff = dict(weekly_diff)
            if isinstance(trimmed_diff.get("new_queries"), list):
                trimmed_diff["new_queries"] = trimmed_diff["new_queries"][:10]
            if isinstance(trimmed_diff.get("increased_queries"), list):
                trimmed_diff["increased_queries"] = trimmed_diff["increased_queries"][:10]
            report_body["weekly_diff"] = trimmed_diff
        if isinstance(report_body.get("top_queries"), list):
            report_body["top_queries"] = report_body["top_queries"][:10]
        report_body["truncated"] = True
        serialized = json.dumps(log_entry, ensure_ascii=False, separators=(",", ":"))

    if len(serialized.encode("utf-8")) > max_bytes:
        markdown = str(report_body.get("report_markdown") or "")
        report_body["report_markdown"] = ""
        base_bytes = len(json.dumps(log_entry, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        # JSON エスケープによる膨張を見込み、余裕をもって切り詰める
        available = max(0, (max_bytes - base_bytes) // 2)
        report_body["report_markdown"] = _truncate_utf8(markdown, available)
        report_body["truncated"] = True
        serialized = json.dumps(log_entry, ensure_ascii=False, separators=(",", ":"))

    print(serialized, flush=True)


@router.post("/internal/weekly-seo")
def run_weekly_seo_report(
    response: Response,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    _verify_access(x_api_key, authorization)
    response.headers["Cache-Control"] = "no-store"

    try:
        gsc_service = _build_searchconsole_service()
        gsc_data = fetch_non_brand_queries(days=28, row_limit=50, service=gsc_service)
        weekly_diff = fetch_weekly_query_diff(row_limit=50, service=gsc_service)
        health_checks = check_public_urls_health()
        report_markdown = analyze_queries_with_gemini(
            gsc_data,
            weekly_diff=weekly_diff,
            health_checks=health_checks,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Weekly SEO report error: {exc}") from exc

    payload: dict[str, Any] = {
        "status": "ok",
        "generated_at": datetime.now(JST).isoformat(),
        "period": {
            "start_date": gsc_data["start_date"],
            "end_date": gsc_data["end_date"],
        },
        "total_queries": gsc_data["total_queries"],
        "top_queries": gsc_data["queries"][:10],
        "weekly_diff": weekly_diff,
        "health_checks": health_checks,
        "report_markdown": report_markdown,
    }
    _emit_weekly_seo_log(payload)
    return payload
