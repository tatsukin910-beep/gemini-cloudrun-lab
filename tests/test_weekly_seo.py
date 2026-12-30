from contextlib import contextmanager, redirect_stdout
from datetime import datetime, timedelta, timezone
import io
import json
import os
import sys
import types
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

# .venv に google-api-python-client が未インストールでもモック単体テストを実行できるようにする
try:
    import googleapiclient.discovery  # noqa: F401
except ModuleNotFoundError:
    _gapi_pkg = types.ModuleType("googleapiclient")
    _gapi_disc = types.ModuleType("googleapiclient.discovery")
    _gapi_disc.build = MagicMock()
    _gapi_pkg.discovery = _gapi_disc
    sys.modules["googleapiclient"] = _gapi_pkg
    sys.modules["googleapiclient.discovery"] = _gapi_disc

from fastapi.testclient import TestClient

import main
import weekly_seo


JST = timezone(timedelta(hours=9))


class _FakeHTTPResponse:
    def __init__(self, status: int = 200) -> None:
        self.status = status

    def getcode(self) -> int:
        return self.status

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


class WeeklySeoUnitTests(unittest.TestCase):
    def test_fetch_weekly_query_diff_periods_and_extraction(self) -> None:
        fixed_now = datetime(2026, 12, 15, 21, 0, 0, tzinfo=JST)
        recorded_bodies: list[dict] = []

        def fake_query(siteUrl: str, body: dict):
            recorded_bodies.append({"siteUrl": siteUrl, "body": body})
            mock_exec = MagicMock()
            if body["startDate"] == "2026-12-06" and body["endDate"] == "2026-12-12":
                # 直近7日間（3日前〜9日前）
                mock_exec.execute.return_value = {
                    "rows": [
                        {"keys": ["閉鎖環境 構造"], "clicks": 3, "impressions": 40, "ctr": 0.075, "position": 8.2},
                        {"keys": ["制度的無応答"], "clicks": 1, "impressions": 25, "ctr": 0.04, "position": 12.4},
                        {"keys": ["孤立 情報遮断"], "clicks": 0, "impressions": 10, "ctr": 0.0, "position": 15.0},
                        {"keys": ["横ばいクエリ"], "clicks": 0, "impressions": 15, "ctr": 0.0, "position": 11.0},
                    ]
                }
            elif body["startDate"] == "2026-11-29" and body["endDate"] == "2026-12-05":
                # 前々週7日間（10日前〜16日前）
                mock_exec.execute.return_value = {
                    "rows": [
                        {"keys": ["閉鎖環境 構造"], "clicks": 1, "impressions": 15, "ctr": 0.066, "position": 10.5},
                        {"keys": ["孤立 情報遮断"], "clicks": 1, "impressions": 18, "ctr": 0.055, "position": 14.0},
                        {"keys": ["横ばいクエリ"], "clicks": 0, "impressions": 15, "ctr": 0.0, "position": 11.0},
                    ]
                }
            else:
                self.fail(f"Unexpected date range: {body['startDate']}..{body['endDate']}")
            return mock_exec

        fake_service = MagicMock()
        fake_service.searchanalytics.return_value.query.side_effect = fake_query

        class _FixedDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed_now if tz is not None else fixed_now.replace(tzinfo=None)

        with patch.object(weekly_seo, "datetime", _FixedDatetime):
            diff = weekly_seo.fetch_weekly_query_diff(row_limit=50, service=fake_service)

        self.assertEqual(len(recorded_bodies), 2)
        self.assertEqual(diff["recent_period"], {"start_date": "2026-12-06", "end_date": "2026-12-12"})
        self.assertEqual(diff["previous_period"], {"start_date": "2026-11-29", "end_date": "2026-12-05"})

        # 今週新しく出現したクエリ
        self.assertEqual(len(diff["new_queries"]), 1)
        self.assertEqual(diff["new_queries"][0]["query"], "制度的無応答")
        self.assertEqual(diff["new_queries"][0]["impressions"], 25)

        # 表示回数が増えたクエリ（減少・横ばいは除外）
        self.assertEqual(len(diff["increased_queries"]), 1)
        self.assertEqual(diff["increased_queries"][0]["query"], "閉鎖環境 構造")
        self.assertEqual(diff["increased_queries"][0]["previous_impressions"], 15)
        self.assertEqual(diff["increased_queries"][0]["recent_impressions"], 40)
        self.assertEqual(diff["increased_queries"][0]["impressions_diff"], 25)

    def test_check_public_urls_health_statuses_and_timeout(self) -> None:
        requested: list[tuple[str, str, float]] = []

        def fake_urlopen(req, timeout):
            requested.append((req.full_url, req.get_method(), timeout))
            if req.full_url.endswith("/.well-known/health"):
                raise HTTPError(req.full_url, 503, "Service Unavailable", {}, None)
            if req.full_url.endswith("/sitemap-index.xml"):
                raise URLError("timed out")
            return _FakeHTTPResponse(status=200)

        with patch.object(weekly_seo, "urlopen", side_effect=fake_urlopen):
            results = weekly_seo.check_public_urls_health("https://tatsuki-nakamura.com/")

        self.assertEqual(
            [url for url, _, _ in requested],
            [
                "https://tatsuki-nakamura.com/",
                "https://tatsuki-nakamura.com/.well-known/health",
                "https://tatsuki-nakamura.com/llms.txt",
                "https://tatsuki-nakamura.com/sitemap-index.xml",
            ],
        )
        self.assertTrue(all(method == "GET" and timeout == 5.0 for _, method, timeout in requested))

        by_path = {item["path"]: item for item in results}
        self.assertEqual(by_path["/"]["status_code"], 200)
        self.assertTrue(by_path["/"]["ok"])
        self.assertEqual(by_path["/.well-known/health"]["status_code"], 503)
        self.assertFalse(by_path["/.well-known/health"]["ok"])
        self.assertEqual(by_path["/llms.txt"]["status_code"], 200)
        self.assertTrue(by_path["/llms.txt"]["ok"])
        self.assertIsNone(by_path["/sitemap-index.xml"]["status_code"])
        self.assertFalse(by_path["/sitemap-index.xml"]["ok"])
        self.assertIn("timed out", by_path["/sitemap-index.xml"]["error"])

    def test_check_public_urls_health_normalizes_sc_domain(self) -> None:
        expected_urls = [
            "https://tatsuki-nakamura.com/",
            "https://tatsuki-nakamura.com/.well-known/health",
            "https://tatsuki-nakamura.com/llms.txt",
            "https://tatsuki-nakamura.com/sitemap-index.xml",
        ]

        requested_direct: list[str] = []

        def fake_urlopen_direct(req, timeout):
            requested_direct.append(req.full_url)
            return _FakeHTTPResponse(status=200)

        with patch.object(weekly_seo, "urlopen", side_effect=fake_urlopen_direct):
            results_direct = weekly_seo.check_public_urls_health("sc-domain:tatsuki-nakamura.com")

        self.assertEqual(requested_direct, expected_urls)
        self.assertTrue(all(item["ok"] and item["status_code"] == 200 for item in results_direct))

        requested_env: list[str] = []

        def fake_urlopen_env(req, timeout):
            requested_env.append(req.full_url)
            return _FakeHTTPResponse(status=200)

        with (
            patch.dict(os.environ, {"GSC_SITE_URL": "sc-domain:tatsuki-nakamura.com"}),
            patch.object(weekly_seo, "urlopen", side_effect=fake_urlopen_env),
        ):
            results_env = weekly_seo.check_public_urls_health()

        self.assertEqual(requested_env, expected_urls)
        self.assertTrue(all(item["ok"] and item["status_code"] == 200 for item in results_env))

    def test_analyze_queries_with_gemini_prompt_includes_sections_4_and_5(self) -> None:
        gsc_data = {
            "site_url": "https://tatsuki-nakamura.com/",
            "start_date": "2026-11-15",
            "end_date": "2026-12-12",
            "total_queries": 1,
            "queries": [
                {"query": "閉鎖環境 構造", "clicks": 3, "impressions": 40, "ctr": 7.5, "position": 8.2},
            ],
        }
        weekly_diff = {
            "recent_period": {"start_date": "2026-12-06", "end_date": "2026-12-12"},
            "previous_period": {"start_date": "2026-11-29", "end_date": "2026-12-05"},
            "recent_total_queries": 2,
            "previous_total_queries": 1,
            "new_queries": [
                {"query": "制度的無応答", "impressions": 25, "clicks": 1, "ctr": 4.0, "position": 12.4}
            ],
            "increased_queries": [
                {
                    "query": "閉鎖環境 構造",
                    "previous_impressions": 15,
                    "recent_impressions": 40,
                    "impressions_diff": 25,
                    "clicks": 3,
                    "clicks_diff": 2,
                    "position": 8.2,
                }
            ],
        }
        health_checks = [
            {"path": "/", "url": "https://tatsuki-nakamura.com/", "status_code": 200, "ok": True, "elapsed_ms": 80, "error": None},
            {"path": "/.well-known/health", "url": "https://tatsuki-nakamura.com/.well-known/health", "status_code": 200, "ok": True, "elapsed_ms": 60, "error": None},
            {"path": "/llms.txt", "url": "https://tatsuki-nakamura.com/llms.txt", "status_code": 200, "ok": True, "elapsed_ms": 50, "error": None},
            {"path": "/sitemap-index.xml", "url": "https://tatsuki-nakamura.com/sitemap-index.xml", "status_code": 200, "ok": True, "elapsed_ms": 55, "error": None},
        ]

        fake_client = MagicMock()
        fake_client.interactions.create.return_value = types.SimpleNamespace(
            output_text="## レポート\n4. 今週の新着・急上昇クエリ速報\n5. 公式サイト・SEOファイル稼働チェック結果"
        )

        with patch.object(weekly_seo, "get_genai_client", return_value=fake_client):
            report = weekly_seo.analyze_queries_with_gemini(
                gsc_data,
                weekly_diff=weekly_diff,
                health_checks=health_checks,
            )

        self.assertIn("4. 今週の新着・急上昇クエリ速報", report)
        self.assertIn("5. 公式サイト・SEOファイル稼働チェック結果", report)

        call_kwargs = fake_client.interactions.create.call_args.kwargs
        self.assertEqual(call_kwargs["model"], weekly_seo.MODEL_NAME)
        self.assertFalse(call_kwargs["store"])
        prompt = call_kwargs["input"]
        self.assertIn("4. **今週の新着・急上昇クエリ速報**", prompt)
        self.assertIn("5. **公式サイト・SEOファイル稼働チェック結果**", prompt)
        self.assertIn("非診断・構造分析のトーンを維持", prompt)
        self.assertIn("制度的無応答", prompt)
        self.assertIn("https://tatsuki-nakamura.com/.well-known/health : HTTP 200 [OK]", prompt)

    def test_analyze_queries_with_gemini_zero_queries_fallback(self) -> None:
        gsc_data = {
            "site_url": "https://tatsuki-nakamura.com/",
            "start_date": "2026-11-15",
            "end_date": "2026-12-12",
            "total_queries": 0,
            "queries": [],
        }
        health_checks = [
            {"path": "/", "url": "https://tatsuki-nakamura.com/", "status_code": 200, "ok": True, "elapsed_ms": 40, "error": None},
        ]

        with patch.object(weekly_seo, "get_genai_client") as mock_client:
            report = weekly_seo.analyze_queries_with_gemini(gsc_data, weekly_diff=None, health_checks=health_checks)

        mock_client.assert_not_called()
        self.assertIn("4. 今週の新着・急上昇クエリ速報", report)
        self.assertIn("5. 公式サイト・SEOファイル稼働チェック結果", report)
        self.assertIn("HTTP 200 [OK]", report)


class EndpointsRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(main.app)

    def test_weekly_seo_endpoint_auth_and_payload(self) -> None:
        unauth = self.client.post("/internal/weekly-seo")
        self.assertEqual(unauth.status_code, 401)

        fake_gsc_28 = {
            "site_url": "https://tatsuki-nakamura.com/",
            "start_date": "2026-11-15",
            "end_date": "2026-12-12",
            "total_queries": 1,
            "queries": [{"query": "閉鎖環境", "clicks": 2, "impressions": 30, "ctr": 6.67, "position": 9.1}],
        }
        fake_diff = {
            "recent_period": {"start_date": "2026-12-06", "end_date": "2026-12-12"},
            "previous_period": {"start_date": "2026-11-29", "end_date": "2026-12-05"},
            "recent_total_queries": 1,
            "previous_total_queries": 0,
            "new_queries": [{"query": "閉鎖環境", "impressions": 30, "clicks": 2, "ctr": 6.67, "position": 9.1}],
            "increased_queries": [],
        }
        fake_health = [
            {"path": "/", "url": "https://tatsuki-nakamura.com/", "status_code": 200, "ok": True, "elapsed_ms": 50, "error": None},
        ]

        with (
            patch.object(weekly_seo, "_build_searchconsole_service", return_value=MagicMock()),
            patch.object(weekly_seo, "fetch_non_brand_queries", return_value=fake_gsc_28),
            patch.object(weekly_seo, "fetch_weekly_query_diff", return_value=fake_diff),
            patch.object(weekly_seo, "check_public_urls_health", return_value=fake_health),
            patch.object(weekly_seo, "analyze_queries_with_gemini", return_value="mock-markdown"),
        ):
            res = self.client.post(
                "/internal/weekly-seo",
                headers={"Authorization": "Bearer dummy-oidc-token"},
            )

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers.get("cache-control"), "no-store")
        body = res.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["total_queries"], 1)
        self.assertEqual(body["weekly_diff"], fake_diff)
        self.assertEqual(body["health_checks"], fake_health)
        self.assertEqual(body["report_markdown"], "mock-markdown")

    def test_weekly_seo_endpoint_emits_single_line_structured_json_without_secrets(self) -> None:
        dummy_secret = "unit-test-secret-do-not-log-99999"
        fake_gsc_28 = {
            "site_url": "https://tatsuki-nakamura.com/",
            "start_date": "2026-11-15",
            "end_date": "2026-12-12",
            "total_queries": 1,
            "queries": [{"query": "閉鎖環境", "clicks": 2, "impressions": 30, "ctr": 6.67, "position": 9.1}],
        }
        fake_diff = {
            "recent_period": {"start_date": "2026-12-06", "end_date": "2026-12-12"},
            "previous_period": {"start_date": "2026-11-29", "end_date": "2026-12-05"},
            "recent_total_queries": 1,
            "previous_total_queries": 0,
            "new_queries": [{"query": "閉鎖環境", "impressions": 30, "clicks": 2, "ctr": 6.67, "position": 9.1}],
            "increased_queries": [],
        }
        fake_health = [
            {"path": "/", "url": "https://tatsuki-nakamura.com/", "status_code": 200, "ok": True, "elapsed_ms": 50, "error": None},
        ]
        multiline_markdown = "## レポート\n1. 検索ニーズ要約\n2. note 案3本"

        buf = io.StringIO()
        with (
            patch.dict(os.environ, {"API_KEY": dummy_secret}, clear=False),
            patch.object(weekly_seo, "_build_searchconsole_service", return_value=MagicMock()),
            patch.object(weekly_seo, "fetch_non_brand_queries", return_value=fake_gsc_28),
            patch.object(weekly_seo, "fetch_weekly_query_diff", return_value=fake_diff),
            patch.object(weekly_seo, "check_public_urls_health", return_value=fake_health),
            patch.object(weekly_seo, "analyze_queries_with_gemini", return_value=multiline_markdown),
            redirect_stdout(buf),
        ):
            res = self.client.post(
                "/internal/weekly-seo",
                headers={"X-API-Key": dummy_secret},
            )

        self.assertEqual(res.status_code, 200)
        body = res.json()

        raw_stdout = buf.getvalue()
        lines = raw_stdout.splitlines()
        self.assertEqual(len(lines), 1)
        self.assertNotIn(dummy_secret, raw_stdout)

        entry = json.loads(lines[0])
        self.assertEqual(entry["severity"], "INFO")
        self.assertEqual(entry["event"], "weekly_seo_report")
        self.assertEqual(entry["generated_at"], body["generated_at"])
        self.assertIn("report", entry)
        self.assertEqual(entry["report"]["weekly_diff"], fake_diff)
        self.assertEqual(entry["report"]["health_checks"], fake_health)
        self.assertEqual(entry["report"]["report_markdown"], multiline_markdown)

    def test_emit_weekly_seo_log_truncates_oversized_payload(self) -> None:
        oversized_payload = {
            "status": "ok",
            "generated_at": "2026-12-28T09:00:00+09:00",
            "period": {"start_date": "2026-11-28", "end_date": "2026-12-25"},
            "total_queries": 100,
            "top_queries": [{"query": f"q{i}", "impressions": i} for i in range(50)],
            "weekly_diff": {
                "new_queries": [{"query": f"new{i}", "impressions": i} for i in range(50)],
                "increased_queries": [{"query": f"inc{i}", "impressions_diff": i} for i in range(50)],
            },
            "health_checks": [{"path": "/", "status_code": 200, "ok": True}],
            "report_markdown": "日本語レポート本文\n" * 2000,
        }
        buf = io.StringIO()
        with redirect_stdout(buf):
            weekly_seo._emit_weekly_seo_log(oversized_payload, max_bytes=4096)

        lines = buf.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertLessEqual(len(lines[0].encode("utf-8")), 4096)
        entry = json.loads(lines[0])
        self.assertEqual(entry["severity"], "INFO")
        self.assertEqual(entry["event"], "weekly_seo_report")
        self.assertTrue(entry["report"]["truncated"])
        self.assertTrue(entry["report"]["report_markdown"].endswith("...(truncated)"))

    def test_existing_endpoints_unaffected(self) -> None:
        # 1. GET /health
        health_res = self.client.get("/health")
        self.assertEqual(health_res.status_code, 200)
        self.assertEqual(health_res.json(), {"status": "ok"})

        fake_client = MagicMock()

        with patch.object(main, "API_KEY", ""), patch.object(main, "get_genai_client", return_value=fake_client):
            # 2. POST /chat（後方互換のため temperature を渡してもエラーにならず SDK へ送られない）
            fake_client.interactions.create.return_value = types.SimpleNamespace(output_text="テスト応答です。")
            chat_res = self.client.post("/chat", json={"prompt": "こんにちは", "temperature": 0.7})
            self.assertEqual(chat_res.status_code, 200)
            self.assertEqual(chat_res.json()["reply"], "テスト応答です。")
            chat_kwargs = fake_client.interactions.create.call_args.kwargs
            self.assertEqual(chat_kwargs["model"], main.MODEL_NAME)
            self.assertEqual(chat_kwargs["input"], "こんにちは")
            self.assertFalse(chat_kwargs["store"])
            self.assertNotIn("temperature", chat_kwargs)

            # 3. POST /summarize
            summary_payload = {
                "title": "テスト要約",
                "summary": "これはテスト用の要約です。",
                "key_points": ["要点1", "要点2", "要点3"],
                "tags": ["tag1", "tag2", "tag3"],
                "sentiment": "neutral",
            }
            fake_client.interactions.create.return_value = types.SimpleNamespace(
                output_text=json.dumps(summary_payload, ensure_ascii=False)
            )
            sum_res = self.client.post("/summarize", json={"text": "要約対象の本文です。"})
            self.assertEqual(sum_res.status_code, 200)
            self.assertEqual(sum_res.json()["result"]["title"], "テスト要約")
            sum_kwargs = fake_client.interactions.create.call_args.kwargs
            self.assertFalse(sum_kwargs["store"])
            self.assertEqual(sum_kwargs["response_format"]["type"], "text")
            self.assertEqual(sum_kwargs["response_format"]["mime_type"], "application/json")
            self.assertEqual(sum_kwargs["response_format"]["schema"], main.SummaryResult.model_json_schema())

            # 4. POST /cma-analyze
            cma_payload = {
                "overview": "非診断的・構造的観点からの整理です。",
                "relevant_layers": ["L1 孤立・情報遮断: 外部情報の遮断"],
                "structural_dynamics": ["情報遮断による孤立の固定化"],
                "research_questions": ["制度的無応答が生じる条件は何か"],
                "non_diagnostic_note": "個人の診断や臨床助言は行いません。",
            }
            fake_client.interactions.create.return_value = types.SimpleNamespace(
                output_text=json.dumps(cma_payload, ensure_ascii=False)
            )
            cma_res = self.client.post("/cma-analyze", json={"text": "構造整理対象の研究メモです。"})
            self.assertEqual(cma_res.status_code, 200)
            self.assertEqual(cma_res.json()["result"]["overview"], "非診断的・構造的観点からの整理です。")
            cma_kwargs = fake_client.interactions.create.call_args.kwargs
            self.assertFalse(cma_kwargs["store"])
            self.assertEqual(cma_kwargs["system_instruction"], main.CMA_SYSTEM_INSTRUCTION)
            self.assertEqual(cma_kwargs["response_format"]["type"], "text")
            self.assertEqual(cma_kwargs["response_format"]["mime_type"], "application/json")
            self.assertEqual(cma_kwargs["response_format"]["schema"], main.CmaAnalysisResult.model_json_schema())


if __name__ == "__main__":
    unittest.main()
