"""One selected run context for week-11 acceptance.

The acceptance tool must grade the target it was asked to grade. A pinned image
digest alone is not enough: the endpoint, database, compose project, study
identity and schema state all decide what the checks mean. This module makes
that context explicit, validates it, and compares it with the observed
environment before any product check runs.

A canonical context is the frozen demo. Alternate contexts are how a candidate
is selected without letting the canonical stack certify it. A mismatch is a
setup error, never a product failure.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

REPO_ROOT = Path(__file__).resolve().parents[3]

HEX64 = re.compile(r"^[0-9a-f]{64}$")
HEX32 = re.compile(r"^[0-9a-f]{32}$")

REQUIRED_FIELDS = (
    "image",
    "asker_md5",
    "base_url",
    "database",
    "project",
    "user",
    "password_file",
    "schema_requires_flags",
    "study_sha256",
    "package_root",
    "mini_study_root",
    "expected_store_counts",
    "expected_graph_claims",
    "ask_surface",
    "ask_exit",
)

OPTIONAL_FIELDS = (
    "approved_set_sha256",
    "active_generation",
)


@dataclass(frozen=True)
class RunContext:
    image: str
    asker_md5: str
    base_url: str
    database: str
    project: str
    user: str
    password_file: str
    schema_requires_flags: bool
    study_sha256: str
    package_root: str
    mini_study_root: str
    expected_store_counts: tuple[int, int, int, int]
    expected_graph_claims: int
    ask_surface: tuple[tuple[str, str, int], ...]
    ask_exit: int
    approved_set_sha256: str | None = None
    active_generation: str | None = None


def canonical_context() -> RunContext:
    """The frozen week-11 demo target, read from the live stack on 2026-11-17."""
    home = Path.home()
    generated = home / "Study" / "Thesis" / "generated"
    return RunContext(
        image="sha256:49ae780e68b5c5492fc2659c61c83447d5096b5c23f7f40609ca4d1c2253bda9",
        asker_md5="2f264f804ee52a455bbde82be61348bb",
        base_url="http://127.0.0.1:8080",
        database="wikicrop",
        project="wikicrop-week11",
        user="WikiCropAdmin",
        password_file=str(REPO_ROOT / "deploy" / "private" / "sysop.txt"),
        schema_requires_flags=False,
        study_sha256="71fbbc7e54cc0f13459be529500f17406b72c267ffc35b33b9cd88ad2bb094f1",
        package_root=str(generated / "week11-demo-package-2026-11-16"),
        mini_study_root=str(generated / "week11-mini-study-v2-2026-11-16"),
        expected_store_counts=(865, 45, 45, 4),
        expected_graph_claims=4,
        ask_surface=(
            ("om5451-parents", "answered", 2),
            ("omcs2000-parents", "answered", 2),
            ("om5451-growth-duration", "refused", 0),
            ("jasmine85-descendant-under-100-days-blast-resistance", "partial", 1),
            ("jasmine85-parents", "refused", 0),
            ("om5451-market-price", "out_of_scope", 0),
        ),
        ask_exit=1,
    )


def _require_text(mapping: dict[str, Any], field: str) -> str:
    value = mapping.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"context field {field} must be a non-empty string")
    return value.strip()


def _require_digest(mapping: dict[str, Any], field: str, pattern: re.Pattern[str]) -> str:
    value = _require_text(mapping, field)
    if not pattern.match(value):
        raise ValueError(f"context field {field} must be a lowercase hex digest")
    return value


def _require_int(mapping: dict[str, Any], field: str, minimum: int = 0) -> int:
    value = mapping.get(field)
    if type(value) is not int or value < minimum:
        raise ValueError(f"context field {field} must be an integer >= {minimum}")
    return value


def context_from_mapping(mapping: dict[str, Any]) -> RunContext:
    if not isinstance(mapping, dict):
        raise ValueError("context must be a JSON object")
    missing = [field for field in REQUIRED_FIELDS if field not in mapping]
    if missing:
        raise ValueError("context is missing: " + ", ".join(missing))
    unknown = sorted(set(mapping) - set(REQUIRED_FIELDS) - set(OPTIONAL_FIELDS))
    if unknown:
        raise ValueError("context has unknown fields: " + ", ".join(unknown))

    parsed = urlsplit(_require_text(mapping, "base_url"))
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("context field base_url must be an http(s) URL")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("context field base_url must not carry a path, query or fragment")
    base_url = f"{parsed.scheme}://{parsed.netloc}"

    counts = mapping.get("expected_store_counts")
    if (
        not isinstance(counts, list)
        or len(counts) != 4
        or any(type(value) is not int or value < 0 for value in counts)
    ):
        raise ValueError("context field expected_store_counts must be four integers")

    surface = mapping.get("ask_surface")
    if not isinstance(surface, list) or not surface:
        raise ValueError("context field ask_surface must be a non-empty list")
    parsed_surface = []
    for row in surface:
        if (
            not isinstance(row, list)
            or len(row) != 3
            or not isinstance(row[0], str)
            or not row[0]
            or not isinstance(row[1], str)
            or type(row[2]) is not int
            or row[2] < 0
        ):
            raise ValueError("each ask_surface row must be [id, status, citations]")
        parsed_surface.append((row[0], row[1], row[2]))

    image = _require_text(mapping, "image")
    image_digest = image[len("sha256:"):] if image.startswith("sha256:") else image
    if not HEX64.match(image_digest):
        raise ValueError("context field image must be a sha256 digest")
    _require_digest(mapping, "study_sha256", HEX64)
    _require_digest(mapping, "asker_md5", HEX32)
    for field in ("approved_set_sha256",):
        if mapping.get(field) is not None:
            _require_digest(mapping, field, HEX64)
    if mapping.get("active_generation") is not None:
        _require_digest(mapping, "active_generation", HEX64)

    return RunContext(
        image=_require_text(mapping, "image"),
        asker_md5=_require_text(mapping, "asker_md5"),
        base_url=base_url,
        database=_require_text(mapping, "database"),
        project=_require_text(mapping, "project"),
        user=_require_text(mapping, "user"),
        password_file=_require_text(mapping, "password_file"),
        schema_requires_flags=bool(mapping.get("schema_requires_flags")),
        study_sha256=_require_text(mapping, "study_sha256"),
        package_root=_require_text(mapping, "package_root"),
        mini_study_root=_require_text(mapping, "mini_study_root"),
        expected_store_counts=tuple(counts),
        expected_graph_claims=_require_int(mapping, "expected_graph_claims"),
        ask_surface=tuple(parsed_surface),
        ask_exit=_require_int(mapping, "ask_exit"),
        approved_set_sha256=mapping.get("approved_set_sha256"),
        active_generation=mapping.get("active_generation"),
    )


def load_context(path: str | Path) -> RunContext:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read context {path}: {error}") from error
    return context_from_mapping(data)


def context_to_mapping(context: RunContext) -> dict[str, Any]:
    return {
        "image": context.image,
        "asker_md5": context.asker_md5,
        "base_url": context.base_url,
        "database": context.database,
        "project": context.project,
        "user": context.user,
        "password_file": context.password_file,
        "schema_requires_flags": context.schema_requires_flags,
        "study_sha256": context.study_sha256,
        "package_root": context.package_root,
        "mini_study_root": context.mini_study_root,
        "expected_store_counts": list(context.expected_store_counts),
        "expected_graph_claims": context.expected_graph_claims,
        "ask_surface": [list(row) for row in context.ask_surface],
        "ask_exit": context.ask_exit,
        "approved_set_sha256": context.approved_set_sha256,
        "active_generation": context.active_generation,
    }


def binding_mismatches(context: RunContext, observed: dict[str, Any]) -> list[str]:
    """Return every way the observed environment differs from the selection.

    All four bindings are required. A canonical environment left running as a
    decoy therefore cannot satisfy an alternate context, and the caller must
    treat any mismatch as a setup error rather than a product failure.
    """
    problems: list[str] = []
    expected = {
        "image": context.image,
        "base_url": context.base_url.rstrip("/"),
        "database": context.database,
        "project": context.project,
        "user": context.user,
        "password_file": context.password_file,
    }
    required = ("image", "base_url", "database", "project")
    missing = [key for key in required if key not in observed]
    if missing:
        problems.append("observed environment is missing: " + ", ".join(sorted(missing)))
    # Credential handles are inputs, not environment observations. They are
    # compared only when the observer supplies them, and always by
    # credential_mismatches() against explicit overrides.
    for key in ("image", "base_url", "database", "project", "user", "password_file"):
        if key not in observed:
            continue
        actual = observed[key]
        if not isinstance(actual, str):
            problems.append(f"{key} is not a string")
            continue
        if key == "base_url":
            actual = actual.rstrip("/")
        expected_value = expected.get(key)
        if expected_value is not None and actual != expected_value:
            problems.append(f"{key}: selected {expected_value} observed {actual}")
    return problems


def credential_mismatches(
    context: RunContext,
    user: str | None,
    password_file: str | None,
) -> list[str]:
    """Refuse a CLI override that would authenticate outside the selection."""
    problems: list[str] = []
    if user is not None and user != context.user:
        problems.append(f"user: selected {context.user} override {user}")
    if password_file is not None and password_file != context.password_file:
        problems.append(
            f"password_file: selected {context.password_file} override {password_file}"
        )
    return problems


def receipt_inputs(context: RunContext, observed: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "selection": context_to_mapping(context),
        "observed": observed or {},
    }
