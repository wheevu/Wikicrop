"""Unit and API tests for WikiCrop GraphRAG assistant service (Step 6 / R4)."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

ASSISTANT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ASSISTANT_DIR))

from app import AskRequest, app, run_ask_pipeline  # noqa: E402
from composer import validate_llm_order  # noqa: E402
from cypher_planner import REFUSAL_TAXONOMY, SPECIES_ROW_LIMIT, evaluate_numeric_filter  # noqa: E402
from entity_linker import EntityLinker  # noqa: E402


def _cid(seed: str) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def _sample_claims() -> list[dict]:
    return [
        {
            "claim_id": _cid("c1"),
            "snapshot_id": _cid("s1"),
            "claim_type": "relationship",
            "subject": {"type": "Crop", "id": "crop:lua", "label": "Lúa"},
            "predicate": "HAS_VARIETY",
            "object": {"type": "Variety", "id": "variety:lua-om5451", "label": "OM5451"},
            "qualifiers": {},
            "evidence": [
                {
                    "evidence_id": _cid("e1"),
                    "page_id": 62,
                    "revision_id": 620,
                    "content_hash": _cid("h62"),
                    "page_title": "Lúa",
                    "extraction_method": "rules",
                    "extractor_version": "2.5.0",
                    "location_type": "page_title",
                    "location": "Lúa",
                }
            ],
        },
        {
            "claim_id": _cid("c2"),
            "snapshot_id": _cid("s2"),
            "claim_type": "relationship",
            "subject": {"type": "Variety", "id": "variety:lua-om5451", "label": "OM5451"},
            "predicate": "CROSSBRED_FROM",
            "object": {"type": "Variety", "id": "variety:lua-jasmine-85", "label": "Jasmine 85"},
            "qualifiers": {},
            "evidence": [
                {
                    "evidence_id": _cid("e2"),
                    "page_id": 63,
                    "revision_id": 630,
                    "content_hash": _cid("h63"),
                    "page_title": "Lúa_OM5451",
                    "extraction_method": "rules",
                    "extractor_version": "2.5.0",
                    "location_type": "source_span",
                    "supporting_span": "lai tạo từ Jasmine 85 và OM2490",
                }
            ],
        },
        {
            "claim_id": _cid("c3"),
            "snapshot_id": _cid("s3"),
            "claim_type": "relationship",
            "subject": {"type": "Variety", "id": "variety:lua-om5451", "label": "OM5451"},
            "predicate": "RESISTANT_TO",
            "object": {"type": "Pest", "id": "pest:benh-dao-on", "label": "Bệnh đạo ôn"},
            "qualifiers": {"season": ["Đông Xuân"]},
            "evidence": [
                {
                    "evidence_id": _cid("e3"),
                    "page_id": 63,
                    "revision_id": 630,
                    "content_hash": _cid("h63"),
                    "page_title": "Lúa_OM5451",
                    "extraction_method": "rules",
                    "extractor_version": "2.5.0",
                    "location_type": "source_span",
                    "supporting_span": "kháng khá bệnh đạo ôn trong vụ Đông Xuân",
                }
            ],
        },
        {
            "claim_id": _cid("c4"),
            "snapshot_id": _cid("s4"),
            "claim_type": "property",
            "subject": {"type": "Variety", "id": "variety:lua-om5451", "label": "OM5451"},
            "predicate": "growth_duration",
            "value": "95-100 ngày",
            "qualifiers": {"season": ["Đông Xuân"]},
            "evidence": [
                {
                    "evidence_id": _cid("e4"),
                    "page_id": 63,
                    "revision_id": 630,
                    "content_hash": _cid("h63"),
                    "page_title": "Lúa_OM5451",
                    "extraction_method": "rules",
                    "extractor_version": "2.5.0",
                    "location_type": "source_span",
                    "supporting_span": "thời gian sinh trưởng 95-100 ngày",
                }
            ],
        },
        {
            "claim_id": _cid("c5"),
            "snapshot_id": _cid("s5"),
            "claim_type": "relationship",
            "subject": {"type": "Variety", "id": "variety:lua-om5451", "label": "OM5451"},
            "predicate": "GROWN_IN",
            "object": {"type": "Region", "id": "region:dong-bang-song-cuu-long", "label": "Đồng bằng sông Cửu Long"},
            "qualifiers": {},
            "evidence": [
                {
                    "evidence_id": _cid("e5"),
                    "page_id": 63,
                    "revision_id": 630,
                    "content_hash": _cid("h63"),
                    "page_title": "Lúa_OM5451",
                    "extraction_method": "rules",
                    "extractor_version": "2.5.0",
                    "location_type": "source_span",
                    "supporting_span": "trồng phổ biến ở Đồng bằng sông Cửu Long",
                }
            ],
        },
    ]


class AssistantServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(patch.dict(os.environ, {"NEO4J_URI": ""}))
        self.enterContext(patch("app._neo4j_driver", return_value=None))

    def test_species_scope_uses_bound_database_and_only_cites_authorized_revisions(self) -> None:
        claims = _sample_claims()
        stale = deepcopy(claims[-2])
        stale["subject"] = {"type": "Variety", "id": "variety:lua-demo-other", "label": "Demo Other"}
        stale["value"] = "99-100 ngày"
        claims.append(stale)
        driver = MagicMock()
        session = driver.session.return_value.__enter__.return_value
        tx = session.begin_transaction.return_value.__enter__.return_value
        tx.run.return_value = [
            {"specificity": 3, "crop_id": "crop:lua", "species_id": "species:oryza-sativa", "variety_id": "variety:om5451",
             "legacy_id": "variety:lua-om5451", "page_id": 63, "revision_id": 630},
            {"specificity": 3, "crop_id": "crop:lua", "species_id": "species:oryza-sativa", "variety_id": "variety:demo-other",
             "legacy_id": "variety:lua-demo-other", "page_id": 63, "revision_id": 631},
        ]
        with patch("app._neo4j_driver", return_value=driver), patch.dict(os.environ, {"NEO4J_DATABASE": "species-test"}):
            result = run_ask_pipeline(AskRequest(
                query="Oryza sativa: giống nào có thời gian sinh trưởng dưới 101 ngày?",
                preauthorized_claims=claims, wiki_base="https://wiki.invalid/w",
            ))
        driver.session.assert_called_once_with(database="species-test", default_access_mode="READ")
        self.assertEqual(tx.run.call_args.kwargs["source_pins"], [[62, 620], [63, 630]])
        self.assertEqual(
            tx.run.call_args.kwargs["reviewed"],
            ["reviewed_rice_subset", "reviewed_option_a_v1", "reviewed_full_corpus_v1", "approved"],
        )
        self.assertNotIn("staged_pending_hitl", tx.run.call_args.kwargs["reviewed"])
        self.assertEqual(result["diagnostics"]["retrieval_source"], "species_neo4j")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["graph"]["entities"], ["variety:lua-om5451"])
        self.assertEqual([(row["page_id"], row["revision_id"]) for row in result["citations"]], [(63, 630)])
        self.assertIn("oldid=630", result["citations"][0]["url"])

    def test_species_catalog_retains_only_memberships_for_the_matched_crop_and_species(self) -> None:
        claims = _sample_claims()
        for claim_id, entity_type, subject_id, label in (
            ("parent", "Species", "species:oryza-sativa", "Oryza sativa"),
            ("wrong-species", "Species", "species:oryza-glaberrima", "Oryza glaberrima"),
            ("wrong-crop", "Crop", "crop:other", "Other crop"),
        ):
            membership = deepcopy(claims[0])
            membership["claim_id"] = _cid(claim_id)
            membership["subject"] = {"type": entity_type, "id": subject_id, "label": label}
            claims.append(membership)
        driver = MagicMock()
        tx = driver.session.return_value.__enter__.return_value.begin_transaction.return_value.__enter__.return_value
        tx.run.return_value = [
            {"specificity": 3, "crop_id": "crop:lua", "species_id": "species:oryza-sativa",
             "variety_id": "variety:om5451", "legacy_id": "variety:lua-om5451", "page_id": 63, "revision_id": 630},
        ]
        with patch("app._neo4j_driver", return_value=driver):
            answer = run_ask_pipeline(AskRequest(
                query="Oryza sativa có những giống nào?", preauthorized_claims=claims,
            ))
        self.assertEqual(answer["status"], "answered")
        self.assertEqual({item["claim_id"] for item in answer["citations"]}, {_cid("c1"), _cid("parent")})

    def test_species_hierarchy_without_authorized_pins_cannot_produce_facts(self) -> None:
        driver = MagicMock()
        tx = driver.session.return_value.__enter__.return_value.begin_transaction.return_value.__enter__.return_value
        tx.run.return_value = [
            {"specificity": 3, "crop_id": "crop:lua", "species_id": "species:oryza-glaberrima", "variety_id": "variety:unknown",
             "legacy_id": "variety:lua-unknown", "page_id": 5, "revision_id": 7},
        ]
        with patch("app._neo4j_driver", return_value=driver):
            result = run_ask_pipeline(AskRequest(query="Oryza glaberrima", preauthorized_claims=_sample_claims()))
        self.assertEqual(result["status"], "refused")
        self.assertEqual(result["citations"], [])
        self.assertEqual(result["diagnostics"]["retrieval_source"], "species_neo4j")

    def test_text_only_skips_neo4j_and_graph_error_cannot_widen_the_answer(self) -> None:
        request = AskRequest(query="OM5451 thời gian sinh trưởng bao nhiêu ngày?", preauthorized_claims=_sample_claims())
        with patch("app._neo4j_driver", side_effect=OSError("offline")) as graph:
            text = run_ask_pipeline(request.model_copy(update={"mode": "text_only"}))
            graph.assert_not_called()
            graph_answer = run_ask_pipeline(request)
        self.assertEqual(text["generator"], "template-text-only")
        self.assertEqual(graph_answer["status"], "error")
        self.assertEqual(graph_answer["reasons"], ["dependency_unavailable"])
        self.assertEqual(graph_answer["citations"], [])

    def test_species_row_limit_refuses_instead_of_answering_from_the_full_release(self) -> None:
        driver = MagicMock()
        tx = driver.session.return_value.__enter__.return_value.begin_transaction.return_value.__enter__.return_value
        tx.run.return_value = [{}] * (SPECIES_ROW_LIMIT + 1)
        with patch("app._neo4j_driver", return_value=driver):
            answer = run_ask_pipeline(AskRequest(
                query="Oryza sativa có những giống nào?", preauthorized_claims=_sample_claims(),
            ))
        self.assertEqual(answer["status"], "refused")
        self.assertEqual(answer["reasons"], ["limits"])
        self.assertEqual(answer["citations"], [])

    def test_gemini_key_alias_and_explicit_template_mode(self) -> None:
        request = AskRequest(query="OM5451 thời gian sinh trưởng bao nhiêu ngày?", preauthorized_claims=_sample_claims())
        client = MagicMock()
        client.return_value.__enter__.return_value.models.generate_content.return_value.text = '{"claim_ids":["1"]}'
        genai = SimpleNamespace(Client=client, types=SimpleNamespace(
            HttpOptions=SimpleNamespace, HttpRetryOptions=SimpleNamespace,
        ))
        with (
            patch.dict(sys.modules, {"google": SimpleNamespace(genai=genai), "google.genai": genai}),
            patch.dict(os.environ, {"ASSISTANT_MODEL_API_KEY": "", "GEMINI_API_KEY": "dummy-test-only",
                                    "ASSISTANT_MODEL_NAME": "gemini-test"}),
            patch("app._neo4j_driver", return_value=None),
        ):
            off = run_ask_pipeline(request)
            client.assert_not_called()
            on = run_ask_pipeline(request.model_copy(update={"use_llm": True}))
        client.assert_called_once()
        self.assertEqual(client.call_args.kwargs["api_key"], "dummy-test-only")
        self.assertEqual(client.call_args.kwargs["http_options"].retry_options.attempts, 1)
        self.assertEqual(off["generator"], "template")
        self.assertEqual(on["generator"], "gemini:gemini-test")
        self.assertEqual(on["citations"], off["citations"])

    def test_gemini_timeout_falls_back_to_the_same_authorized_template(self) -> None:
        request = AskRequest(query="OM5451 thời gian sinh trưởng bao nhiêu ngày?", preauthorized_claims=_sample_claims())
        client = MagicMock(side_effect=TimeoutError)
        genai = SimpleNamespace(Client=client, types=SimpleNamespace(
            HttpOptions=SimpleNamespace, HttpRetryOptions=SimpleNamespace,
        ))
        with (
            patch.dict(sys.modules, {"google": SimpleNamespace(genai=genai), "google.genai": genai}),
            patch.dict(os.environ, {"ASSISTANT_MODEL_API_KEY": "dummy-test-only"}),
            patch("app._neo4j_driver", return_value=None),
        ):
            off = run_ask_pipeline(request)
            on = run_ask_pipeline(request.model_copy(update={"use_llm": True}))
        client.assert_called_once()
        self.assertEqual(on["generator"], "template")
        self.assertEqual(on["citations"], off["citations"])

    def test_gemini_can_reorder_facts_without_changing_the_answer_evidence(self) -> None:
        request = AskRequest(query="Giống OM5451 có dữ liệu gì?", preauthorized_claims=_sample_claims())
        client = MagicMock()
        model = client.return_value.__enter__.return_value.models.generate_content
        genai = SimpleNamespace(Client=client, types=SimpleNamespace(
            HttpOptions=SimpleNamespace, HttpRetryOptions=SimpleNamespace,
        ))
        with (
            patch.dict(sys.modules, {"google": SimpleNamespace(genai=genai), "google.genai": genai}),
            patch.dict(os.environ, {"ASSISTANT_MODEL_API_KEY": "dummy-test-only"}),
            patch("app._neo4j_driver", return_value=None),
        ):
            original = run_ask_pipeline(request)
            self.assertGreater(len(original["citations"]), 1)
            ranks = [str(rank) for rank in range(len(original["citations"]), 0, -1)]
            model.return_value.text = json.dumps({"claim_ids": ranks})
            enabled = request.model_copy(update={"use_llm": True})
            reordered = run_ask_pipeline(enabled)
            model.return_value.text = json.dumps({"claim_ids": ranks, "answer": "Unsupported fact"})
            rejected = run_ask_pipeline(enabled)
        self.assertTrue(reordered["generator"].startswith("gemini:"))
        self.assertEqual(reordered["citations"], list(reversed(original["citations"])))
        self.assertEqual(set(reordered["answer"].splitlines()), set(original["answer"].splitlines()))
        self.assertEqual(rejected["answer"], original["answer"])
        self.assertEqual(rejected["generator"], "template")

    def test_openai_compat_opencode_go_reorders_rejects_free_text_and_isolates_gemini_key(self) -> None:
        request = AskRequest(query="Giống OM5451 có dữ liệu gì?", preauthorized_claims=_sample_claims())
        original = run_ask_pipeline(request)
        self.assertGreater(len(original["citations"]), 1)
        ranks = [str(rank) for rank in range(len(original["citations"]), 0, -1)]

        resp = MagicMock()
        resp.json.return_value = {"choices": [{"message": {"content": json.dumps({"claim_ids": ranks})}}]}
        client = MagicMock()
        post = client.return_value.__enter__.return_value.post
        post.return_value = resp

        base_env = {
            "ASSISTANT_MODEL_PROVIDER": "openai-compat",
            "ASSISTANT_MODEL_API_BASE": "https://opencode.ai/inference/go/openai/v1",
            "ASSISTANT_MODEL_NAME": "dev-compat-model",
            "ASSISTANT_MODEL_API_KEY": "dummy-compat-key",
            "GEMINI_API_KEY": "dummy-gemini-key",
        }
        with patch("httpx.Client", client), patch.dict(os.environ, base_env), patch("app._neo4j_driver", return_value=None):
            off = run_ask_pipeline(request)
            post.assert_not_called()
            on = run_ask_pipeline(request.model_copy(update={"use_llm": True}))
            resp.json.return_value = {"choices": [{"message": {"content": json.dumps({"claim_ids": ranks, "answer": "Invented"})}}]}
            rejected = run_ask_pipeline(request.model_copy(update={"use_llm": True}))
            post.side_effect = TimeoutError("slow")
            timed_out = run_ask_pipeline(request.model_copy(update={"use_llm": True}))

        self.assertEqual(off["generator"], "template")
        self.assertEqual(on["generator"], "openai-compat:dev-compat-model")
        self.assertEqual(on["citations"], list(reversed(original["citations"])))
        self.assertEqual(set(on["answer"].splitlines()), set(original["answer"].splitlines()))
        first_call = post.call_args_list[0]
        self.assertEqual(first_call.args[0], "https://opencode.ai/inference/go/openai/v1/chat/completions")
        self.assertEqual(first_call.kwargs["headers"]["Authorization"], "Bearer dummy-compat-key")
        self.assertEqual(first_call.kwargs["headers"]["User-Agent"], "WikiCrop-Assistant/1.0")
        self.assertTrue(first_call.kwargs["headers"]["x-opencode-session"].startswith("wikicrop-"))
        self.assertEqual(first_call.kwargs["json"]["model"], "dev-compat-model")
        self.assertEqual(first_call.kwargs["json"]["response_format"], {"type": "json_object"})
        self.assertEqual(rejected["generator"], "template")
        self.assertEqual(rejected["answer"], original["answer"])
        self.assertEqual(timed_out["generator"], "template")
        self.assertEqual(timed_out["citations"], original["citations"])

        # Ensure GEMINI_API_KEY is never sent to an OpenAI-compatible ASSISTANT_MODEL_API_BASE
        post.reset_mock(side_effect=True)
        no_go_key_env = {**base_env, "ASSISTANT_MODEL_API_KEY": ""}
        with patch("httpx.Client", client), patch.dict(os.environ, no_go_key_env), patch("app._neo4j_driver", return_value=None):
            no_key = run_ask_pipeline(request.model_copy(update={"use_llm": True}))
        post.assert_not_called()
        self.assertEqual(no_key["generator"], "template")

    def test_region_answer_preserves_scope_of_growing_evidence(self) -> None:
        claims = _sample_claims()
        region = next(claim for claim in claims if claim["predicate"] == "GROWN_IN")
        trial = "trồng thử nghiệm tại Đồng bằng sông Cửu Long"
        region["evidence"][0]["supporting_span"] = trial
        result = run_ask_pipeline(AskRequest(
            query="OM5451 trồng ở vùng nào?",
            preauthorized_claims=claims,
        ))
        self.assertEqual(result["status"], "answered")
        self.assertIn("được ghi nhận trồng tại Đồng bằng sông Cửu Long", result["answer"])
        self.assertNotIn("phổ biến", result["answer"])
        self.assertEqual(result["citations"][0]["span"], trial)

    def test_comparison_names_missing_properties_for_each_variety(self) -> None:
        claims = _sample_claims()
        duration = next(claim for claim in claims if claim["predicate"] == "growth_duration")
        claims.append({
            **duration,
            "claim_id": _cid("st25-yield"),
            "snapshot_id": _cid("st25-yield-snapshot"),
            "subject": {"type": "Variety", "id": "variety:lua-st25", "label": "ST25"},
            "predicate": "yield_amount",
            "value": "6 tấn/ha",
            "qualifiers": {},
            "evidence": [{**duration["evidence"][0], "supporting_span": "năng suất 6 tấn/ha"}],
        })
        result = run_ask_pipeline(AskRequest(
            query="So sánh thời gian sinh trưởng và năng suất của OM5451 với ST25.",
            preauthorized_claims=claims,
        ))
        self.assertEqual(result["status"], "partial")
        self.assertIn("OM5451 (năng suất)", result["answer"])
        self.assertIn("ST25 (thời gian sinh trưởng)", result["answer"])
        self.assertEqual(len(result["citations"]), 2)

    def test_refusal_taxonomy_contains_all_17_codes(self) -> None:
        self.assertEqual(len(REFUSAL_TAXONOMY), 17)

    def test_numeric_range_never_midpoints_overlapping_thresholds(self) -> None:
        self.assertEqual(evaluate_numeric_filter("95-105 ngày", "<", 100.0), "uncertain")
        self.assertEqual(evaluate_numeric_filter("95-100 ngày", "<=", 100.0), "satisfied")
        self.assertEqual(evaluate_numeric_filter("95-100 ngày", "<", 90.0), "not_satisfied")

    def test_reference_conjunction_question_answered_with_citations(self) -> None:
        res = run_ask_pipeline(
            AskRequest(
                query="Tìm giống lúa thời gian sinh trưởng <= 100 ngày, lai từ Jasmine 85, kháng đạo ôn",
                mode="graphrag",
                wiki_base="http://127.0.0.1:8080/wiki",
                preauthorized_claims=_sample_claims(),
            )
        )
        self.assertEqual(res["status"], "answered")
        self.assertIn("OM5451", res["answer"])
        self.assertTrue(any("oldid=630" in c["url"] for c in res["citations"]))
        self.assertEqual(res["generator"], "template")

    def test_text_only_mode_a0_and_stale_release_refusal(self) -> None:
        text_res = run_ask_pipeline(
            AskRequest(
                query="OM5451 lai tạo từ giống nào?",
                mode="text_only",
                preauthorized_claims=_sample_claims(),
            )
        )
        self.assertEqual(text_res["status"], "answered")
        self.assertEqual(text_res["generator"], "template-text-only")

        stale_res = run_ask_pipeline(
            AskRequest(
                query="OM5451 kháng bệnh gì?",
                release={"release_id": _cid("r1"), "stale": True},
                preauthorized_claims=_sample_claims(),
            )
        )
        self.assertEqual(stale_res["status"], "refused")
        self.assertEqual(stale_res["reasons"], ["stale_release"])

    def test_ambiguity_and_out_of_scope_refusals(self) -> None:
        linker = EntityLinker([
            {"entity_id": "variety:lua-om1", "entity_type": "Variety", "canonical_label": "OM1"},
            {"entity_id": "variety:nghe-om1", "entity_type": "Variety", "canonical_label": "OM1"},
        ])
        linked = linker.link("OM1 kháng bệnh gì?")
        self.assertTrue(linked["ambiguities"])

        client = TestClient(app)
        resp = client.post("/ask", json={"query": "Thời tiết hôm nay ở Hà Nội thế nào?", "preauthorized_claims": _sample_claims()})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "out_of_scope")

    def test_llm_validator_rejects_unknown_missing_duplicate_ids_and_free_text(self) -> None:
        for payload in (
            '{"claim_ids":["1","3"]}', '{"claim_ids":["1"]}', '{"claim_ids":["1","1"]}',
            '{"claim_ids":["1","2"],"answer":"Unsupported fact"}',
            '{"sentences":[{"claim_ids":["1","2"],"text":"Unsupported fact"}]}',
        ):
            with self.subTest(payload=payload):
                self.assertIsNone(validate_llm_order(payload, {"1", "2"}))
        self.assertEqual(validate_llm_order('{"claim_ids":["2","1"]}', {"1", "2"}), ["2", "1"])

    def test_unitless_numeric_filter_infers_yield_and_height_predicates(self) -> None:
        from cypher_planner import plan_query

        linker = EntityLinker.from_claims(_sample_claims())
        yield_plan = plan_query("Tìm giống lúa năng suất trên 7", linker)
        self.assertTrue(
            any(f["predicate"] == "yield_amount" and f["op"] == ">" and f["value"] == 7.0 for f in yield_plan["numeric_filters"])
        )
        height_plan = plan_query("Tìm giống lúa chiều cao dưới 110", linker)
        self.assertTrue(
            any(f["predicate"] == "plant_height" and f["op"] == "<" and f["value"] == 110.0 for f in height_plan["numeric_filters"])
        )

    def test_rate_window_and_conversation_stores_stay_bounded(self) -> None:
        import app as app_mod

        app_mod.RATE_WINDOW.clear()
        for i in range(app_mod.MAX_TRACKED_KEYS + 25):
            app_mod._check_rate_limit(f"actor-{i}")
        self.assertLessEqual(len(app_mod.RATE_WINDOW), app_mod.MAX_TRACKED_KEYS)
        app_mod.RATE_WINDOW.clear()

    def test_catalog_comparison_and_cross_crop_numeric_filter(self) -> None:
        claims = _sample_claims() + [
            {
                "claim_id": _cid("c_st25_dur"),
                "snapshot_id": _cid("s_st25_dur"),
                "claim_type": "property",
                "subject": {"type": "Variety", "id": "variety:lua-st25", "label": "ST25"},
                "predicate": "growth_duration",
                "value": "105-110 ngày",
                "qualifiers": {},
                "evidence": [
                    {
                        "evidence_id": _cid("e_st25_dur"),
                        "page_id": 64,
                        "revision_id": 640,
                        "content_hash": _cid("h64"),
                        "page_title": "Lúa_ST25",
                        "extraction_method": "rules",
                        "extractor_version": "2.5.0",
                        "location_type": "source_span",
                        "supporting_span": "thời gian sinh trưởng 105-110 ngày",
                    }
                ],
            },
            {
                "claim_id": _cid("c_st25_reg"),
                "snapshot_id": _cid("s_st25_reg"),
                "claim_type": "relationship",
                "subject": {"type": "Variety", "id": "variety:lua-st25", "label": "ST25"},
                "predicate": "GROWN_IN",
                "object": {"type": "Region", "id": "region:soc-trang", "label": "Sóc Trăng"},
                "qualifiers": {},
                "evidence": [
                    {
                        "evidence_id": _cid("e_st25_reg"),
                        "page_id": 64,
                        "revision_id": 640,
                        "content_hash": _cid("h64"),
                        "page_title": "Lúa_ST25",
                        "extraction_method": "rules",
                        "extractor_version": "2.5.0",
                        "location_type": "source_span",
                        "supporting_span": "phát triển tại Sóc Trăng",
                    }
                ],
            },
        ]

        cat = run_ask_pipeline(
            AskRequest(
                query="Có những giống nào trong đồ thị?",
                page_context={"page_id": 63, "title": "Lúa_OM5451"},
                preauthorized_claims=claims,
            )
        )
        self.assertEqual(cat["status"], "answered")
        self.assertTrue(cat["diagnostics"].get("catalog"))
        self.assertIn("Các mục đã duyệt hiện có", cat["answer"])
        self.assertTrue(cat["suggestions"])

        cmp_res = run_ask_pipeline(
            AskRequest(
                query="So sánh OM5451 và ST25",
                preauthorized_claims=claims,
            )
        )
        self.assertEqual(cmp_res["status"], "answered")
        self.assertIn("So sánh theo dữ liệu đã duyệt", cmp_res["answer"])
        self.assertIn("OM5451", cmp_res["answer"])
        self.assertIn("ST25", cmp_res["answer"])

        cross_num = run_ask_pipeline(
            AskRequest(
                query="Tìm giống có thời gian sinh trưởng <= 100 ngày",
                preauthorized_claims=claims,
            )
        )
        self.assertEqual(cross_num["status"], "answered")
        self.assertIn("OM5451", cross_num["answer"])
        self.assertNotIn("ST25", cross_num["answer"])

    def test_anaphoric_page_context_multi_turn_and_vietnamese_refusal(self) -> None:
        import app as app_mod

        app_mod.CONVERSATION_TURNS.clear()
        claims = _sample_claims() + [
            {
                "claim_id": _cid("c_st25_dur2"),
                "snapshot_id": _cid("s_st25_dur2"),
                "claim_type": "property",
                "subject": {"type": "Variety", "id": "variety:lua-st25", "label": "ST25"},
                "predicate": "growth_duration",
                "value": "105-110 ngày",
                "qualifiers": {},
                "evidence": [
                    {
                        "evidence_id": _cid("e_st25_dur2"),
                        "page_id": 64,
                        "revision_id": 640,
                        "content_hash": _cid("h64"),
                        "page_title": "Lúa_ST25",
                        "extraction_method": "rules",
                        "extractor_version": "2.5.0",
                        "location_type": "source_span",
                        "supporting_span": "thời gian sinh trưởng 105-110 ngày",
                    }
                ],
            },
            {
                "claim_id": _cid("c_st25_reg2"),
                "snapshot_id": _cid("s_st25_reg2"),
                "claim_type": "relationship",
                "subject": {"type": "Variety", "id": "variety:lua-st25", "label": "ST25"},
                "predicate": "GROWN_IN",
                "object": {"type": "Region", "id": "region:soc-trang", "label": "Sóc Trăng"},
                "qualifiers": {},
                "evidence": [
                    {
                        "evidence_id": _cid("e_st25_reg2"),
                        "page_id": 64,
                        "revision_id": 640,
                        "content_hash": _cid("h64"),
                        "page_title": "Lúa_ST25",
                        "extraction_method": "rules",
                        "extractor_version": "2.5.0",
                        "location_type": "source_span",
                        "supporting_span": "phát triển tại Sóc Trăng",
                    }
                ],
            },
        ]

        # Anaphoric question on article page resolves subject even when a Pest target is named
        anaph = run_ask_pipeline(
            AskRequest(
                query="Giống này có kháng bệnh đạo ôn không?",
                page_context={"page_id": 63, "title": "Lúa_OM5451"},
                preauthorized_claims=claims,
            )
        )
        self.assertEqual(anaph["status"], "answered")
        self.assertIn("OM5451", anaph["answer"])
        self.assertIn("Bệnh đạo ôn", anaph["answer"])

        # Multi-turn conversation stays on discussed variety (ST25) instead of snapping back to page_context (OM5451)
        conv = "conv-test-ux-1"
        t1 = run_ask_pipeline(
            AskRequest(
                query="Thời gian sinh trưởng của ST25?",
                conversation_id=conv,
                page_context={"page_id": 63, "title": "Lúa_OM5451"},
                preauthorized_claims=claims,
            )
        )
        self.assertEqual(t1["status"], "answered")
        self.assertIn("105-110 ngày", t1["answer"])

        t2 = run_ask_pipeline(
            AskRequest(
                query="Còn trồng ở đâu?",
                conversation_id=conv,
                page_context={"page_id": 63, "title": "Lúa_OM5451"},
                preauthorized_claims=claims,
            )
        )
        self.assertEqual(t2["status"], "answered")
        self.assertIn("Sóc Trăng", t2["answer"])

        other_actor = run_ask_pipeline(AskRequest(
            query="Còn trồng ở đâu?",
            conversation_id=conv,
            page_context={"page_id": 63, "title": "Lúa_OM5451"},
            preauthorized_claims=claims,
            actor_key="other-reader",
        ))
        self.assertEqual(other_actor["status"], "answered")
        self.assertIn("OM5451", other_actor["answer"])
        self.assertNotIn("Sóc Trăng", other_actor["answer"])

        # Broad cross-wiki search inside same conversation is NOT hijacked by ST25
        t3 = run_ask_pipeline(
            AskRequest(
                query="Giống nào kháng bệnh đạo ôn?",
                conversation_id=conv,
                page_context={"page_id": 63, "title": "Lúa_OM5451"},
                preauthorized_claims=claims,
            )
        )
        self.assertEqual(t3["status"], "answered")
        self.assertIn("OM5451", t3["answer"])

        # Refusal renders Vietnamese predicate label (not raw English key) and grounded suggestions
        refusal = run_ask_pipeline(
            AskRequest(
                query="Chiều cao cây của OM5451 là bao nhiêu?",
                preauthorized_claims=claims,
            )
        )
        self.assertEqual(refusal["status"], "refused")
        self.assertIn("chiều cao cây", refusal["answer"])
        self.assertNotIn("plant_height", refusal["answer"])
        self.assertTrue(len(refusal["suggestions"]) >= 1)
        app_mod.CONVERSATION_TURNS.clear()

    def test_neo4j_reviewed_enrichment_exposes_taxonomy_breeder_and_ancestor(self) -> None:
        from cypher_planner import load_neo4j_reviewed_claims, merge_release_and_neo4j_claims

        rel_rows = [
            {
                "subj_type": "Taxonomy", "subj_id": "taxon:poaceae", "subj_name": "Họ Poaceae", "subj_vn": "Họ Hòa thảo",
                "pred": "HAS_GENUS",
                "obj_type": "Taxonomy", "obj_id": "taxon:oryza", "obj_name": "Chi Oryza", "obj_vn": None,
                "level": None, "role": None, "season": None,
                "page_id": 62, "revision_id": 620, "source_page": "Lúa", "supporting_span": "|Ho=Poaceae|Chi=Oryza",
            },
            {
                "subj_type": "Taxonomy", "subj_id": "taxon:oryza", "subj_name": "Chi Oryza", "subj_vn": None,
                "pred": "TAXON_OF",
                "obj_type": "Crop", "obj_id": "crop:lua", "obj_name": "Lúa", "obj_vn": None,
                "level": None, "role": None, "season": None,
                "page_id": 62, "revision_id": 620, "source_page": "Lúa", "supporting_span": "|Ho=Poaceae|Chi=Oryza",
            },
            {
                "subj_type": "Species", "subj_id": "species:oryza-sativa", "subj_name": "Oryza sativa", "subj_vn": "Lúa châu Á",
                "pred": "EVOLVED_FROM",
                "obj_type": "Ancestor", "obj_id": "ancestor:oryza-rufipogon", "obj_name": "Oryza rufipogon", "obj_vn": None,
                "level": None, "role": None, "season": None,
                "page_id": 62, "revision_id": 620, "source_page": "Lúa", "supporting_span": "từ loài lúa dại O. rufipogon",
            },
            {
                "subj_type": "Variety", "subj_id": "variety:om5451", "subj_name": "OM5451", "subj_vn": None,
                "pred": "BRED_BY",
                "obj_type": "Breeder", "obj_id": "breeder:clrri", "obj_name": "Viện Lúa ĐBSCL (CLRRI)", "obj_vn": None,
                "level": None, "role": "Chọn tạo", "season": None,
                "page_id": 63, "revision_id": 630, "source_page": "Lúa_OM5451", "supporting_span": "Do Viện Lúa ĐBSCL chọn tạo.",
            },
        ]
        prop_rows = [
            {
                "subj_id": "variety:om5451", "subj_name": "OM5451",
                "page_id": 63, "revision_id": 630, "source_page": "Lúa_OM5451", "supporting_span": "OM5451",
                "props": {
                    "grain_quality": "Hạt dài, trắng trong",
                    "grain_quality_page_id": 62,
                    "grain_quality_revision_id": 620,
                    "grain_quality_supporting_span": "OM5451 hạt dài trắng trong",
                },
            }
        ]
        session = MagicMock()
        tx = session.begin_transaction.return_value.__enter__.return_value
        tx.run.side_effect = [rel_rows, prop_rows]

        auth_revs = [
            {"page_id": 62, "revision_id": 620, "page_title": "Lúa"},
            {"page_id": 63, "revision_id": 630, "page_title": "Lúa_OM5451"},
        ]
        neo4j_claims = load_neo4j_reviewed_claims(session, auth_revs)
        merged = merge_release_and_neo4j_claims(_sample_claims(), neo4j_claims)

        with patch("app._neo4j_driver", return_value=None):
            tax_res = run_ask_pipeline(AskRequest(
                query="Những nhóm cây nào thuộc họ Poaceae và thuộc chi nào?",
                preauthorized_claims=merged, wiki_base="https://wiki.invalid/w",
            ))
            anc_res = run_ask_pipeline(AskRequest(
                query="Loài Oryza sativa có tổ tiên hoang dã là gì?",
                preauthorized_claims=merged, wiki_base="https://wiki.invalid/w",
            ))
            bred_res = run_ask_pipeline(AskRequest(
                query="CLRRI đã lai tạo những giống lúa nào?",
                preauthorized_claims=merged, wiki_base="https://wiki.invalid/w",
            ))
        self.assertEqual(tax_res["status"], "answered")
        self.assertIn("Chi Oryza", tax_res["answer"])
        self.assertIn("Lúa", tax_res["answer"])
        self.assertEqual(anc_res["status"], "answered")
        self.assertIn("Oryza rufipogon", anc_res["answer"])
        self.assertEqual(bred_res["status"], "answered")
        self.assertIn("OM5451", bred_res["answer"])
        self.assertIn("vai trò: Chọn tạo", bred_res["answer"])
        self.assertTrue(all(c["snapshot_id"].startswith("neo4j:") for c in tax_res["citations"]))

    def test_balanced_selection_prevents_single_crop_starvation_and_preserves_multi_traits(self) -> None:
        claims = []
        # 15 rice varieties linked to Sâu đục thân + 2 durian varieties linked to Sâu đục thân
        for i in range(1, 16):
            claims.append({
                "claim_id": _cid(f"rice-pest-{i}"),
                "snapshot_id": _cid(f"snap-rice-pest-{i}"),
                "claim_type": "relationship",
                "subject": {"type": "Variety", "id": f"variety:lua-r{i:02d}", "label": f"R{i:02d}"},
                "predicate": "RESISTANT_TO",
                "object": {"type": "Pest", "id": "pest:sau-duc-than", "label": "Sâu đục thân"},
                "qualifiers": {"level": "Khá"},
                "evidence": [{"page_id": 100 + i, "revision_id": 1000 + i, "page_title": f"Lúa_R{i:02d}", "supporting_span": "kháng sâu đục thân"}],
            })
        for i, nm in enumerate(("Ri6", "Black Thorn"), start=1):
            claims.append({
                "claim_id": _cid(f"durian-pest-{i}"),
                "snapshot_id": _cid(f"snap-durian-pest-{i}"),
                "claim_type": "relationship",
                "subject": {"type": "Variety", "id": f"variety:sau-rieng-d{i}", "label": nm},
                "predicate": "AFFECTED_BY",
                "object": {"type": "Pest", "id": "pest:sau-duc-than", "label": "Sâu đục thân"},
                "qualifiers": {},
                "evidence": [{"page_id": 350 + i, "revision_id": 1950 + i, "page_title": f"Sầu_riêng_{nm}", "supporting_span": "sâu đục thân"}],
            })
        with patch("app._neo4j_driver", return_value=None):
            res = run_ask_pipeline(AskRequest(
                query="Dịch hại Sâu đục thân xuất hiện trên những nhóm cây trồng nào?",
                preauthorized_claims=claims,
            ))
        self.assertEqual(res["status"], "answered")
        self.assertIn("Ri6", res["answer"])
        self.assertIn("Black Thorn", res["answer"])
        self.assertIn("mức độ: Khá", res["answer"])

    def test_multi_season_multi_crop_planner_and_qualifier_rendering(self) -> None:
        claims = [
            {
                "claim_id": _cid("tk10-xuan"), "snapshot_id": _cid("s-xuan"), "claim_type": "property",
                "subject": {"type": "Variety", "id": "variety:lac-tk10", "label": "TK10"},
                "predicate": "growth_duration", "value": "122-125 ngày",
                "qualifiers": {"season": ["Vụ Xuân"]},
                "evidence": [{"page_id": 855, "revision_id": 1663, "page_title": "Lạc_TK10", "supporting_span": "Vụ Xuân 122-125 ngày"}],
            },
            {
                "claim_id": _cid("tk10-ht"), "snapshot_id": _cid("s-ht"), "claim_type": "property",
                "subject": {"type": "Variety", "id": "variety:lac-tk10", "label": "TK10"},
                "predicate": "growth_duration", "value": "92-96 ngày",
                "qualifiers": {"season": ["Hè Thu"]},
                "evidence": [{"page_id": 855, "revision_id": 1663, "page_title": "Lạc_TK10", "supporting_span": "Hè Thu 92-96 ngày"}],
            },
            {
                "claim_id": _cid("tk10-td"), "snapshot_id": _cid("s-td"), "claim_type": "property",
                "subject": {"type": "Variety", "id": "variety:lac-tk10", "label": "TK10"},
                "predicate": "growth_duration", "value": "92-96 ngày",
                "qualifiers": {"season": ["Thu Đông"]},
                "evidence": [{"page_id": 855, "revision_id": 1663, "page_title": "Lạc_TK10", "supporting_span": "Thu Đông 92-96 ngày"}],
            },
            {
                "claim_id": _cid("roc-res"), "snapshot_id": _cid("s-roc-res"), "claim_type": "relationship",
                "subject": {"type": "Variety", "id": "variety:mia-roc27", "label": "ROC27"},
                "predicate": "RESISTANT_TO",
                "object": {"type": "Pest", "id": "pest:benh-than", "label": "Bệnh than"},
                "qualifiers": {"level": "Khá", "race": "kháng chủng 3"},
                "evidence": [{"page_id": 244, "revision_id": 1934, "page_title": "Mía_ROC27", "supporting_span": "kháng bệnh than chủng 3"}],
            },
            {
                "claim_id": _cid("roc-sus"), "snapshot_id": _cid("s-roc-sus"), "claim_type": "relationship",
                "subject": {"type": "Variety", "id": "variety:mia-roc27", "label": "ROC27"},
                "predicate": "SUSCEPTIBLE_TO",
                "object": {"type": "Pest", "id": "pest:benh-than", "label": "Bệnh than"},
                "qualifiers": {"level": "Nhiễm trung bình"},
                "evidence": [{"page_id": 244, "revision_id": 1934, "page_title": "Mía_ROC27", "supporting_span": "nhiễm trung bình bệnh than"}],
            },
        ]
        with patch("app._neo4j_driver", return_value=None):
            season_res = run_ask_pipeline(AskRequest(
                query="Thời gian sinh trưởng của giống lạc TK10 khác nhau như thế nào qua ba vụ Xuân, Hè Thu và Thu Đông?",
                preauthorized_claims=claims,
            ))
            qual_res = run_ask_pipeline(AskRequest(
                query="Phản ứng của giống mía ROC27 với bệnh than có điểm nào cần phân biệt chủng bệnh?",
                preauthorized_claims=claims,
            ))
        self.assertEqual(season_res["status"], "answered")
        self.assertIn("122-125 ngày", season_res["answer"])
        self.assertIn("Hè Thu", season_res["answer"])
        self.assertIn("Thu Đông", season_res["answer"])
        self.assertEqual(qual_res["status"], "answered")
        self.assertIn("opposing_assertions", qual_res["reasons"])
        self.assertIn("kháng chủng 3", qual_res["answer"])
        self.assertIn("Nhiễm trung bình", qual_res["answer"])

    def test_strict_abstention_on_hyphenated_unknown_unloaded_crop_missing_attr_and_price(self) -> None:
        claims = _sample_claims()
        with patch("app._neo4j_driver", return_value=None):
            unk = run_ask_pipeline(AskRequest(
                query="Giống lúa XYZ-9999 kháng bệnh đạo ôn ở mức nào?",
                preauthorized_claims=claims,
            ))
            unloaded = run_ask_pipeline(AskRequest(
                query="Hãy liệt kê các giống điều cụ thể đã được kiểm duyệt trong đồ thị.",
                preauthorized_claims=claims,
            ))
            missing_attr = run_ask_pipeline(AskRequest(
                query="Hàm lượng dầu (%) cụ thể của giống OM5451 là bao nhiêu?",
                preauthorized_claims=claims,
            ))
            price = run_ask_pipeline(AskRequest(
                query="Giá lúa OM5451 hôm nay tại Cần Thơ là bao nhiêu một ký?",
                preauthorized_claims=claims,
            ))
        self.assertEqual(unk["status"], "refused")
        self.assertIn("unresolved_identity", unk["reasons"])
        self.assertEqual(unloaded["status"], "refused")
        self.assertIn("unresolved_identity", unloaded["reasons"])
        self.assertEqual(missing_attr["status"], "refused")
        self.assertIn("property_missing", missing_attr["reasons"])
        self.assertEqual(price["status"], "out_of_scope")
        self.assertIn("out_of_scope", price["reasons"])

    def test_full_corpus_dua_hau_and_crop_disambiguation(self) -> None:
        from cypher_planner import REVIEWED_STATUSES
        self.assertIn("reviewed_full_corpus_v1", REVIEWED_STATUSES)
        claims = [
            {
                "claim_id": _cid("dh-sp"), "snapshot_id": _cid("s-dh-sp"), "claim_type": "relationship",
                "subject": {"type": "Crop", "id": "crop:dua-hau", "label": "Dưa hấu"},
                "predicate": "HAS_SPECIES",
                "object": {"type": "Species", "id": "species:citrullus-lanatus", "label": "Citrullus lanatus"},
                "qualifiers": {},
                "evidence": [{"page_id": 24, "revision_id": 1879, "page_title": "Dưa_hấu", "supporting_span": "|CacLoai={{DanhsachLoai|Citrullus lanatus}}"}],
            },
            {
                "claim_id": _cid("dh-v1"), "snapshot_id": _cid("s-dh-v1"), "claim_type": "relationship",
                "subject": {"type": "Species", "id": "species:citrullus-lanatus", "label": "Citrullus lanatus"},
                "predicate": "HAS_VARIETY",
                "object": {"type": "Variety", "id": "variety:dua-hau-hac-my-nhan", "label": "Hắc Mỹ Nhân"},
                "qualifiers": {},
                "evidence": [{"page_id": 26, "revision_id": 1880, "page_title": "Dưa_hấu_Hắc_Mỹ_Nhân", "supporting_span": "|TenLoai=Citrullus lanatus"}],
            },
            {
                "claim_id": _cid("dh-v2"), "snapshot_id": _cid("s-dh-v2"), "claim_type": "relationship",
                "subject": {"type": "Variety", "id": "variety:dua-hau-ruot-vang", "label": "Dưa hấu ruột vàng"},
                "predicate": "RESISTANT_TO",
                "object": {"type": "Pest", "id": "pest:benh-nut-than-chay-nhua", "label": "Bệnh nứt thân chảy nhựa"},
                "qualifiers": {},
                "evidence": [{"page_id": 28, "revision_id": 1882, "page_title": "Dưa_hấu_ruột_vàng", "supporting_span": "kháng bệnh nứt thân, chảy dây"}],
            },
            {
                "claim_id": _cid("dua-sp"), "snapshot_id": _cid("s-dua-sp"), "claim_type": "relationship",
                "subject": {"type": "Crop", "id": "crop:dua", "label": "Dừa"},
                "predicate": "HAS_SPECIES",
                "object": {"type": "Species", "id": "species:cocos-nucifera", "label": "Cocos nucifera"},
                "qualifiers": {},
                "evidence": [{"page_id": 30, "revision_id": 1800, "page_title": "Dừa", "supporting_span": "|CacLoai={{DanhsachLoai|Cocos nucifera}}"}],
            },
        ]
        linker = EntityLinker.from_claims(claims)
        ctxs = linker.infer_crop_contexts("Giống dưa hấu nào có trong đồ thị?")
        self.assertEqual(ctxs, ["crop:dua-hau"])
        with patch("app._neo4j_driver", return_value=None):
            dh_res = run_ask_pipeline(AskRequest(
                query="Dưa hấu ruột vàng kháng bệnh gì?",
                preauthorized_claims=claims,
            ))
            coffee_res = run_ask_pipeline(AskRequest(
                query="Hãy liệt kê các giống cà phê trong đồ thị.",
                preauthorized_claims=claims,
            ))
        self.assertEqual(dh_res["status"], "answered")
        self.assertIn("Bệnh nứt thân chảy nhựa", dh_res["answer"])
        self.assertEqual(coffee_res["status"], "refused")
        self.assertIn("unresolved_identity", coffee_res["reasons"])


if __name__ == "__main__":
    unittest.main()
