"""FastAPI GraphRAG Assistant Service (/healthz, /readyz, /ask)."""

from __future__ import annotations

import json
import os
import time
from collections import defaultdict, deque
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

try:
    from neo4j import GraphDatabase
    from neo4j.exceptions import DriverError, Neo4jError
except ImportError:  # Allow unit testing on host without neo4j wheel installed
    GraphDatabase = None  # type: ignore[assignment]
    GRAPH_ERRORS = (OSError,)
else:
    GRAPH_ERRORS = (DriverError, Neo4jError, OSError)

from composer import build_suggestions, compose_with_optional_llm
from cypher_planner import (
    OUT_OF_SCOPE_PATTERNS,
    SpeciesScopeLimit,
    load_neo4j_reviewed_claims,
    merge_release_and_neo4j_claims,
    plan_query,
    retrieve_graph_evidence,
    species_scope,
)
from entity_linker import EntityLinker, normalize_key
from text_rag import TextRetriever

app = FastAPI(title="WikiCrop GraphRAG Assistant", version="1.0.0")

# Bounded conversation & rate state (in-memory only, max 5 turns, max 1000 tracked keys)
MAX_TRACKED_KEYS = 1000
CONVERSATION_TURNS: dict[tuple[str, str], deque[dict[str, Any]]] = defaultdict(lambda: deque(maxlen=5))
RATE_WINDOW: dict[str, deque[float]] = defaultdict(deque)


def _bound_store(store: dict[Any, Any], key: Any) -> None:
    if key not in store and len(store) >= MAX_TRACKED_KEYS:
        store.pop(next(iter(store)), None)


class AskRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    conversation_id: str | None = Field(default=None, max_length=128)
    locale: str = Field(default="vi", max_length=16)
    page_context: dict[str, Any] | None = None
    mode: str = Field(default="graphrag")  # "graphrag" (A1) | "text_only" (A0)
    use_llm: bool = False  # The public MediaWiki handler supplies its own default.
    wiki_base: str = ""
    release: dict[str, Any] | None = None
    # MediaWiki in-process CurrentEvidenceGate passes preauthorized reader-scoped claims/text
    preauthorized_claims: list[dict[str, Any]] | None = None
    preauthorized_texts: list[dict[str, Any]] | None = None
    authorized_revisions: list[dict[str, Any]] | None = None
    actor_key: str = "reader"


def _neo4j_driver():
    if GraphDatabase is None:
        return None
    uri = os.environ.get("NEO4J_URI", "").strip()
    user = os.environ.get("NEO4J_USER", "neo4j").strip()
    pwd = os.environ.get("NEO4J_PASSWORD", "").strip()
    if not uri or not pwd:
        return None
    return GraphDatabase.driver(uri, auth=(user, pwd), connection_timeout=3, connection_acquisition_timeout=3)


def _neo4j_database() -> str:
    return os.environ.get("NEO4J_DATABASE", "neo4j").strip() or "neo4j"


def _load_active_claims_from_neo4j(limit: int = 500) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    driver = _neo4j_driver()
    if driver is None:
        return [], {"release_id": None, "stale": False, "source": "none"}
    active_key = os.environ.get("WIKIKG_NEO4J_ACTIVE_KEY", "wikikg.reviewed-projection.active.v1")
    query = """
    MATCH (active:WikiKGReviewedProjectionActive {key: $active_key})
    MATCH (gen:WikiKGReviewedProjectionGeneration {generation: active.generation, state: 'ready'})
    OPTIONAL MATCH (claim:WikiKGReviewedProjectionClaim {generation: gen.generation})
    RETURN active.generation AS generation,
           gen.source_watermark AS watermark,
           collect(claim.claim_json)[0..$limit] AS claim_jsons
    """
    try:
        with driver.session(database=_neo4j_database(), default_access_mode="READ") as session:
            rec = session.run(query, active_key=active_key, limit=limit).single()
            if not rec:
                return [], {"release_id": None, "stale": False, "source": "neo4j-empty"}
            claims = [json.loads(raw) for raw in (rec.get("claim_jsons") or []) if raw]
            return claims, {
                "release_id": rec.get("generation"),
                "stale": False,
                "source": "neo4j",
            }
    finally:
        driver.close()


def _check_rate_limit(actor_key: str, limit_per_minute: int = 120) -> bool:
    now = time.monotonic()
    _bound_store(RATE_WINDOW, actor_key)
    q = RATE_WINDOW[actor_key]
    while q and now - q[0] > 60.0:
        q.popleft()
    if len(q) >= limit_per_minute:
        return False
    q.append(now)
    return True


def run_ask_pipeline(req: AskRequest) -> dict[str, Any]:
    started = time.perf_counter()
    if not _check_rate_limit(req.actor_key):
        return {
            "status": "refused",
            "answer": "Yêu cầu vượt giới hạn tần suất; vui lòng thử lại sau giây lát.",
            "citations": [],
            "release": req.release or {"release_id": None, "stale": False},
            "reasons": ["rate_limited"],
            "diagnostics": {},
            "graph": {"claim_ids": [], "entities": []},
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "generator": "none",
        }

    release_info = req.release or {"release_id": None, "stale": False}
    if release_info.get("stale") is True:
        return {
            "status": "refused",
            "answer": "Phiên bản đồ thị hiện hành đã cũ so với lịch sử duyệt mới nhất và không thể dùng cho kết luận hiện thời.",
            "citations": [],
            "release": release_info,
            "reasons": ["stale_release"],
            "diagnostics": {},
            "graph": {"claim_ids": [], "entities": []},
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "generator": "none",
        }

    if req.preauthorized_claims is not None:
        claims = list(req.preauthorized_claims)
    else:
        try:
            claims, neo4j_release = _load_active_claims_from_neo4j()
            if not release_info.get("release_id"):
                release_info = neo4j_release
        except Exception:
            return {
                "status": "error",
                "answer": "Dịch vụ đồ thị tạm thời không sẵn sàng.",
                "citations": [],
                "release": release_info,
                "reasons": ["dependency_unavailable"],
                "diagnostics": {},
                "graph": {"claim_ids": [], "entities": []},
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "generator": "none",
            }

    linker = EntityLinker.from_claims(claims)
    # Restore last resolved subject entities from bounded conversation history on follow-up turns.
    # If conversation history exists and the user did not explicitly reference "trang này"/"bài này",
    # resolve explicit query mentions first so multi-turn follow-ups stay on the discussed variety
    # instead of snapping back to page_context.
    conv_id = (req.actor_key, req.conversation_id) if req.conversation_id else None
    q_norm = normalize_key(req.query)
    explicit_page_ref = ("trang nay" in q_norm) or ("bai nay" in q_norm)
    has_history = bool(conv_id and CONVERSATION_TURNS.get(conv_id))
    if has_history and not explicit_page_ref:
        plan = plan_query(req.query, linker, page_context=None)
    else:
        plan = plan_query(req.query, linker, page_context=req.page_context)

    if (
        plan.get("in_scope")
        and not plan.get("is_catalog")
        and not plan.get("is_compare")
        and not plan.get("is_broad_search")
        and not plan.get("subjects")
        and has_history
        and not explicit_page_ref
    ):
        prev = CONVERSATION_TURNS[conv_id][-1]
        if prev.get("release_id") == release_info.get("release_id"):
            for eid in prev.get("entity_ids", []):
                if eid in linker.entities:
                    ent = linker.entities[eid]
                    if ent["entity_type"] in ("Crop", "Variety"):
                        plan["subjects"].append(ent)
                    elif not plan.get("targets"):
                        plan["targets"].append(ent)
        if not plan.get("subjects") and req.page_context:
            plan = plan_query(req.query, linker, page_context=req.page_context)

    scope = None
    neo4j_enriched = False
    graph_failure = None
    source = "authorized_claims" if req.preauthorized_claims is not None else "reviewed_projection"
    query_text = " ".join(req.query.split())
    # A scientific name or Taxonomy/Breeder/Ancestor node may occur in Neo4j but not in MediaWiki's 4-type release.
    check_hierarchy = plan.get("in_scope") or (
        0 < len(query_text) <= 600 and not any(p.search(query_text) for p in OUT_OF_SCOPE_PATTERNS)
    )
    if req.preauthorized_claims is not None and req.mode == "graphrag" and check_hierarchy:
        try:
            driver = _neo4j_driver()
            if driver is not None:
                with driver, driver.session(database=_neo4j_database(), default_access_mode="READ") as session:
                    if req.authorized_revisions:
                        neo4j_claims = load_neo4j_reviewed_claims(session, req.authorized_revisions)
                        if neo4j_claims:
                            claims = merge_release_and_neo4j_claims(claims, neo4j_claims)
                            neo4j_enriched = True
                            linker = EntityLinker.from_claims(claims)
                            if has_history and not explicit_page_ref:
                                plan = plan_query(req.query, linker, page_context=None)
                            else:
                                plan = plan_query(req.query, linker, page_context=req.page_context)
                    scope = species_scope(session, req.query, plan, claims, authorized_revisions=req.authorized_revisions)
            elif os.environ.get("NEO4J_URI", "").strip():
                graph_failure = "dependency_unavailable"
        except SpeciesScopeLimit:
            graph_failure = "limits"
        except GRAPH_ERRORS:
            graph_failure = "dependency_unavailable"
        if scope is not None and not plan.get("in_scope"):
            plan = plan_query(req.query, linker, page_context=req.page_context, known_hierarchy=True)

    if graph_failure or not plan.get("in_scope"):
        composed = compose_with_optional_llm(
            query=req.query,
            status="refused",
            claims=[],
            text_hits=[],
            reasons=[graph_failure or str(plan.get("reason") or "out_of_scope")],
            diagnostics={},
            mode=req.mode,
            wiki_base=req.wiki_base,
        )
        return {
            **composed,
            "mode": req.mode,
            "suggestions": build_suggestions(
                status=composed["status"],
                claims=[],
                all_claims=claims,
                diagnostics={},
            ),
            "release": release_info,
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }

    retriever = (
        TextRetriever(req.preauthorized_texts)
        if req.preauthorized_texts is not None
        else TextRetriever.from_claims(claims)
    )

    if req.mode == "text_only":
        hits = retriever.search(req.query, top_k=4)
        composed = compose_with_optional_llm(
            query=req.query,
            status="answered" if hits else "refused",
            claims=[],
            text_hits=hits,
            reasons=[] if hits else ["empty_result"],
            diagnostics={},
            mode="text_only",
            wiki_base=req.wiki_base,
        )
        return {
            **composed,
            "mode": "text_only",
            "suggestions": build_suggestions(
                status=composed["status"],
                claims=[],
                all_claims=claims,
                diagnostics={},
            ),
            "release": release_info,
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }

    retrieval = retrieve_graph_evidence(plan, claims, scope=scope)
    retrieval["diagnostics"]["retrieval_source"] = "species_neo4j" if (scope is not None or neo4j_enriched) else source
    api_base = os.environ.get("ASSISTANT_MODEL_API_BASE", "").strip()
    provider = os.environ.get("ASSISTANT_MODEL_PROVIDER", "").strip()
    if api_base:
        api_key = os.environ.get("ASSISTANT_MODEL_API_KEY", "").strip()
    else:
        api_key = os.environ.get("ASSISTANT_MODEL_API_KEY", "").strip() or os.environ.get("GEMINI_API_KEY", "").strip()
    model = os.environ.get("ASSISTANT_MODEL_NAME", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    composed = compose_with_optional_llm(
        query=req.query,
        status=retrieval["status"],
        claims=retrieval["claims"],
        text_hits=[],
        reasons=retrieval["reasons"],
        diagnostics=retrieval["diagnostics"],
        mode="graphrag",
        wiki_base=req.wiki_base,
        use_llm=req.use_llm,
        api_key=api_key,
        model=model,
        api_base=api_base,
        provider=provider,
        session_id=req.conversation_id or "",
    )

    if conv_id and composed["graph"]["entities"]:
        _bound_store(CONVERSATION_TURNS, conv_id)
        CONVERSATION_TURNS[conv_id].append({
            "release_id": release_info.get("release_id"),
            "entity_ids": composed["graph"]["entities"][:5],
        })

    suggestions = build_suggestions(
        status=composed["status"],
        claims=retrieval["claims"],
        all_claims=claims,
        diagnostics=retrieval["diagnostics"],
    )

    return {
        **composed,
        "mode": "graphrag",
        "suggestions": suggestions,
        "release": release_info,
        "latency_ms": int((time.perf_counter() - started) * 1000),
    }


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "service": "wikikg-assistant"}


@app.get("/readyz")
def readyz() -> dict[str, Any]:
    driver = _neo4j_driver()
    if driver is None:
        return {"ready": True, "mode": "preauthorized-ready", "neo4j": "unconfigured"}
    try:
        with driver.session(database=_neo4j_database(), default_access_mode="READ") as session:
            session.run("RETURN 1").consume()
        return {"ready": True, "mode": "neo4j-connected", "neo4j": "ok"}
    except Exception as error:
        raise HTTPException(status_code=503, detail=f"Neo4j unavailable: {type(error).__name__}")
    finally:
        driver.close()


@app.post("/ask")
def ask(request: AskRequest) -> dict[str, Any]:
    return run_ask_pipeline(request)
