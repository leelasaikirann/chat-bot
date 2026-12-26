"""Unit and API tests for the local Power BI chatbot."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chat_store import ChatStore
from gemini_analyst import (
    ChartSpec,
    ask_question,
    execute_pandas_code,
    format_result_preview,
    parse_query_plan,
    validate_safe_code,
)
from pbix_loader import build_schema_prompt, is_auto_date_table, load_pbix
from server import app, serialize_result, state
from settings_store import (
    AppPreferences,
    load_all_api_keys,
    load_api_key,
    load_preferences,
    mask_api_key,
    save_api_key_to_env,
    save_preferences,
)


class TestGeminiAnalystSafetyAndExecution(unittest.TestCase):
    def setUp(self) -> None:
        self.tables = {
            "Sales": pd.DataFrame(
                {
                    "Region": ["East", "West", "East"],
                    "Revenue": [100.0, 250.0, 50.0],
                }
            )
        }

    def test_blocks_imports_and_dangerous_calls(self) -> None:
        bad_snippets = [
            "import os\nresult = 1",
            "from pathlib import Path\nresult = 1",
            "result = open('secret.txt').read()",
            "result = ().__class__.__bases__",
            "result = eval('1 + 1')",
        ]
        for snippet in bad_snippets:
            with self.subTest(snippet=snippet):
                with self.assertRaises(ValueError):
                    validate_safe_code(snippet)

    def test_executes_valid_pandas_query(self) -> None:
        code = (
            'df = tables["Sales"]\n'
            'result = df.groupby("Region", as_index=False)["Revenue"].sum()'
        )
        res = execute_pandas_code(code, self.tables)
        self.assertIsInstance(res, pd.DataFrame)
        east_rev = res.loc[res["Region"] == "East", "Revenue"].iloc[0]
        self.assertEqual(east_rev, 150.0)

    def test_requires_result_variable(self) -> None:
        with self.assertRaises(ValueError):
            execute_pandas_code('x = tables["Sales"].shape[0]', self.tables)

    def test_format_result_preview_without_tabulate(self) -> None:
        preview = format_result_preview(self.tables["Sales"])
        self.assertIn("Region", preview)
        self.assertIn("East", preview)

    def test_parse_query_plan_fenced_and_raw_json(self) -> None:
        fenced = 'Here is the plan:\n```json\n{"needs_code": true, "python_code": "result = 42", "explanation": "Answer"}\n```'
        plan = parse_query_plan(fenced)
        self.assertTrue(plan.needs_code)
        self.assertEqual(plan.python_code, "result = 42")

    def test_ask_question_openai_compat_provider_mock(self) -> None:
        from unittest.mock import patch

        fake_json = '{"needs_code": true, "python_code": "result = float(tables[\\"Sales\\"][\\"Revenue\\"].sum())", "explanation": "Summed Revenue."}'
        with patch("gemini_analyst._call_openai_compat", return_value=fake_json):
            res = ask_question(
                api_key="gsk_test_key",
                model_name="openai/gpt-oss-120b",
                question="What is total revenue?",
                schema_prompt="Table Sales (Region, Revenue)",
                tables=self.tables,
                history=[],
                schema_only_privacy=True,
                provider="groq",
            )
        self.assertEqual(res.result_data, 400.0)
        self.assertIsNone(res.error)


class TestSchemaPrompt(unittest.TestCase):
    def test_metadata_only_excludes_row_values(self) -> None:
        tables = {
            "Sales": pd.DataFrame({"Customer": ["SecretCustomerXYZ"], "Amount": [99999]})
        }
        schema_df = pd.DataFrame(
            [
                {"TableName": "Sales", "ColumnName": "Customer", "PandasDataType": "object"},
                {"TableName": "Sales", "ColumnName": "Amount", "PandasDataType": "int64"},
            ]
        )
        rel_df = pd.DataFrame(
            [
                {
                    "FromTableName": "Sales",
                    "FromColumnName": "Customer",
                    "ToTableName": "Customers",
                    "ToColumnName": "Name",
                    "Cardinality": "ManyToOne",
                    "IsActive": True,
                }
            ]
        )
        measures_df = pd.DataFrame(
            [
                {
                    "TableName": "Sales",
                    "Name": "Total Revenue",
                    "Expression": "SUM(Sales[Amount])",
                }
            ]
        )
        prompt = build_schema_prompt(
            tables=tables,
            schema_df=schema_df,
            relationships_df=rel_df,
            measures_df=measures_df,
            calc_columns_df=pd.DataFrame(),
        )
        self.assertIn("Table `Sales` (1 rows):", prompt)
        self.assertIn("[Total Revenue]", prompt)
        self.assertIn("Sales.Customer -> Customers.Name", prompt)
        self.assertNotIn("SecretCustomerXYZ", prompt)
        self.assertNotIn("99999", prompt)

    def test_filters_hidden_auto_date_tables_on_load(self) -> None:
        from unittest.mock import MagicMock, patch

        self.assertTrue(is_auto_date_table("LocalDateTable_1234"))
        self.assertTrue(is_auto_date_table("DateTableTemplate_abcd"))
        self.assertFalse(is_auto_date_table("Sales"))

        fake_pbix = MagicMock()
        fake_pbix.tables = [
            "Sales",
            "LocalDateTable_abc",
            "DateTableTemplate_xyz",
        ]
        fake_pbix.get_table.side_effect = lambda name: pd.DataFrame({"Col": [1, 2]})
        fake_pbix.schema = pd.DataFrame(
            [
                {"TableName": "Sales", "ColumnName": "Col", "PandasDataType": "int64"},
                {"TableName": "LocalDateTable_abc", "ColumnName": "Date", "PandasDataType": "datetime64[ns]"},
            ]
        )
        fake_pbix.relationships = pd.DataFrame(
            [
                {
                    "FromTableName": "Sales",
                    "FromColumnName": "Date",
                    "ToTableName": "LocalDateTable_abc",
                    "ToColumnName": "Date",
                    "IsActive": True,
                }
            ]
        )
        fake_pbix.dax_measures = pd.DataFrame()
        fake_pbix.dax_columns = pd.DataFrame()

        with tempfile.TemporaryDirectory() as tmpdir:
            dummy_path = Path(tmpdir) / "demo.pbix"
            dummy_path.write_bytes(b"fake")
            with patch("pbix_loader.PBIXRay", return_value=fake_pbix):
                loaded = load_pbix(dummy_path)

        self.assertEqual(list(loaded.tables.keys()), ["Sales"])
        self.assertNotIn("LocalDateTable_abc", loaded.schema_prompt)
        self.assertNotIn("DateTableTemplate_xyz", loaded.schema_prompt)


class TestSettingsStore(unittest.TestCase):
    def test_save_and_load_env_and_mask(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            env_path = Path(tmpdir) / ".env"
            env_path.write_text("OTHER_VAR=hello\n", encoding="utf-8")
            save_api_key_to_env("AIzaTestSecretCpPQ", env_path=env_path)
            content = env_path.read_text(encoding="utf-8")
            self.assertIn("OTHER_VAR=hello", content)
            self.assertIn("GEMINI_API_KEY=AIzaTestSecretCpPQ", content)
            self.assertEqual(load_api_key(env_path=env_path), "AIzaTestSecretCpPQ")
            save_api_key_to_env("gsk_GroqTest1234", env_path=env_path, provider="groq")
            all_keys = load_all_api_keys(env_path=env_path)
            self.assertEqual(all_keys["gemini"], "AIzaTestSecretCpPQ")
            self.assertEqual(all_keys["groq"], "gsk_GroqTest1234")
            self.assertEqual(mask_api_key("AIzaTestSecretCpPQ"), "...CpPQ")

    def test_save_and_load_preferences(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            pref_path = Path(tmpdir) / ".app_settings.json"
            prefs = AppPreferences(
                provider="groq",
                model_name="openai/gpt-oss-120b",
                privacy_mode="full_summary",
                glossary="Use NetSales",
                last_pbix_path="C:\\data\\sales.pbix",
                on_disk=True,
            )
            save_preferences(prefs, settings_path=pref_path)
            loaded = load_preferences(settings_path=pref_path)
            self.assertEqual(loaded, prefs)


class TestServerSerializationAndEndpoints(unittest.TestCase):
    def test_serialize_dataframe_with_nan_and_timestamp(self) -> None:
        df = pd.DataFrame(
            {
                "Category": ["A", "B"],
                "Total": [np.float64(12.5), np.nan],
            }
        )
        payload = serialize_result(df)
        self.assertIsNotNone(payload)
        self.assertEqual(payload["kind"], "table")
        self.assertIsNotNone(payload["chart"])
        self.assertEqual(payload["chart"]["chart_type"], "bar")
        self.assertEqual(payload["chart"]["x_col"], "Category")
        self.assertEqual(payload["chart"]["y_col"], "Total")
        self.assertEqual(payload["rows"][0], ["A", 12.5])
        self.assertEqual(payload["rows"][1], ["B", None])

    def test_serialize_respects_chart_spec_and_skips_single_row(self) -> None:
        df = pd.DataFrame(
            {
                "Month": ["2026-01", "2026-02"],
                "Revenue": [100.0, 140.0],
                "Region": ["East", "West"],
            }
        )
        spec = ChartSpec(
            chart_type="line",
            x_col="month",
            y_col="revenue",
            series_col="region",
            title="Monthly Revenue",
        )
        payload = serialize_result(df, chart_spec=spec)
        self.assertEqual(payload["chart"]["chart_type"], "line")
        self.assertEqual(payload["chart"]["x_col"], "Month")
        self.assertEqual(payload["chart"]["y_col"], "Revenue")
        self.assertEqual(payload["chart"]["series_col"], "Region")
        self.assertEqual(payload["chart"]["title"], "Monthly Revenue")

        single_row = serialize_result(df.head(1))
        self.assertIsNone(single_row["chart"])

    def test_serialize_decimal_and_numeric_strings_chartable(self) -> None:
        from decimal import Decimal

        df = pd.DataFrame(
            {
                "Opponent": ["Australia", "England"],
                "Runs": [Decimal("1,250".replace(",", "")), Decimal("980")],
                "FormattedAvg": ["52.5", "41.0"],
            }
        )
        payload = serialize_result(df)
        self.assertIsNotNone(payload["chart"])
        self.assertEqual(payload["chart"]["x_col"], "Opponent")
        self.assertEqual(payload["chart"]["y_col"], "Runs")
        self.assertEqual(payload["rows"][0][1], 1250.0)

    def test_serialize_scalar_types(self) -> None:
        self.assertEqual(serialize_result(True), {"kind": "text", "value": "True"})
        self.assertEqual(
            serialize_result(np.int64(42)),
            {"kind": "number", "value": 42, "is_float": False},
        )

    def test_status_endpoint_never_exposes_full_key(self) -> None:
        prev_keys = dict(state.api_keys)
        prev_provider = state.prefs.provider
        try:
            state.prefs.provider = "gemini"
            state.api_keys["gemini"] = "AIzaSuperSecretKey1234"
            client = TestClient(app)
            resp = client.get("/api/status")
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            self.assertTrue(body["has_api_key"])
            self.assertEqual(body["masked_api_key"], "...1234")
            self.assertIn("stale", body)
            self.assertNotIn("AIzaSuperSecretKey1234", resp.text)

            index_resp = client.get("/")
            self.assertEqual(index_resp.status_code, 200)
            self.assertIn("Power BI Chatbot", index_resp.text)
        finally:
            state.api_keys = prev_keys
            state.prefs.provider = prev_provider


class TestChatStoreAndEditFlow(unittest.TestCase):
    def test_chat_store_persistence_switch_edit_and_delete(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store_path = Path(tmpdir) / ".chat_sessions.json"
            store = ChatStore(file_path=store_path)
            first_id = store.active_chat_id

            store.append_turn(
                question="Total runs by year",
                assistant_payload={"answer_text": "Here are the totals.", "python_code": "result = 1"},
                pbix_file="007.pbix",
            )
            store.append_turn(
                question="Show top 5 opponents",
                assistant_payload={"answer_text": "Top 5 opponents.", "python_code": "result = 2"},
                pbix_file="007.pbix",
            )
            self.assertEqual(len(store.get_active_session()["messages"]), 4)

            # Create a second session, then switch back and reload from disk.
            second = store.create_session(pbix_file="007.pbix")
            self.assertNotEqual(second["id"], first_id)
            store.append_turn(
                question="Strike rate overall",
                assistant_payload={"answer_text": "88.5"},
                pbix_file="007.pbix",
            )

            reloaded = ChatStore(file_path=store_path)
            self.assertEqual(len(reloaded.sessions), 2)
            selected = reloaded.select_session(first_id)
            self.assertIsNotNone(selected)
            self.assertEqual(len(selected["messages"]), 4)

            # Simulate editing the 2nd user message (index 2).
            reloaded.truncate_active_from(2)
            self.assertEqual(len(reloaded.get_active_session()["messages"]), 2)
            reloaded.append_turn(
                question="Show top 10 opponents",
                assistant_payload={"answer_text": "Top 10 opponents."},
                pbix_file="007.pbix",
            )
            msgs = reloaded.get_active_session()["messages"]
            self.assertEqual(len(msgs), 4)
            self.assertEqual(msgs[2]["content"], "Show top 10 opponents")

            reloaded.delete_session(first_id)
            self.assertEqual(len(reloaded.sessions), 1)

    def test_chat_edit_endpoint_and_sessions(self) -> None:
        from unittest.mock import patch
        from gemini_analyst import AnalysisResult
        from pbix_loader import LoadedModel

        with tempfile.TemporaryDirectory() as tmpdir:
            prev_store = state.chat_store
            prev_model = state.loaded_model
            prev_keys = dict(state.api_keys)
            prev_provider = state.prefs.provider
            try:
                state.chat_store = ChatStore(file_path=Path(tmpdir) / ".chat_sessions.json")
                state.prefs.provider = "groq"
                state.api_keys["groq"] = "gsk_test"
                state.loaded_model = LoadedModel(
                    file_name="demo.pbix",
                    tables={"Sales": pd.DataFrame({"Region": ["East", "West"], "Rev": [10, 20]})},
                    schema_df=pd.DataFrame(),
                    relationships_df=pd.DataFrame(),
                    measures_df=pd.DataFrame(),
                    calc_columns_df=pd.DataFrame(),
                    schema_prompt="Table Sales",
                )

                client = TestClient(app)
                with patch(
                    "server.ask_question",
                    return_value=AnalysisResult(
                        answer_text="Answer 1",
                        python_code="result = 30",
                        result_data=30,
                    ),
                ):
                    r1 = client.post("/api/chat", json={"question": "First question"})
                    self.assertEqual(r1.status_code, 200)
                    self.assertEqual(r1.json()["user_message_index"], 0)

                with patch(
                    "server.ask_question",
                    return_value=AnalysisResult(
                        answer_text="Edited answer",
                        python_code="result = 20",
                        result_data=20,
                        follow_ups=["Break down by Region", "Compare top categories"],
                    ),
                ):
                    r2 = client.post(
                        "/api/chat",
                        json={"question": "Edited first question", "edit_index": 0},
                    )
                    self.assertEqual(r2.status_code, 200)
                    self.assertEqual(r2.json()["user_message_index"], 0)
                    self.assertEqual(
                        r2.json()["follow_ups"],
                        ["Break down by Region", "Compare top categories"],
                    )

                chats_resp = client.get("/api/chats").json()
                self.assertEqual(len(chats_resp["active_messages"]), 2)
                self.assertEqual(chats_resp["active_messages"][0]["content"], "Edited first question")
                self.assertEqual(
                    chats_resp["active_messages"][1]["follow_ups"],
                    ["Break down by Region", "Compare top categories"],
                )
            finally:
                state.chat_store = prev_store
                state.loaded_model = prev_model
                state.api_keys = prev_keys
                state.prefs.provider = prev_provider


class TestAuthAndCloudMode(unittest.TestCase):
    def test_health_and_password_auth_flow(self) -> None:
        import os
        from unittest.mock import patch

        with patch.dict(os.environ, {"APP_PASSWORD": "team-secret", "CLOUD_MODE": ""}, clear=False):
            client = TestClient(app)
            self.assertEqual(client.get("/api/health").status_code, 200)

            auth_st = client.get("/api/auth/status").json()
            self.assertTrue(auth_st["auth_required"])
            self.assertFalse(auth_st["authenticated"])

            self.assertEqual(client.get("/api/status").status_code, 401)
            self.assertEqual(client.post("/api/auth/login", json={"password": "wrong"}).status_code, 401)

            ok_login = client.post("/api/auth/login", json={"password": "team-secret"})
            self.assertEqual(ok_login.status_code, 200)
            self.assertEqual(client.get("/api/status").status_code, 200)

            client.post("/api/auth/logout")
            self.assertEqual(client.get("/api/status").status_code, 401)

    def test_cloud_mode_blocks_local_paths_shutdown_and_ollama(self) -> None:
        import os
        from unittest.mock import patch

        with patch.dict(os.environ, {"APP_PASSWORD": "", "CLOUD_MODE": "true"}, clear=False):
            client = TestClient(app)
            status = client.get("/api/status").json()
            self.assertTrue(status["cloud_mode"])
            self.assertNotIn("ollama", status["providers"])
            self.assertEqual(client.post("/api/shutdown").status_code, 403)
            self.assertEqual(client.post("/api/restart").status_code, 403)
            self.assertEqual(
                client.post("/api/pbix/load-path", json={"file_path": "C:\\test.pbix"}).status_code,
                403,
            )

    def test_default_provider_prefers_groq_from_env(self) -> None:
        import os
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmpdir:
            missing_prefs = Path(tmpdir) / "missing.json"
            with patch.dict(
                os.environ,
                {"GROQ_API_KEY": "gsk_env_123", "GEMINI_API_KEY": ""},
                clear=False,
            ):
                prefs = load_preferences(settings_path=missing_prefs)
                self.assertEqual(prefs.provider, "groq")
                self.assertEqual(prefs.model_name, "openai/gpt-oss-120b")


class TestUserIsolationAndPbiService(unittest.TestCase):
    def test_per_user_login_isolation_and_logout_wipes_session(self) -> None:
        import os
        from unittest.mock import patch
        from pbix_loader import LoadedModel

        with patch.dict(
            os.environ,
            {"APP_USERS": "kiran:pass1,anita:pass2", "APP_PASSWORD": "", "CLOUD_MODE": "true"},
            clear=False,
        ):
            client_a = TestClient(app)
            client_b = TestClient(app)

            self.assertEqual(
                client_a.post("/api/auth/login", json={"username": "kiran", "password": "wrong"}).status_code,
                401,
            )
            r_a = client_a.post("/api/auth/login", json={"username": "kiran", "password": "pass1"})
            self.assertEqual(r_a.status_code, 200)
            self.assertEqual(r_a.json()["username"], "kiran")

            r_b = client_b.post("/api/auth/login", json={"username": "anita", "password": "pass2"})
            self.assertEqual(r_b.status_code, 200)
            self.assertEqual(r_b.json()["username"], "anita")

            # User A loads a model in their session; User B must remain completely blank.
            with patch(
                "server.load_pbi_service_model",
                return_value=LoadedModel(
                    file_name="SecretModelA",
                    tables={"Sales": pd.DataFrame()},
                    schema_df=pd.DataFrame([{"TableName": "Sales", "ColumnName": "Amt", "PandasDataType": "int64"}]),
                    relationships_df=pd.DataFrame(),
                    measures_df=pd.DataFrame(),
                    calc_columns_df=pd.DataFrame(),
                    schema_prompt="Table Sales",
                    source_type="pbi_service",
                    workspace_id="ws1",
                    dataset_id="ds1",
                    table_names=["Sales"],
                ),
            ):
                conn = client_a.post(
                    "/api/pbi/connect",
                    json={
                        "workspace_id": "ws1",
                        "dataset_id": "ds1",
                        "dataset_name": "SecretModelA",
                        "tenant_id": "t",
                        "client_id": "c",
                        "client_secret": "s",
                    },
                )
                self.assertEqual(conn.status_code, 200)

            st_a = client_a.get("/api/status").json()
            st_b = client_b.get("/api/status").json()
            self.assertIsNotNone(st_a["loaded_model"])
            self.assertEqual(st_a["loaded_model"]["file_name"], "SecretModelA")
            self.assertEqual(st_a["username"], "kiran")
            self.assertIsNone(st_b["loaded_model"])
            self.assertEqual(st_b["username"], "anita")
            self.assertEqual(st_b["chats"][0]["message_count"], 0)

            # Logging out removes User A's session from memory and rejects reuse.
            self.assertEqual(client_a.post("/api/auth/logout").status_code, 200)
            self.assertEqual(client_a.get("/api/status").status_code, 401)

    def test_pbi_service_tmsl_parsing_and_dax_execution(self) -> None:
        from unittest.mock import MagicMock, patch
        from pbi_service import PbiConfig, _parse_tmsl_model_json, execute_dax_query
        from gemini_analyst import ask_dax_question

        model_json = {
            "model": {
                "tables": [
                    {
                        "name": "Sales",
                        "columns": [
                            {"name": "Region", "dataType": "string"},
                            {"name": "Amount", "dataType": "double"},
                        ],
                        "measures": [
                            {"name": "Total Sales", "expression": "SUM(Sales[Amount])", "displayFolder": "Material Health"},
                        ],
                    },
                    {
                        "name": "LocalDateTable_999",
                        "isHidden": True,
                        "columns": [{"name": "Date", "dataType": "dateTime"}],
                    },
                ],
                "relationships": [],
            }
        }
        schema_df, rel_df, measures_df, calc_df, table_names = _parse_tmsl_model_json(model_json)
        self.assertEqual(table_names, ["Sales"])
        self.assertEqual(len(schema_df), 2)
        self.assertEqual(measures_df.iloc[0]["Name"], "Total Sales")
        self.assertEqual(measures_df.iloc[0]["DisplayFolder"], "Material Health")
        from pbi_service import build_dax_schema_prompt
        dax_prompt = build_dax_schema_prompt(table_names, schema_df, rel_df, measures_df, calc_df)
        self.assertIn("Measures [Folder: Material Health]:", dax_prompt)

        fake_dax_resp = MagicMock(
            ok=True,
            json=lambda: {
                "results": [
                    {
                        "tables": [
                            {
                                "rows": [
                                    {"Sales[Region]": "East", "[Total Sales]": 120.0},
                                    {"Sales[Region]": "West", "[Total Sales]": 280.0},
                                ]
                            }
                        ]
                    }
                ]
            },
        )
        cfg = PbiConfig(tenant_id="t", client_id="c", client_secret="s")
        with (
            patch("pbi_service.get_access_token", return_value="tok"),
            patch("pbi_service.requests.post", return_value=fake_dax_resp),
        ):
            df = execute_dax_query(cfg, "ws1", "ds1", "EVALUATE SUMMARIZECOLUMNS(Sales[Region])")
            self.assertIsInstance(df, pd.DataFrame)
            self.assertEqual(list(df.columns), ["Region", "Total Sales"])
            self.assertEqual(float(df["Total Sales"].sum()), 400.0)

        fake_llm_json = (
            '{"needs_code": true, "python_code": "EVALUATE SUMMARIZECOLUMNS(Sales[Region], \\"Total Sales\\", [Total Sales])", '
            '"explanation": "Queried Total Sales by Region.", '
            '"chart": {"chart_type": "bar", "x_col": "Region", "y_col": "Total Sales", "series_col": "", "title": "Sales by Region"}, '
            '"follow_ups": ["Show monthly trend"]}'
        )
        with patch("gemini_analyst._call_openai_compat", return_value=fake_llm_json):
            res = ask_dax_question(
                api_key="gsk_test",
                model_name="openai/gpt-oss-120b",
                question="Show sales by region",
                schema_prompt="Table 'Sales'",
                dax_executor=lambda _: pd.DataFrame({"Region": ["East", "West"], "Total Sales": [120.0, 280.0]}),
                history=[],
                schema_only_privacy=True,
                provider="groq",
            )
        self.assertEqual(res.answer_text, "Queried Total Sales by Region.")
        self.assertIn("EVALUATE", res.python_code)
        self.assertEqual(res.chart.chart_type, "bar")

    def test_large_dax_schema_fits_groq_token_budget(self) -> None:
        from gemini_analyst import _fit_schema_prompt
        from pbi_service import build_dax_schema_prompt

        tables = [f"DimTable_{i}" for i in range(60)] + ["FactRevenue"]
        schema_rows = []
        measure_rows = []
        for t in tables:
            for c in range(25):
                schema_rows.append(
                    {"TableName": t, "ColumnName": f"Col_{c}", "PandasDataType": "string", "IsHidden": False}
                )
            schema_rows.append(
                {"TableName": t, "ColumnName": "HiddenKey", "PandasDataType": "int64", "IsHidden": True}
            )
        for m in range(50):
            measure_rows.append(
                {
                    "TableName": "FactRevenue",
                    "Name": f"Revenue Metric {m}",
                    "Expression": "CALCULATE(SUM(FactRevenue[Col_0]), ALL(DimTable_1)) " * 8,
                }
            )

        prompt = build_dax_schema_prompt(
            table_names=tables,
            schema_df=pd.DataFrame(schema_rows),
            relationships_df=pd.DataFrame(),
            measures_df=pd.DataFrame(measure_rows),
            calc_columns_df=pd.DataFrame(),
        )
        self.assertNotIn("HiddenKey", prompt)
        fitted = _fit_schema_prompt(prompt, "What is Revenue Metric 1 by Col_0 in FactRevenue?", max_chars=14000)
        self.assertLessEqual(len(fitted), 14000)
        self.assertIn("FactRevenue", fitted)

    def test_filter_active_models_and_automatic_fallback(self) -> None:
        from unittest.mock import patch
        from gemini_analyst import _MODEL_COOLDOWN, ask_question, filter_active_models

        _MODEL_COOLDOWN.clear()
        gemini_filtered = filter_active_models(
            "gemini",
            [
                "gemini-2.5-flash",
                "gemini-4-neon",
                "gemini-2.5-flash-image",
                "gemini-nano-banana-3",
                "gemini-2.5-flash-lite",
            ],
        )
        self.assertEqual(gemini_filtered, ["gemini-2.5-flash", "gemini-2.5-flash-lite"])

        groq_filtered = filter_active_models(
            "groq",
            ["openai/gpt-oss-120b", "whisper-large-v3", "meta-llama/llama-guard-4-12b", "qwen/qwen3.8-27b"],
        )
        self.assertEqual(groq_filtered, ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"])

        calls = []

        def fake_generate_plan(**kwargs):
            calls.append((kwargs["provider"], kwargs["model_name"]))
            if kwargs["provider"] == "groq" and kwargs["model_name"] == "openai/gpt-oss-120b":
                raise RuntimeError("HTTP 429: Rate limit reached")
            if kwargs["provider"] == "groq":
                raise RuntimeError("HTTP 413: Request too large")
            from gemini_analyst import QueryPlan
            return QueryPlan(
                needs_code=False,
                python_code="",
                explanation="Fallback worked via Gemini.",
                follow_ups=[],
            )

        with patch("gemini_analyst._generate_plan", side_effect=fake_generate_plan):
            res = ask_question(
                api_key="gsk_test",
                model_name="openai/gpt-oss-120b",
                question="What tables exist?",
                schema_prompt="Table Sales",
                tables={"Sales": pd.DataFrame({"A": [1]})},
                history=[],
                schema_only_privacy=True,
                provider="groq",
                fallback_providers={
                    "groq": ("gsk_test", ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"]),
                    "gemini": ("AIza_backup", ["gemini-2.5-flash"]),
                },
            )
        _MODEL_COOLDOWN.clear()
        self.assertEqual(res.answer_text, "Fallback worked via Gemini.")
        self.assertEqual(res.used_provider, "gemini")
        self.assertEqual(res.used_model, "gemini-2.5-flash")
        self.assertIn("Auto-switched", res.fallback_note)
        self.assertGreaterEqual(len(calls), 3)

    def test_output_instructions_included_in_planner_and_summary(self) -> None:
        import os
        from unittest.mock import patch
        from gemini_analyst import _build_planner_system_prompt, _generate_summary

        with patch.dict(os.environ, {"CUSTOM_INSTRUCTIONS": "Use INR currency."}, clear=False):
            planner_prompt = _build_planner_system_prompt(
                "Table Sales",
                glossary="Keep answers to 3 bullets.",
                include_json_schema=True,
                planner_mode="dax",
            )
            self.assertIn("Write in plain, natural human language.", planner_prompt)
            self.assertIn("Avoid buzzwords, corporate jargon, filler phrases, and em dashes.", planner_prompt)
            self.assertIn("Start with the direct answer in the first sentence.", planner_prompt)
            self.assertIn("Keep the written answer brief when a table or chart already shows the details.", planner_prompt)
            self.assertIn("Use INR currency.", planner_prompt)
            self.assertIn("Keep answers to 3 bullets.", planner_prompt)

            captured = {}

            def fake_compat(**kwargs):
                captured.update(kwargs)
                return "Clean summary."

            with patch("gemini_analyst._call_openai_compat", side_effect=fake_compat):
                out = _generate_summary(
                    provider="groq",
                    api_key="gsk_test",
                    model_name="openai/gpt-oss-120b",
                    question="Total sales?",
                    result_data=pd.DataFrame({"Sales": [100]}),
                    glossary="Keep answers to 3 bullets.",
                )
            self.assertEqual(out, "Clean summary.")
            self.assertIn("Write in plain, natural human language.", captured["system_prompt"])
            self.assertIn("Use INR currency.", captured["user_prompt"])
            self.assertIn("Keep answers to 3 bullets.", captured["user_prompt"])

    def test_data_dictionary_generation_source_mapping_and_cache(self) -> None:
        import io
        from unittest.mock import patch
        from openpyxl import load_workbook
        from data_dictionary import generate_data_dictionary
        from pbi_service import _parse_tmsl_model_json, extract_tables_meta_from_tmsl
        from pbix_loader import LoadedModel

        model_json = {
            "model": {
                "tables": [
                    {
                        "name": "00 Measures",
                        "columns": [{"name": "Dummy", "dataType": "int64", "isHidden": True}],
                        "measures": [
                            {
                                "name": "Total Qty",
                                "expression": "SUM(Inventory[Qty On Hand])",
                                "displayFolder": "KPIs",
                                "isHidden": False,
                            }
                        ],
                    },
                    {
                        "name": "Inventory",
                        "partitions": [
                            {
                                "mode": "import",
                                "source": {
                                    "expression": (
                                        'let Source = Sql.Database("srv", "db"), '
                                        'Tbl = Source{[Schema="dbo",Item="FACT_INVENTORY"]}[Data], '
                                        'R1 = Table.RenameColumns(Tbl, {{"QTY_ON_HAND", "Qty Temp"}}), '
                                        'R2 = Table.RenameColumns(R1, {{"Qty Temp", "Qty On Hand"}}) '
                                        "in R2"
                                    )
                                },
                            }
                        ],
                        "columns": [
                            {"name": "Qty On Hand", "sourceColumn": "Qty On Hand", "dataType": "int64"},
                            {"name": "InternalKey", "sourceColumn": "INT_KEY", "dataType": "int64", "isHidden": True},
                        ],
                    },
                ],
                "relationships": [],
            }
        }
        schema_df, rel_df, measures_df, calc_df, table_names = _parse_tmsl_model_json(model_json)
        tables_meta_df = extract_tables_meta_from_tmsl(model_json)

        inv_col = schema_df[schema_df["ColumnName"] == "Qty On Hand"].iloc[0]
        self.assertEqual(inv_col["Source Table"], "FACT_INVENTORY")
        self.assertEqual(inv_col["Source Column"], "QTY_ON_HAND")
        inv_tbl = tables_meta_df[tables_meta_df["Name"] == "Inventory"].iloc[0]
        self.assertEqual(inv_tbl["Expression"], "")

        loaded = LoadedModel(
            file_name="Inventory Insight",
            tables={t: pd.DataFrame() for t in table_names},
            schema_df=schema_df,
            relationships_df=rel_df,
            measures_df=measures_df,
            calc_columns_df=calc_df,
            schema_prompt="Table Inventory",
            source_type="pbi_service",
            workspace_id="ws1",
            workspace_name="EV",
            dataset_id="ds1",
            table_names=table_names,
            tables_meta_df=tables_meta_df,
        )

        cache_store = {}

        def fake_llm_batch(items, prompt_template, candidates):
            out = {}
            for item in items:
                out[item["name"]] = f"Plain description for {item['name']}."
            return out

        with patch("data_dictionary.call_llm_with_auto_split", side_effect=fake_llm_batch) as mock_llm:
            fname, xlsx_bytes, stats = generate_data_dictionary(
                model=loaded,
                primary_provider="groq",
                primary_key="gsk_test",
                primary_model="openai/gpt-oss-120b",
                cache_store=cache_store,
            )
            self.assertEqual(mock_llm.call_count, 2)

            wb = load_workbook(io.BytesIO(xlsx_bytes))
            self.assertEqual(wb.sheetnames, ["Model Summary", "Tables", "Columns", "Measures", "Relationships"])
            self.assertEqual(stats["measure_table"], "00 Measures")
            self.assertEqual(stats["tables"], 1)  # 00 Measures excluded
            self.assertEqual(stats["columns"], 1)  # Hidden InternalKey excluded
            self.assertEqual(stats["measures"], 1)
            self.assertIn("duration_seconds", stats)
            self.assertTrue(str(stats["duration_label"]).endswith("s"))
            self.assertTrue(fname.startswith("Data_Dictionary_EV_Inventory_Insight_"))

            # Re-run with cache: 0 AI calls!
            _, _, stats2 = generate_data_dictionary(
                model=loaded,
                primary_provider="groq",
                primary_key="gsk_test",
                primary_model="openai/gpt-oss-120b",
                cache_store=cache_store,
            )
            self.assertEqual(mock_llm.call_count, 2)
            self.assertEqual(stats2["columns_reused"], 1)
            self.assertEqual(stats2["measures_reused"], 1)
            self.assertEqual(stats2["columns_ai"], 0)
            self.assertEqual(stats2["measures_ai"], 0)

    def test_chat_dictionary_trigger_and_download_endpoints(self) -> None:
        import os
        import time
        from unittest.mock import patch
        from pbix_loader import LoadedModel

        with patch.dict(os.environ, {"APP_PASSWORD": "", "APP_USERS": "", "CLOUD_MODE": ""}, clear=False):
            prev_model = state.loaded_model
            prev_keys = dict(state.api_keys)
            prev_provider = state.prefs.provider
            try:
                state.prefs.provider = "groq"
                state.api_keys["groq"] = "gsk_test"
                state.loaded_model = LoadedModel(
                    file_name="demo.pbix",
                    tables={"Sales": pd.DataFrame({"Amount": [10, 20]})},
                    schema_df=pd.DataFrame(
                        [{"TableName": "Sales", "ColumnName": "Amount", "PandasDataType": "int64", "IsHidden": False}]
                    ),
                    relationships_df=pd.DataFrame(),
                    measures_df=pd.DataFrame(
                        [{"TableName": "Sales", "Name": "Total", "Expression": "SUM(Sales[Amount])", "IsHidden": False}]
                    ),
                    calc_columns_df=pd.DataFrame(),
                    schema_prompt="Table Sales",
                )

                client = TestClient(app)
                with patch(
                    "data_dictionary.call_llm_with_auto_split",
                    side_effect=lambda items, *_: {i["name"]: f"Desc for {i['name']}" for i in items},
                ):
                    r = client.post("/api/chat", json={"question": "generate data dictionary"})
                    self.assertEqual(r.status_code, 200)
                    job_id = r.json()["dictionary_job_id"]
                    self.assertTrue(job_id)

                    st = {}
                    for _ in range(25):
                        st = client.get(f"/api/dictionary/status/{job_id}").json()
                        if st["status"] in {"done", "error"}:
                            break
                        time.sleep(0.05)
                    self.assertEqual(st["status"], "done")
                    dl = client.get(st["download_url"])
                    self.assertEqual(dl.status_code, 200)
                    self.assertIn("spreadsheetml.sheet", dl.headers["content-type"])
                    self.assertGreater(len(dl.content), 1000)
            finally:
                state.loaded_model = prev_model
                state.api_keys = prev_keys
                state.prefs.provider = prev_provider

    def test_onelake_lakehouse_cache_load_and_versioned_upload(self) -> None:
        from unittest.mock import patch
        from data_dictionary import generate_data_dictionary, get_versioned_output_info
        from pbi_service import PbiConfig
        from pbix_loader import LoadedModel

        prev_f, out_f, ver = get_versioned_output_info(
            "EV",
            "Inventory_Insight",
            ["Data_Dictionary_EV_Inventory_Insight_2026-12-25_v1.xlsx"],
            generated_date="2026-12-25",
        )
        self.assertEqual(prev_f, "Data_Dictionary_EV_Inventory_Insight_2026-12-25_v1.xlsx")
        self.assertEqual(out_f, "Data_Dictionary_EV_Inventory_Insight_2026-12-25_v2.xlsx")
        self.assertEqual(ver, "v2")

        loaded = LoadedModel(
            file_name="Inventory Insight",
            tables={"Inventory": pd.DataFrame()},
            schema_df=pd.DataFrame(
                [
                    {
                        "TableName": "Inventory",
                        "ColumnName": "Stock",
                        "Source Column": "STOCK_QTY",
                        "PandasDataType": "int64",
                        "IsHidden": False,
                    }
                ]
            ),
            relationships_df=pd.DataFrame(),
            measures_df=pd.DataFrame(
                [
                    {
                        "TableName": "00 Measures",
                        "Name": "Total Stock",
                        "Expression": "SUM(Inventory[Stock])",
                        "IsHidden": False,
                    }
                ]
            ),
            calc_columns_df=pd.DataFrame(),
            schema_prompt="Table Inventory",
            source_type="pbi_service",
            workspace_id="ws-guid-1",
            workspace_name="EV",
            dataset_id="ds-guid-1",
            pbi_config=PbiConfig(tenant_id="t", client_id="c", client_secret="s"),
            table_names=["Inventory", "00 Measures"],
        )

        lakehouse_files = {}

        def fake_list(_cfg, _ws, _lh):
            return list(lakehouse_files.keys())

        def fake_download(_cfg, _ws, _lh, fname):
            return lakehouse_files[fname]

        def fake_upload(_cfg, _ws, _lh, fname, data):
            lakehouse_files[fname] = data

        with (
            patch("data_dictionary.resolve_lakehouse_location", return_value=("doc-ws-1", "DocsWS", "lh-guid-1")),
            patch("data_dictionary.list_lakehouse_files", side_effect=fake_list),
            patch("data_dictionary.download_lakehouse_file", side_effect=fake_download),
            patch("data_dictionary.upload_lakehouse_file", side_effect=fake_upload),
            patch(
                "data_dictionary.call_llm_with_auto_split",
                side_effect=lambda items, *_: {i["name"]: f"Cached AI desc for {i['name']}." for i in items},
            ) as mock_llm,
        ):
            # Run 1: empty Lakehouse -> generates v1 and saves to OneLake
            fname1, _, stats1 = generate_data_dictionary(
                model=loaded,
                primary_provider="groq",
                primary_key="gsk_test",
                primary_model="openai/gpt-oss-120b",
                cache_store={},
            )
            self.assertTrue(fname1.endswith("_v1.xlsx"))
            self.assertEqual(stats1["lakehouse_path"], f"DocsWS/Documentation_Lakehouse/Files/{fname1}")
            self.assertEqual(mock_llm.call_count, 2)

            # Run 2: fresh empty in-memory cache_store (simulating restart/logout) -> reads v1 from OneLake, 0 AI calls!
            fname2, _, stats2 = generate_data_dictionary(
                model=loaded,
                primary_provider="groq",
                primary_key="gsk_test",
                primary_model="openai/gpt-oss-120b",
                cache_store={},
            )
            self.assertTrue(fname2.endswith("_v2.xlsx"))
            self.assertEqual(stats2["lakehouse_path"], f"DocsWS/Documentation_Lakehouse/Files/{fname2}")
            self.assertEqual(mock_llm.call_count, 2)
            self.assertEqual(stats2["columns_reused"], 1)
            self.assertEqual(stats2["measures_reused"], 1)
            self.assertEqual(stats2["columns_ai"], 0)
            self.assertEqual(stats2["measures_ai"], 0)

    def test_chat_dictionary_selected_folder_filter(self) -> None:
        from unittest.mock import patch
        from data_dictionary import generate_data_dictionary
        from pbix_loader import LoadedModel
        from server import _parse_dictionary_scope

        loaded = LoadedModel(
            file_name="Inventory",
            tables={"Sales": pd.DataFrame({"Amount": [10]})},
            schema_df=pd.DataFrame(
                [{"TableName": "Sales", "ColumnName": "Amount", "PandasDataType": "int64", "IsHidden": False}]
            ),
            relationships_df=pd.DataFrame(),
            measures_df=pd.DataFrame(
                [
                    {"TableName": "00 Measures", "Name": "Critical Count", "DisplayFolder": "Material Health", "Expression": "1", "IsHidden": False},
                    {"TableName": "00 Measures", "Name": "Sub Health", "DisplayFolder": "Material Health\\Risk", "Expression": "2", "IsHidden": False},
                    {"TableName": "00 Measures", "Name": "Total Cost", "DisplayFolder": "Finance", "Expression": "3", "IsHidden": False},
                ]
            ),
            calc_columns_df=pd.DataFrame(),
            schema_prompt="Table Sales",
        )

        tbl_ov, f_ov, data_tbls = _parse_dictionary_scope("Generate data dictionary for folder Material Health", loaded)
        self.assertIsNone(tbl_ov)
        self.assertEqual(f_ov, ["Material Health"])
        self.assertIsNone(data_tbls)

        tbl_ov2, f_ov2, data_tbls2 = _parse_dictionary_scope("Create data dictionary for Material Health, Finance folders", loaded)
        self.assertEqual(set(f_ov2 or []), {"Material Health", "Finance"})
        self.assertIsNone(data_tbls2)

        with patch(
            "data_dictionary.call_llm_with_auto_split",
            side_effect=lambda items, *_: {i["name"]: f"Desc {i['name']}" for i in items},
        ):
            _, _, stats = generate_data_dictionary(
                model=loaded,
                primary_provider="groq",
                primary_key="gsk_test",
                primary_model="openai/gpt-oss-120b",
                cache_store={},
                measure_table_override=tbl_ov,
                display_folders_override=f_ov,
            )
        # Includes "Material Health" and subfolder "Material Health\Risk", excludes "Finance",
        # and skips unrelated tables/columns/relationships for a folder-only request.
        self.assertEqual(stats["measures"], 2)
        self.assertEqual(stats["tables"], 0)
        self.assertEqual(stats["columns"], 0)
        self.assertEqual(stats["relationships"], 0)

    def test_chat_dictionary_selected_table_filter(self) -> None:
        from unittest.mock import patch
        from data_dictionary import generate_data_dictionary
        from pbix_loader import LoadedModel
        from server import _parse_dictionary_scope

        loaded = LoadedModel(
            file_name="Inventory",
            tables={
                "Fact_Sales": pd.DataFrame({"Amount": [10]}),
                "Dim_Product": pd.DataFrame({"ProductKey": [1]}),
                "Dim_Store": pd.DataFrame({"StoreKey": [2]}),
            },
            table_names=["Fact_Sales", "Dim_Product", "Dim_Store", "00 Measures"],
            tables_meta_df=pd.DataFrame(
                [
                    {"Name": "Fact_Sales"},
                    {"Name": "Dim_Product"},
                    {"Name": "Dim_Store"},
                    {"Name": "00 Measures"},
                ]
            ),
            schema_df=pd.DataFrame(
                [
                    {"TableName": "Fact_Sales", "ColumnName": "Amount", "PandasDataType": "int64", "IsHidden": False},
                    {"TableName": "Dim_Product", "ColumnName": "ProductKey", "PandasDataType": "int64", "IsHidden": False},
                    {"TableName": "Dim_Store", "ColumnName": "StoreKey", "PandasDataType": "int64", "IsHidden": False},
                ]
            ),
            relationships_df=pd.DataFrame(
                [
                    {"FromTableName": "Fact_Sales", "FromColumnName": "ProductKey", "ToTableName": "Dim_Product", "ToColumnName": "ProductKey"},
                    {"FromTableName": "Fact_Sales", "FromColumnName": "StoreKey", "ToTableName": "Dim_Store", "ToColumnName": "StoreKey"},
                ]
            ),
            measures_df=pd.DataFrame(
                [
                    {"TableName": "00 Measures", "Name": "Total Sales", "DisplayFolder": "Sales", "Expression": "1", "IsHidden": False},
                ]
            ),
            calc_columns_df=pd.DataFrame(),
            schema_prompt="Tables Fact_Sales, Dim_Product, Dim_Store",
        )

        m_tbl, f_ov, t_ov = _parse_dictionary_scope("Generate data dictionary for table Fact_Sales", loaded)
        self.assertIsNone(m_tbl)
        self.assertIsNone(f_ov)
        self.assertEqual(t_ov, ["Fact_Sales"])

        m_tbl2, f_ov2, t_ov2 = _parse_dictionary_scope("Create data dictionary for tables Fact_Sales, Dim_Product", loaded)
        self.assertIsNone(m_tbl2)
        self.assertIsNone(f_ov2)
        self.assertEqual(set(t_ov2 or []), {"Fact_Sales", "Dim_Product"})

        with patch(
            "data_dictionary.call_llm_with_auto_split",
            side_effect=lambda items, *_: {i["name"]: f"Desc {i['name']}" for i in items},
        ):
            _, _, stats_one = generate_data_dictionary(
                model=loaded,
                primary_provider="groq",
                primary_key="gsk_test",
                primary_model="openai/gpt-oss-120b",
                cache_store={},
                column_tables_override=t_ov,
            )
            _, _, stats_two = generate_data_dictionary(
                model=loaded,
                primary_provider="groq",
                primary_key="gsk_test",
                primary_model="openai/gpt-oss-120b",
                cache_store={},
                column_tables_override=t_ov2,
            )

        self.assertEqual(stats_one["tables"], 1)
        self.assertEqual(stats_one["columns"], 1)
        self.assertEqual(stats_one["relationships"], 2)
        self.assertEqual(stats_one["measures"], 0)

        self.assertEqual(stats_two["tables"], 2)
        self.assertEqual(stats_two["columns"], 2)
        self.assertEqual(stats_two["relationships"], 2)
        self.assertEqual(stats_two["measures"], 0)

        # Combined table + folder request keeps both scopes.
        with patch(
            "data_dictionary.call_llm_with_auto_split",
            side_effect=lambda items, *_: {i["name"]: f"Desc {i['name']}" for i in items},
        ):
            _, _, stats_both = generate_data_dictionary(
                model=loaded,
                primary_provider="groq",
                primary_key="gsk_test",
                primary_model="openai/gpt-oss-120b",
                cache_store={},
                column_tables_override=["Fact_Sales"],
                display_folders_override=["Sales"],
            )
        self.assertEqual(stats_both["tables"], 1)
        self.assertEqual(stats_both["columns"], 1)
        self.assertEqual(stats_both["measures"], 1)

    def test_partial_multi_table_scope_and_multi_file_cache_merge(self) -> None:
        from unittest.mock import patch
        from data_dictionary import generate_data_dictionary
        from pbix_loader import LoadedModel
        from server import _parse_dictionary_scope

        loaded = LoadedModel(
            file_name="Inventory",
            source_type="pbi_service",
            workspace_id="ws-1",
            workspace_name="EV",
            dataset_id="ds-1",
            pbi_config={"tenant_id": "t", "client_id": "c", "client_secret": "s"},
            tables={
                "04 Inventory Balance": pd.DataFrame({"BalanceQty": [10]}),
                "Batch": pd.DataFrame({"BatchCode": ["B1"]}),
            },
            table_names=["04 Inventory Balance", "Batch", "00 Measures"],
            tables_meta_df=pd.DataFrame(
                [
                    {"Name": "04 Inventory Balance"},
                    {"Name": "Batch"},
                    {"Name": "00 Measures"},
                ]
            ),
            schema_df=pd.DataFrame(
                [
                    {"TableName": "04 Inventory Balance", "ColumnName": "BalanceQty", "PandasDataType": "int64", "IsHidden": False},
                    {"TableName": "Batch", "ColumnName": "BatchCode", "PandasDataType": "str", "IsHidden": False},
                ]
            ),
            relationships_df=pd.DataFrame(),
            measures_df=pd.DataFrame(
                [{"TableName": "00 Measures", "Name": "Total Qty", "DisplayFolder": "Qty", "Expression": "1", "IsHidden": False}]
            ),
            calc_columns_df=pd.DataFrame(),
            schema_prompt="Tables 04 Inventory Balance, Batch",
        )

        # Partial name "balance" + exact name "batch" must resolve BOTH tables!
        m_tbl, f_ov, t_ov = _parse_dictionary_scope("Generate data dictionary for balance and batch", loaded)
        self.assertIsNone(m_tbl)
        self.assertIsNone(f_ov)
        self.assertEqual(set(t_ov or []), {"04 Inventory Balance", "Batch"})

        # Also check explicit "for table X and table Y".
        _, _, t_ov_exp = _parse_dictionary_scope("Generate data dictionary for table balance and table batch", loaded)
        self.assertEqual(set(t_ov_exp or []), {"04 Inventory Balance", "Batch"})

        fake_lh: dict = {}

        def fake_list(_cfg, _ws, _lh):
            return list(fake_lh.keys())

        def fake_download(_cfg, _ws, _lh, fname):
            return fake_lh[fname]

        def fake_upload(_cfg, _ws, _lh, fname, data):
            fake_lh[fname] = data

        with (
            patch("data_dictionary.resolve_lakehouse_location", return_value=("doc-ws", "DocsWS", "lh-1")),
            patch("data_dictionary.list_lakehouse_files", side_effect=fake_list),
            patch("data_dictionary.download_lakehouse_file", side_effect=fake_download),
            patch("data_dictionary.upload_lakehouse_file", side_effect=fake_upload),
            patch(
                "data_dictionary.call_llm_with_auto_split",
                side_effect=lambda items, *_: {i["name"]: f"AI desc {i['name']}" for i in items},
            ) as mock_llm,
        ):
            # v1: Balance only
            _, _, s1 = generate_data_dictionary(
                model=loaded,
                primary_provider="groq",
                primary_key="gsk_test",
                primary_model="openai/gpt-oss-120b",
                cache_store={},
                column_tables_override=["04 Inventory Balance"],
            )
            self.assertEqual(s1["tables"], 1)
            self.assertEqual(s1["columns_ai"], 1)

            # v2: Batch only (fresh empty cache_store simulates new session)
            _, _, s2 = generate_data_dictionary(
                model=loaded,
                primary_provider="groq",
                primary_key="gsk_test",
                primary_model="openai/gpt-oss-120b",
                cache_store={},
                column_tables_override=["Batch"],
            )
            self.assertEqual(s2["tables"], 1)
            self.assertEqual(s2["columns_ai"], 1)
            self.assertEqual(mock_llm.call_count, 2)

            # v3: BOTH Balance and Batch -> merges v2 AND v1 from OneLake, 0 new AI calls!
            _, _, s3 = generate_data_dictionary(
                model=loaded,
                primary_provider="groq",
                primary_key="gsk_test",
                primary_model="openai/gpt-oss-120b",
                cache_store={},
                column_tables_override=t_ov,
            )
            self.assertEqual(s3["tables"], 2)
            self.assertEqual(s3["columns"], 2)
            self.assertEqual(s3["columns_reused"], 2)
            self.assertEqual(s3["columns_ai"], 0)
            self.assertEqual(mock_llm.call_count, 2)

    def test_notebook_parity_rules(self) -> None:
        import io
        from unittest.mock import patch
        import data_dictionary as dd
        from pbix_loader import LoadedModel

        # Rule 6 & 7 constants
        self.assertEqual(dd.AI_BATCH_SIZE, 6)
        self.assertEqual(dd.MAX_BATCH_INPUT_TOKENS, 2500)
        self.assertEqual(dd.DEFAULT_COOLDOWN_SECONDS, 60)
        self.assertEqual(dd.MAX_SINGLE_WAIT_SECONDS, 180)
        self.assertEqual(dd.parse_retry_after_seconds({"Retry-After": "2"}), 5.0)
        self.assertEqual(dd.parse_retry_after_seconds({"retry-after": "15"}), 15.0)
        self.assertEqual(dd.parse_retry_after_seconds({}), 60.0)

        # Rule 1: filter_system_objects removes system dates, private/variation tables, RowNumber columns
        t_df = pd.DataFrame(
            [
                {"Name": "Sales", "IsPrivate": False, "ShowAsVariationOnly": False},
                {"Name": "HiddenPriv", "IsPrivate": True, "ShowAsVariationOnly": False},
                {"Name": "VarTbl", "IsPrivate": False, "ShowAsVariationOnly": True},
                {"Name": "LocalDateTable_123", "IsPrivate": False, "ShowAsVariationOnly": False},
                {"Name": "DateTableTemplate_1", "IsPrivate": False, "ShowAsVariationOnly": False},
            ]
        )
        c_df = pd.DataFrame(
            [
                {"Table": "Sales", "Name": "Amount", "Type": "Data"},
                {"Table": "Sales", "Name": "RowNumber-2662979B", "Type": "Data"},
                {"Table": "Sales", "Name": "InternalRN", "Type": "RowNumber"},
                {"Table": "HiddenPriv", "Name": "X", "Type": "Data"},
                {"Table": "LocalDateTable_123", "Name": "Date", "Type": "Data"},
            ]
        )
        r_df = pd.DataFrame(
            [
                {"FromTable": "Sales", "ToTable": "Sales"},
                {"FromTable": "Sales", "ToTable": "LocalDateTable_123"},
                {"FromTable": "HiddenPriv", "ToTable": "Sales"},
            ]
        )
        ft, fc, fr = dd.filter_system_objects(t_df, c_df, r_df)
        self.assertEqual(list(ft["Name"]), ["Sales"])
        self.assertEqual(list(fc["Name"]), ["Amount"])
        self.assertEqual(len(fr), 1)

        # Rule 7: 401/403 disables provider, 400/404 disables only that model, 413 raises PayloadTooLargeError
        calls = []

        def fake_call(prov, _key, model, _prompt):
            calls.append((prov, model))
            if prov == "groq" and model == "bad-auth":
                raise dd._LLMHTTPError(403, "forbidden")
            if prov == "gemini" and model == "missing-model":
                raise dd._LLMHTTPError(404, "not found")
            return {"Total Sales": "Calculated by summing sales."}

        with patch("data_dictionary._call_single_llm_json", side_effect=fake_call):
            out = dd.invoke_llm_with_fallback(
                "prompt",
                [("groq", "k1", "bad-auth"), ("groq", "k1", "skipped-after-403"), ("gemini", "k2", "missing-model"), ("gemini", "k2", "ok-model")],
            )
        self.assertEqual(out, {"Total Sales": "Calculated by summing sales."})
        self.assertEqual(calls, [("groq", "bad-auth"), ("gemini", "missing-model"), ("gemini", "ok-model")])

        with patch("data_dictionary._call_single_llm_json", side_effect=dd._LLMHTTPError(413, "too large")):
            with self.assertRaises(dd.PayloadTooLargeError):
                dd.invoke_llm_with_fallback("prompt", [("groq", "k1", "m1")])

        with patch("data_dictionary._call_single_llm_json", side_effect=dd._LLMHTTPError(429, "limit", {"Retry-After": "999"})):
            with self.assertRaisesRegex(RuntimeError, "MAX_SINGLE_WAIT_SECONDS"):
                dd.invoke_llm_with_fallback("prompt", [("groq", "k1", "m1")])

        # Rule 8: 5 sheets, exact column order, and notebook summary metric names
        loaded = LoadedModel(
            file_name="SalesModel",
            tables={"Sales": pd.DataFrame({"Amount": [10]})},
            schema_df=pd.DataFrame([{"TableName": "Sales", "ColumnName": "Amount", "PandasDataType": "int64", "IsHidden": False}]),
            relationships_df=pd.DataFrame(),
            measures_df=pd.DataFrame([{"TableName": "00 Measures", "Name": "Total Sales", "DisplayFolder": "KPIs", "Expression": "SUM(Sales[Amount])", "IsHidden": False}]),
            calc_columns_df=pd.DataFrame(),
            schema_prompt="Table Sales",
        )
        with patch("data_dictionary.call_llm_with_auto_split", side_effect=lambda items, *_: {i["name"]: f"Desc {i['name']}" for i in items}):
            fname, xlsx_bytes, _ = dd.generate_data_dictionary(
                model=loaded,
                primary_provider="groq",
                primary_key="gsk_test",
                primary_model="openai/gpt-oss-20b",
                cache_store={},
            )
        self.assertTrue(fname.startswith("Data_Dictionary_Local_PBIX_SalesModel_"))
        xl_buf = io.BytesIO(xlsx_bytes)
        xl = pd.ExcelFile(xl_buf)
        self.assertEqual(xl.sheet_names, ["Model Summary", "Tables", "Columns", "Measures", "Relationships"])
        summary_df = pd.read_excel(io.BytesIO(xlsx_bytes), sheet_name="Model Summary")
        metrics = set(summary_df["Metric"].astype(str).tolist())
        self.assertIn("Columns Reused From Previous Version", metrics)
        self.assertIn("Measures Reused From Previous Version", metrics)
        self.assertEqual(list(pd.read_excel(io.BytesIO(xlsx_bytes), sheet_name="Tables").columns), dd.TABLE_KEEP_COLS)
        self.assertEqual(list(pd.read_excel(io.BytesIO(xlsx_bytes), sheet_name="Columns").columns), dd.COLUMN_KEEP_COLS)
        self.assertEqual(list(pd.read_excel(io.BytesIO(xlsx_bytes), sheet_name="Measures").columns), dd.MEASURE_KEEP_COLS)
        self.assertEqual(list(pd.read_excel(io.BytesIO(xlsx_bytes), sheet_name="Relationships").columns), dd.RELATIONSHIP_KEEP_COLS)

    def test_retry_after_header_and_progress_logs(self) -> None:
        import json
        from unittest.mock import MagicMock, patch
        import data_dictionary as dd

        resp_429 = MagicMock()
        resp_429.status_code = 429
        resp_429.headers = {"Retry-After": "7"}
        resp_429.text = "rate limit exceeded"

        resp_200 = MagicMock()
        resp_200.status_code = 200
        resp_200.headers = {}
        resp_200.text = json.dumps({"choices": [{"message": {"content": '{"Total Sales": "Sum of sales."}'}}]})

        logs = []
        sleeps = []
        clock = [1000.0]

        def fake_time():
            return clock[0]

        def fake_sleep(sec):
            sleeps.append(sec)
            clock[0] += sec

        with (
            patch("data_dictionary.requests.post", side_effect=[resp_429, resp_200]) as mock_post,
            patch("data_dictionary.time.time", side_effect=fake_time),
            patch("data_dictionary.time.sleep", side_effect=fake_sleep),
        ):
            res = dd.invoke_llm_with_fallback(
                "prompt",
                [("groq", "k1", "openai/gpt-oss-20b")],
                progress_cb=logs.append,
            )

        self.assertEqual(res, {"Total Sales": "Sum of sales."})
        self.assertEqual(mock_post.call_count, 2)
        self.assertTrue(any("Cooling down 7s" in line for line in logs))
        self.assertTrue(any("Sleeping" in line for line in logs))
        self.assertEqual(len(sleeps), 1)
        # Should sleep ~8s (7s Retry-After + 1s buffer), not the 60s default.
        self.assertLess(sleeps[0], 15.0)
        self.assertGreaterEqual(sleeps[0], 6.0)


if __name__ == "__main__":
    unittest.main()
