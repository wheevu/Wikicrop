"""Build a private, offline source-inspection demo from an allowlisted SQL slice.

No SQL execution, model calls, review decisions, graph writes or held-out discovery.
Only allowlisted text rows are decoded. The frozen worker remains unchanged.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.util
import json
import os
import re
import stat
import sys
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXTENSION = HERE.parents[1]
REPO = EXTENSION.parents[1]
sys.path.insert(0, str(EXTENSION / "tools"))
from real_data_smoke import SqlValueParser, decode  # noqa: E402

# Already exposed development pages only. Not a general corpus discovery tool.
ALLOWED = ("Lúa", "Lúa_OM5451", "Lúa_OMCS2000", "Lúa_RVT")
MAX_SQL_LINE = 16 * 1024 * 1024
MAX_SOURCE_BYTES = 2 * 1024 * 1024
MAX_HTML_BYTES = 32 * 1024 * 1024


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def rows(path: Path, wanted: str, ids: set[int] | None = None):
    """Read phpMyAdmin's one-tuple-per-line format, refusing unsupported layouts.

    Filtering first IDs before tokenization keeps unrelated article bodies opaque.
    Database identity must come from USE or the export's database comment.
    """
    active = None
    columns = []
    database = None
    with path.open(encoding="utf-8", errors="strict") as stream:
        while True:
            raw = stream.readline(MAX_SQL_LINE + 1)
            if not raw:
                break
            if len(raw) > MAX_SQL_LINE:
                raise ValueError("SQL line exceeds the supported size limit")
            line = raw.strip()
            db = re.match(r"^USE `([^`]+)`;", line)
            comment = re.match(r"^-- (?:Cơ sở dữ liệu|Database): `([^`]+)`", line)
            if db or comment:
                database = (db or comment).group(1)
            header = re.fullmatch(r"INSERT INTO `([^`]+)` \((.+)\) VALUES", line)
            if header:
                if active == wanted:
                    raise ValueError("Unterminated SQL target table")
                active = header.group(1)
                columns = re.findall(r"`([^`]+)`", header.group(2))
                if active == wanted and (not columns or len(set(columns)) != len(columns)):
                    raise ValueError("Invalid or duplicate SQL columns")
                continue
            if line.startswith("INSERT INTO"):
                active = None
                if line.startswith(f"INSERT INTO `{wanted}`"):
                    raise ValueError("Unsupported SQL INSERT layout; expected one tuple per line")
            if active != wanted:
                if line.endswith(";"):
                    active = None
                continue
            if not line:
                continue
            if database != "mediawiki_new1":
                raise ValueError("Expected explicit mediawiki_new1 database identity")
            first = re.match(r"^\((\d+),", line)
            if not first or not line.endswith(("),", ");")):
                raise ValueError("Unsupported SQL tuple layout")
            terminal = line.endswith(";")
            if ids is None or int(first.group(1)) in ids:
                try:
                    values = SqlValueParser.parse_values(line[:-1])
                except ValueError:
                    raise ValueError(f"Invalid SQL tuple in {wanted}") from None
                if len(values) != len(columns):
                    raise ValueError("SQL tuple width does not match INSERT columns")
                yield dict(zip(columns, values))
            if terminal:
                active = None
    if active == wanted:
        raise ValueError("Unterminated SQL target table")


def unique(items, key):
    result = {}
    for item in items:
        identity = item[key]
        if identity in result:
            raise ValueError(f"Duplicate {key}")
        result[identity] = item
    return result


def extract_sources(path: Path) -> list[dict]:
    selected = [r for r in rows(path, "page")
                if decode(r["page_title"]) in ALLOWED and r["page_namespace"] == 0]
    pages = unique(selected, "page_title")
    if set(decode(k) for k in pages) != set(ALLOWED):
        raise ValueError("Missing an allowlisted development page")
    revisions = {int(p["page_latest"]) for p in pages.values()}
    revs = unique(rows(path, "revision", revisions), "rev_id")
    roles = [r["role_id"] for r in rows(path, "slot_roles") if decode(r["role_name"]) == "main"]
    models = [r["model_id"] for r in rows(path, "content_models") if decode(r["model_name"]) == "wikitext"]
    if len(roles) != 1 or len(models) != 1:
        raise ValueError("Expected explicit unique main slot and wikitext model")
    slot_rows = [s for s in rows(path, "slots", revisions) if s["slot_role_id"] == roles[0]]
    slots = unique(slot_rows, "slot_revision_id")
    content_ids = {int(s["slot_content_id"]) for s in slots.values()}
    contents = unique(rows(path, "content", content_ids), "content_id")
    text_ids = set()
    for content in contents.values():
        address = decode(content["content_address"])
        if content["content_model"] != models[0] or not re.fullmatch(r"tt:\d+", address):
            raise ValueError("Expected main wikitext content stored as tt:<id>")
        text_ids.add(int(address[3:]))
    texts = unique(rows(path, "text", text_ids), "old_id")
    sources = []
    for title in ALLOWED:
        page = next(p for p in pages.values() if decode(p["page_title"]) == title)
        revision = int(page["page_latest"])
        rev = revs.get(revision)
        if page["page_is_redirect"] or not rev or rev["rev_deleted"] or rev["rev_page"] != page["page_id"]:
            raise ValueError("Redirect, hidden or mismatched source revision")
        content = contents[slots[revision]["slot_content_id"]]
        body = texts[int(decode(content["content_address"])[3:])]
        if decode(body["old_flags"]) not in ("utf-8", ""):
            raise ValueError("Compressed or external source text is not supported")
        raw_text = body["old_text"]
        if not isinstance(raw_text, (str, bytes)):
            raise ValueError("Missing source text")
        text = raw_text.decode("utf-8", errors="strict") if isinstance(raw_text, bytes) else str(raw_text)
        if not text.strip() or len(text.encode("utf-8")) > MAX_SOURCE_BYTES:
            raise ValueError("Empty or oversized source text")
        sources.append({"title": title.replace("_", " "), "page_id": int(page["page_id"]),
                        "revision_id": revision, "content_hash": digest(text),
                        "kind": "species" if title == "Lúa" else "variety",
                        "crop": "Lúa", "text": text, "wikitext": text,
                        "url": "https://wikicrop.lab.io.vn/wikicrop/index.php?oldid=" + str(revision)})
    return sources


def extract_claims(pages: list[dict]) -> dict:
    spec = importlib.util.spec_from_file_location("rice_frozen_worker", EXTENSION / "bin/kg_worker.py")
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    entities = [worker.heuristic_entity(page) for page in pages]
    return worker.create_candidate_claims(entities, pages, extraction_method="rules",
                                          extractor_version=worker.EXTRACTOR_VERSION)


def verified_claims(document: dict, pages: list[dict]) -> list[dict]:
    """Only expose claims whose entire evidence is an exact source span.

    Traceability is checked here, not semantic validity or agricultural truth.
    Page/title-only evidence remains in the private extraction artifact.
    """
    sources = {p["page_id"]: p for p in pages}
    if len(sources) != len(pages) or any(digest(p["text"]) != p["content_hash"] for p in pages):
        raise ValueError("Duplicate source identity or changed source content")
    verified = []
    for claim in document["claims"]:
        if not claim["traceability_complete"] or not claim["evidence"]:
            continue
        if any(e["location_type"] != "source_span" for e in claim["evidence"]):
            continue
        for evidence in claim["evidence"]:
            page = sources.get(evidence["page_id"])
            if (not page or any(evidence[k] != page[k] for k in ("revision_id", "content_hash"))
                    or evidence["page_title"] != page["title"]):
                raise ValueError("Evidence source identity mismatch")
            subject = claim["subject"]
            if subject["type"] == "Variety" and (page["kind"] != "variety"
                    or page["title"] != "Lúa " + subject["id"]):
                raise ValueError("Variety subject does not match its evidence source")
            start, end = evidence["source_offset_start"], evidence["source_offset_end"]
            if not 0 <= start < end <= len(page["text"]):
                raise ValueError("Evidence offset outside source")
            span = page["text"][start:end]
            if span != evidence["supporting_span"] or digest(span) != evidence["span_hash"]:
                raise ValueError("Evidence span mismatch")
        verified.append(claim)
    return verified


def _folded_tokens(value: str) -> list[str]:
    """Fold Vietnamese diacritics and punctuation for span support checks."""
    folded = unicodedata.normalize("NFD", value.casefold())
    folded = "".join(ch for ch in folded if unicodedata.category(ch) != "Mn")
    return [token for token in re.split(r"[^a-z0-9]+", folded) if token]


def _contains_all(haystack: list[str], value: str) -> bool:
    required = _folded_tokens(value)
    return bool(required) and all(token in haystack for token in required)


def _object_tokens(value: str) -> list[str]:
    tokens = _folded_tokens(value)
    # "Bệnh đạo ôn" and "Sâu cuốn lá" are often quoted without the head noun.
    if len(tokens) > 1 and tokens[0] in {"benh", "sau"}:
        return tokens[1:]
    return tokens


def presentation_reason(claim: dict, sources: dict) -> str | None:
    """Refuse a candidate whose quote does not support every displayed part.

    This is a presentation gate, not an agricultural verdict. It rejects
    table-row crop claims whose subject is another variety, and any claim whose
    object, value or qualifier tokens are absent from the exact quote.
    """
    subject = claim["subject"]
    evidence = claim.get("evidence") or []
    for item in evidence:
        page = sources.get(item.get("page_id"))
        if not page:
            return "source_missing"
        span_tokens = _folded_tokens(item.get("supporting_span", ""))
        if subject["type"] == "Variety":
            if page["kind"] != "variety" or page["title"] != "Lúa " + subject["id"]:
                return "subject_source"
        elif subject["type"] == "Crop":
            if claim["predicate"] == "HAS_VARIETY":
                obj = claim.get("object") or {}
                if page["title"] != "Lúa " + obj.get("id", ""):
                    return "membership_source"
                if (not _contains_all(span_tokens, subject["id"])
                        or not _contains_all(span_tokens, obj.get("id", ""))):
                    return "membership_span"
            else:
                if page["title"] != subject["id"]:
                    return "subject_source"
                if item.get("supporting_span", "").lstrip().startswith("|"):
                    return "crop_table_row"
                if not _contains_all(span_tokens, subject["id"]):
                    return "subject_not_in_span"
        else:
            return "unknown_subject"
        if claim.get("object"):
            if not all(token in span_tokens for token in _object_tokens(claim["object"]["id"])):
                return "object_not_in_span"
        elif not _contains_all(span_tokens, claim.get("value", "")):
            return "value_not_in_span"
        for value in (claim.get("qualifiers") or {}).values():
            if not _contains_all(span_tokens, value):
                return "qualifier_not_in_span"
    return None


def presentation_claims(document: dict, pages: list[dict]) -> tuple[list[dict], dict]:
    """Keep only candidates whose exact quote supports the displayed graph."""
    sources = {p["page_id"]: p for p in pages}
    verified = verified_claims(document, pages)
    kept, excluded = [], {}
    for claim in verified:
        reason = presentation_reason(claim, sources)
        if reason:
            excluded[reason] = excluded.get(reason, 0) + 1
        else:
            kept.append(claim)
    missing = len(document["claims"]) - len(verified)
    if missing:
        excluded["missing_span"] = excluded.get("missing_span", 0) + missing
    excluded["total"] = sum(value for key, value in excluded.items() if key != "total")
    return kept, excluded


def package(pages: list[dict], claims: dict, dump_hash: str) -> dict:
    root = next(p for p in pages if p["title"] == "Lúa")
    # Links displayed as examples or hidden in comments are not active wiki links.
    link_text = re.sub(r"<!--.*?(?:-->|$)", "", root["text"], flags=re.S)
    link_text = re.sub(r"<(nowiki|pre|source|syntaxhighlight|code)\b[^>]*/\s*>", "", link_text, flags=re.I)
    link_text = re.sub(r"<(nowiki|pre|source|syntaxhighlight|code)\b[^>]*>.*?(?:</\1\s*>|$)",
                       "", link_text, flags=re.S | re.I)
    links = {m.group(1).split("#")[0].replace("_", " ").strip()
             for m in re.finditer(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]", link_text)}
    displayed, excluded = presentation_claims(claims, pages)
    return {"version": 1, "source_kind": "provided_sql", "dump_sha256": dump_hash,
            "extractor_version": claims["metadata"]["extractor_version"],
            "review_status": "pending", "pages": pages,
            "claims": displayed,
            "excluded_counts": excluded,
            "linkage": [{"title": p["title"], "linked_from_root": p["title"] in links}
                        for p in pages if p["kind"] == "variety"],
            "extraction_count": len(claims["claims"])}


def render(data: dict) -> str:
    script = "\n".join((HERE / name).read_text() for name in ("questions.js", "graph.js", "app.js"))
    style = (HERE / "style.css").read_text()
    payload = json.dumps(data, ensure_ascii=False).replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    def csp_hash(value):
        return "'sha256-" + base64.b64encode(hashlib.sha256(value.encode()).digest()).decode() + "'"
    policy = f"default-src 'none'; script-src {csp_hash(script)}; style-src {csp_hash(style)}; img-src 'none'; connect-src 'none'; base-uri 'none'; form-action 'none'"
    replacements = {"POLICY": policy, "STYLE": style, "DATA": payload, "SCRIPT": script}
    return re.sub(r"__(POLICY|STYLE|DATA|SCRIPT)__", lambda match: replacements[match.group(1)],
                  (HERE / "index.html").read_text())


def build(dump: Path, output: Path) -> dict:
    output = output.expanduser().absolute()
    if output.is_relative_to(REPO) or output.is_symlink() or output.exists():
        raise ValueError("Choose a new private output directory outside the checkout")
    # Resolve parent to reject symlink routes back into the checkout.
    if output.parent.resolve().is_relative_to(REPO):
        raise ValueError("Output must stay outside the checkout")
    initial = dump.stat()
    if dump.is_symlink() or not stat.S_ISREG(initial.st_mode):
        raise ValueError("Expected a regular, non-symlink SQL dump")
    def fingerprint():
        info = dump.stat()
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    before = fingerprint()
    def hash_dump():
        sha = hashlib.sha256()
        with dump.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                sha.update(block)
        return sha.hexdigest()
    initial_hash = hash_dump()
    pages = extract_sources(dump)
    claims = extract_claims(pages)
    if hash_dump() != initial_hash or fingerprint() != before:
        raise ValueError("SQL dump changed during extraction; use an unchanged snapshot")
    data = package(pages, claims, initial_hash)
    html = render(data)
    if len(html.encode("utf-8")) > MAX_HTML_BYTES:
        raise ValueError("Compiled demo exceeds the supported size limit")
    output.mkdir(mode=0o700)
    for name, content in (("index.html", html),
                          ("candidate_claims.json", json.dumps(claims, ensure_ascii=False, indent=2)),
                          ("source-package.json", json.dumps(data, ensure_ascii=False, indent=2))):
        with os.fdopen(os.open(output / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as stream:
            stream.write(content)
    receipt = {"pages": len(pages), "candidate_claims": len(claims["claims"]),
               "displayed_claims": len(data["claims"]), "excluded_counts": data["excluded_counts"],
               "review_status": "pending",
               "dump_sha256": initial_hash, "html_sha256": digest(html), "linkage": data["linkage"],
               "source_revisions": [{"title": p["title"], "revision_id": p["revision_id"]} for p in pages]}
    with os.fdopen(os.open(output / "receipt.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as stream:
        json.dump(receipt, stream, ensure_ascii=False, indent=2)
    return receipt


def refresh_document(content: bytes) -> bytes:
    """Reuse only the embedded, checksum-bound source snapshot; never reread SQL."""
    matches = re.findall(r'<script type="application/json" id="demo-data">(.*?)</script>',
                         content.decode("utf-8"), flags=re.S)
    if len(matches) != 1:
        raise ValueError("Expected one embedded source snapshot")
    data = json.loads(matches[0])
    if (not isinstance(data, dict) or data.get("version") != 1
            or data.get("review_status") != "pending" or data.get("extractor_version") != "2.3.1"
            or not isinstance(data.get("pages"), list) or not isinstance(data.get("claims"), list)):
        raise ValueError("Unsupported source snapshot; rebuild into a new directory")
    expected = {title.replace("_", " ") for title in ALLOWED}
    if (any(not isinstance(p, dict) or not isinstance(p.get("title"), str) for p in data["pages"]) or len(data["pages"]) != len(expected)
            or {p.get("title") for p in data["pages"]} != expected):
        raise ValueError("Source snapshot is outside the allowed development pages")
    if any(not isinstance(c, dict) or not isinstance(c.get("review"), dict)
           or c["review"].get("status") != "pending" for c in data["claims"]):
        raise ValueError("Source snapshot must retain pending claim status")
    try:
        verified = verified_claims({"claims": data["claims"]}, data["pages"])
    except (KeyError, TypeError, AttributeError):
        raise ValueError("Malformed source snapshot") from None
    if len(verified) != len(data["claims"]):
        raise ValueError("Source snapshot contains incomplete evidence")
    refreshed = render(data).encode("utf-8")
    if len(refreshed) > MAX_HTML_BYTES:
        raise ValueError("Refreshed demo exceeds the supported size limit")
    return refreshed


def read_owned_snapshot(output: Path) -> bytes:
    """Read one receipt-bound document, never the raw JSON or SQL sidecars."""
    if not hasattr(os, "getuid"):
        raise ValueError("Private package access requires POSIX ownership checks; use WSL on Windows")
    for path, directory in ((output, True), (output / "index.html", False), (output / "receipt.json", False)):
        info = path.lstat()
        correct_type = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
        if not correct_type or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Expected owner-only private package, without symlinks")
        if not directory and info.st_size > MAX_HTML_BYTES:
            raise ValueError("Package file exceeds the supported size limit")
    content = (output / "index.html").read_bytes()
    receipt = json.loads((output / "receipt.json").read_text(encoding="utf-8"))
    if not isinstance(receipt, dict) or receipt.get("html_sha256") != hashlib.sha256(content).hexdigest():
        raise ValueError("Compiled demo integrity check failed; rebuild into a new directory")
    return content


def export_handoff(source: Path, destination: Path) -> dict:
    """Export two offline files with current assets and unchanged pinned data."""
    destination = destination.expanduser().absolute()
    if (destination.exists() or destination.is_symlink() or destination.is_relative_to(REPO)
            or destination.parent.resolve().is_relative_to(REPO)):
        raise ValueError("Choose a new private handoff directory outside the checkout")
    html = refresh_document(read_owned_snapshot(source.expanduser()))
    guide = (HERE / "handoff-guide.html").read_bytes()
    destination.mkdir(mode=0o700)
    files = {}
    for name, content in (("WikiCrop-demo.html", html), ("Huong-dan.html", guide)):
        with os.fdopen(os.open(destination / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
            stream.write(content)
        files[name] = {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
    return {"destination": str(destination), "files": files, "review_status": "pending",
            "sql_copied": False, "source_snapshot_changed": False}


def new_server(output: Path, port: int, *, frozen_ui: bool = False) -> ThreadingHTTPServer:
    # Serve one compiled document, never the SQL, JSON, directory or checkout.
    content = read_owned_snapshot(output)
    if not frozen_ui:
        content = refresh_document(content)
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            actual_port = self.server.server_port
            if self.headers.get("Host") not in (f"127.0.0.1:{actual_port}", f"localhost:{actual_port}"):
                self.send_error(403)
                return
            if self.path not in ("/", "/index.html"):
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(content)
        def log_message(self, *_):
            pass
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(output: Path, port: int, *, frozen_ui: bool = False):
    with new_server(output, port, frozen_ui=frozen_ui) as server:
        print(f"PID {os.getpid()} http://127.0.0.1:{port}/ (Ctrl-C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    make = sub.add_parser("build", help="Extract four allowed pages into a new private directory")
    make.add_argument("--dump", type=Path, required=True)
    make.add_argument("--output", type=Path, required=True)
    host = sub.add_parser("serve", help="Serve pinned data with the current interface on loopback")
    host.add_argument("--output", type=Path, required=True)
    def port_number(value):
        port = int(value)
        if not 1024 <= port <= 65535:
            raise argparse.ArgumentTypeError("Port must be between 1024 and 65535")
        return port
    host.add_argument("--port", type=port_number, default=8791, metavar="PORT")
    host.add_argument("--frozen-ui", action="store_true", help="Use the original compiled interface instead of current code")
    handoff = sub.add_parser("export", help="Create an offline HTML and Vietnamese Windows guide; no SQL reads")
    handoff.add_argument("--source", type=Path, required=True, help="Existing private reader package")
    handoff.add_argument("--destination", type=Path, required=True, help="New handoff directory outside the checkout")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.action == "build":
            print(json.dumps(build(args.dump, args.output), ensure_ascii=False, indent=2))
        elif args.action == "export":
            print(json.dumps(export_handoff(args.source, args.destination), ensure_ascii=False, indent=2))
        else:
            serve(args.output, args.port, frozen_ui=args.frozen_ui)
    except (OSError, ValueError, KeyError) as error:
        print(f"Demo refused: {type(error).__name__}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
