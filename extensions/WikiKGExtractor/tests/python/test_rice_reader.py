"""Private reader contracts, using fictional bodies only. No thesis inputs."""
from __future__ import annotations

import copy
import base64
import http.client
import importlib.util
import json
import os
import re
import stat
import tempfile
import threading
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("rice_reader", ROOT / "demo/rice-reader/build.py")
reader = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reader)


def sql_value(value):
    if isinstance(value, str):
        return "0x" + value.encode("utf-8").hex()
    return str(value)


def table(name, columns, entries):
    return "INSERT INTO `" + name + "` (" + ", ".join(f"`{c}`" for c in columns) + ") VALUES\n" + ",\n".join(
        "(" + ", ".join(sql_value(v) for v in row) + ")" for row in entries) + ";\n"


def fixture(*, header="-- Cơ sở dữ liệu: `mediawiki_new1`", hidden=0, missing_link=False):
    page_rows, rev_rows, slots, content, texts = [], [], [], [], []
    for n, title in enumerate(reader.ALLOWED, start=1):
        body = ("{{InfoPlant1|Ho=Poaceae}}\n" + "\n".join(f"[[{t}]]" for t in reader.ALLOWED[1:])
                if n == 1 else f"{title} thời gian sinh trưởng 95-105 ngày, cao cây 100-110 cm.\nNăng suất 6-8 tấn/ha.")
        if missing_link and n == 1:
            body = "Lúa là cây lương thực."
        page_rows.append((n, 0, title, 0, 100+n))
        rev_rows.append((100+n, n, hidden if n == 2 else 0))
        slots.append((100+n, 3, 200+n))
        content.append((200+n, 7, f"tt:{300+n}"))
        texts.append((300+n, body, "utf-8"))
    # Unselected invalid UTF-8 body must not be decoded or exposed.
    return (header + "\n" + table("page", ["page_id","page_namespace","page_title","page_is_redirect","page_latest"],page_rows)
            + table("revision",["rev_id","rev_page","rev_deleted"],rev_rows)
            + table("slot_roles",["role_id","role_name"],[(3,"main")])
            + table("content_models",["model_id","model_name"],[(7,"wikitext")])
            + table("slots",["slot_revision_id","slot_role_id","slot_content_id"],slots)
            + table("content",["content_id","content_model","content_address"],content)
            + table("text",["old_id","old_text","old_flags"],texts)
            + "INSERT INTO `text` (`old_id`, `old_text`, `old_flags`) VALUES\n(9999, 0xff, 0x7574662d38);\n")


class ReaderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dump = Path(self.tmp.name) / "fictional.sql"
        self.dump.write_text(fixture())

    def test_comment_only_database_header_and_explicit_model_mapping(self):
        pages = reader.extract_sources(self.dump)
        self.assertEqual([p["title"] for p in pages], [t.replace("_"," ") for t in reader.ALLOWED])
        self.assertEqual(pages[1]["revision_id"], 102)
        self.assertIn("95-105 ngày", pages[1]["text"])
        self.assertTrue(all(reader.digest(p["text"]) == p["content_hash"] for p in pages))

    def test_use_database_header_supported(self):
        self.dump.write_text(fixture(header="USE `mediawiki_new1`;"))
        self.assertEqual(len(reader.extract_sources(self.dump)), 4)

    def test_wrong_database_refused(self):
        self.dump.write_text(fixture(header="USE `different`;"))
        with self.assertRaisesRegex(ValueError, "database identity"):
            reader.extract_sources(self.dump)

    def test_hidden_source_refused(self):
        self.dump.write_text(fixture(hidden=1))
        with self.assertRaisesRegex(ValueError, "hidden"):
            reader.extract_sources(self.dump)

    def test_mismatched_revision_refused(self):
        self.dump.write_text(fixture().replace("(102, 2, 0)","(102, 999, 0)"))
        with self.assertRaisesRegex(ValueError, "mismatched"):
            reader.extract_sources(self.dump)

    def test_duplicate_source_refused(self):
        self.dump.write_text(fixture()+table("page",["page_id","page_namespace","page_title","page_is_redirect","page_latest"],[(98,0,"Lúa",0,101)]))
        with self.assertRaisesRegex(ValueError,"Duplicate"):
            reader.extract_sources(self.dump)

    def test_body_not_source_utf8_refused(self):
        text=fixture()
        encoded="0x"+"Lúa_OM5451 thời gian sinh trưởng 95-105 ngày, cao cây 100-110 cm.\nNăng suất 6-8 tấn/ha.".encode().hex()
        self.dump.write_text(text.replace(encoded,"0xff"))
        with self.assertRaises(UnicodeDecodeError):
            reader.extract_sources(self.dump)

    def test_unsupported_tuple_layout_refused(self):
        self.dump.write_text("USE `mediawiki_new1`;\nINSERT INTO `page` (`page_id`) VALUES (1);\n")
        with self.assertRaisesRegex(ValueError,"INSERT layout"):
            reader.extract_sources(self.dump)

    def package(self):
        pages=reader.extract_sources(self.dump)
        claims=reader.extract_claims(pages)
        return pages,claims,reader.package(pages,claims,"a"*64)

    def test_real_worker_produces_pending_claims_with_exact_spans(self):
        pages,claims,data=self.package()
        duration=[c for c in data["claims"] if c["predicate"]=="growth_duration"]
        self.assertEqual(len(duration),3)
        self.assertEqual({c["value"] for c in duration},{"95-105 ngày"})
        self.assertTrue(all(c["review"]["status"]=="pending" for c in data["claims"]))
        source={p["page_id"]:p for p in pages}
        for claim in data["claims"]:
            for e in claim["evidence"]:
                self.assertEqual(source[e["page_id"]]["text"][e["source_offset_start"]:e["source_offset_end"]],e["supporting_span"])

    def test_tampered_evidence_refused(self):
        pages,claims,_=self.package()
        target=next(c for c in claims["claims"] if c["evidence"][0]["location_type"]=="source_span")
        target["evidence"][0]["supporting_span"]="not the original"
        with self.assertRaisesRegex(ValueError,"span mismatch"):
            reader.verified_claims(claims,pages)

    def test_page_only_claims_not_published(self):
        pages,claims,_=self.package()
        claim=copy.deepcopy(claims["claims"][0])
        claim["traceability_complete"]=False
        self.assertEqual(reader.verified_claims({"claims":[claim]},pages),[])

    def test_changed_page_content_refused(self):
        pages,claims,_=self.package()
        pages[0]["text"]+="changed"
        with self.assertRaisesRegex(ValueError,"changed source"):
            reader.verified_claims(claims,pages)

    def test_missing_links_remain_missing(self):
        self.dump.write_text(fixture(missing_link=True))
        _,_,data=self.package()
        self.assertFalse(any(row["linked_from_root"] for row in data["linkage"]))

    def test_script_injection_and_template_tokens_preserved_as_data(self):
        _,_,data=self.package()
        data["pages"][0]["text"]="</script><script>alert(1)</script> __SCRIPT__ &"
        html=reader.render(data)
        payload=re.search(r'<script type="application/json" id="demo-data">(.*?)</script>',html,re.S).group(1)
        self.assertNotIn("</script>",payload)
        self.assertEqual(json.loads(payload)["pages"][0]["text"],data["pages"][0]["text"])
        self.assertIn("default-src 'none'",html)
        self.assertIn("connect-src 'none'",html)
        self.assertEqual(html.count("<script>"),1)

    def test_build_new_private_package_and_refuse_overwrite(self):
        output=Path(self.tmp.name)/"private"
        receipt=reader.build(self.dump,output)
        self.assertEqual(receipt["pages"],4)
        self.assertEqual(stat.S_IMODE(output.stat().st_mode),0o700)
        self.assertTrue(all(stat.S_IMODE(p.stat().st_mode)==0o600 for p in output.iterdir()))
        self.assertEqual(len(json.loads((output/"receipt.json").read_text())["source_revisions"]),4)
        with self.assertRaisesRegex(ValueError,"new private"):
            reader.build(self.dump,output)

    def test_checkout_output_refused_before_read(self):
        with self.assertRaisesRegex(ValueError,"outside the checkout"):
            reader.build(Path("nonexistent"),reader.REPO/"not-created-rice-reader")

    def test_http_only_serves_document_and_rejects_foreign_host(self):
        output=Path(self.tmp.name)/"http-private"
        reader.build(self.dump,output)
        server=reader.new_server(output,0)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            for path,host,expected in [("/",None,200),("/candidate_claims.json",None,404),
                                       ("/source-package.json",None,404),("/../fictional.sql",None,404),
                                       ("/", "attacker.example",403)]:
                connection=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=3)
                connection.request("GET",path,headers={"Host":host} if host else {})
                response=connection.getresponse()
                self.assertEqual(response.status,expected)
                content=response.read()
                if expected==200:
                    self.assertIn("Tra cứu giống lúa".encode(),content)
                    self.assertEqual(response.getheader("X-Frame-Options"),"DENY")
                    self.assertEqual(response.getheader("Cache-Control"),"no-store")
                connection.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_build_refuses_dump_changed_during_extraction(self):
        original=reader.extract_claims
        def change_dump(pages):
            result=original(pages)
            self.dump.write_text(fixture()+"\n-- changed during extraction\n")
            return result
        with patch.object(reader,"extract_claims",side_effect=change_dump):
            with self.assertRaisesRegex(ValueError,"changed during"):
                reader.build(self.dump,Path(self.tmp.name)/"changed-input")

    def test_evidence_title_mismatch_refused(self):
        pages,claims,_=self.package()
        target=next(c for c in claims["claims"] if c["evidence"][0]["location_type"]=="source_span")
        target["evidence"][0]["page_title"]="Some other page"
        with self.assertRaisesRegex(ValueError,"identity mismatch"):
            reader.verified_claims(claims,pages)

    def test_wrong_variety_subject_cannot_borrow_another_source(self):
        pages,claims,_=self.package()
        target=next(c for c in claims["claims"] if c["subject"]["type"]=="Variety" and c["evidence"][0]["location_type"]=="source_span")
        target["subject"]["id"]="Another variety"
        with self.assertRaisesRegex(ValueError,"subject"):
            reader.verified_claims(claims,pages)

    def test_presentation_gate_rejects_crop_table_rows_and_missing_qualifiers(self):
        pages,_,_=self.package()
        sources={p["page_id"]:p for p in pages}
        crop=next(p for p in pages if p["title"]=="Lúa")
        variety=next(p for p in pages if p["title"]=="Lúa OM5451")
        table={"subject":{"type":"Crop","id":"Lúa"},"predicate":"RESISTANT_TO",
               "object":{"type":"Pest","id":"Rầy nâu"},"value":None,"qualifiers":{},
               "evidence":[{"page_id":crop["page_id"],"supporting_span":"| Kháng khá tốt rầy nâu"}]}
        self.assertEqual(reader.presentation_reason(table,sources),"crop_table_row")
        supported={"subject":{"type":"Variety","id":"OM5451"},"predicate":"growth_duration",
                   "object":None,"value":"95-105 ngày","qualifiers":{},
                   "evidence":[{"page_id":variety["page_id"],"supporting_span":"Lúa OM5451 thời gian sinh trưởng 95-105 ngày"}]}
        self.assertIsNone(reader.presentation_reason(supported,sources))
        supported["qualifiers"]={"season":"Đông Xuân"}
        self.assertEqual(reader.presentation_reason(supported,sources),"qualifier_not_in_span")

    def test_package_records_presentation_exclusions(self):
        pages,claims,data=self.package()
        self.assertIn("excluded_counts",data)
        self.assertEqual(data["excluded_counts"]["total"],len(claims["claims"])-len(data["claims"]))
        sources={p["page_id"]:p for p in pages}
        for claim in data["claims"]:
            self.assertIsNone(reader.presentation_reason(claim,sources))

    def test_inactive_wiki_links_do_not_establish_linkage(self):
        pages,claims,_=self.package()
        pages[0]["text"]="<!-- [[Lúa OM5451]] -->\n<nowiki>[[Lúa RVT]]</nowiki>\n<pre>[[Lúa OMCS2000]]</pre>"
        pages[0]["content_hash"]=reader.digest(pages[0]["text"])
        data=reader.package(pages,{**claims,"claims":[]},"a"*64)
        self.assertFalse(any(row["linked_from_root"] for row in data["linkage"]))

    def test_null_body_refused(self):
        text=fixture()
        encoded="0x"+"Lúa_OM5451 thời gian sinh trưởng 95-105 ngày, cao cây 100-110 cm.\nNăng suất 6-8 tấn/ha.".encode().hex()
        self.dump.write_text(text.replace(encoded,"NULL"))
        with self.assertRaisesRegex(ValueError,"source text"):
            reader.extract_sources(self.dump)

    def test_duplicate_columns_refused(self):
        text=fixture().replace("`rev_id`, `rev_page`, `rev_deleted`", "`rev_id`, `rev_page`, `rev_page`")
        self.dump.write_text(text)
        with self.assertRaisesRegex(ValueError,"columns"):
            reader.extract_sources(self.dump)

    def test_truncated_target_table_refused(self):
        self.dump.write_text("USE `mediawiki_new1`;\nINSERT INTO `page` (`page_id`, `page_title`) VALUES\n(1, 'Lúa'),\n")
        with self.assertRaisesRegex(ValueError,"Unterminated"):
            list(reader.rows(self.dump,"page"))

    def test_changed_html_or_incomplete_package_not_served(self):
        output=Path(self.tmp.name)/"corrupted"
        reader.build(self.dump,output)
        (output/"index.html").write_text("<h1>changed</h1>")
        with self.assertRaisesRegex(ValueError,"integrity"):
            reader.new_server(output,0)

    def test_world_readable_package_not_served(self):
        output=Path(self.tmp.name)/"public"
        reader.build(self.dump,output)
        output.chmod(0o755)
        with self.assertRaisesRegex(ValueError,"private"):
            reader.new_server(output,0)

    def test_package_without_final_receipt_not_served(self):
        output=Path(self.tmp.name)/"incomplete"
        reader.build(self.dump,output)
        (output/"receipt.json").unlink()
        with self.assertRaises(FileNotFoundError):
            reader.new_server(output,0)

    def test_public_html_and_symlinked_html_not_served(self):
        output=Path(self.tmp.name)/"permissions"
        reader.build(self.dump,output)
        document=output/"index.html"
        document.chmod(0o644)
        with self.assertRaisesRegex(ValueError,"private"):
            reader.new_server(output,0)
        saved=output/"saved.html"
        document.rename(saved)
        saved.chmod(0o600)
        document.symlink_to(saved)
        with self.assertRaisesRegex(ValueError,"symlinks"):
            reader.new_server(output,0)

    def test_source_and_sql_line_size_limits_refuse(self):
        with patch.object(reader,"MAX_SOURCE_BYTES",8):
            with self.assertRaisesRegex(ValueError,"oversized source"):
                reader.extract_sources(self.dump)
        with patch.object(reader,"MAX_SQL_LINE",8):
            with self.assertRaisesRegex(ValueError,"size limit"):
                list(reader.rows(self.dump,"page"))

    def test_self_closing_nowiki_does_not_hide_following_active_link(self):
        pages,claims,_=self.package()
        pages[0]["text"]='<nowiki/> [[Lúa OM5451]]'
        pages[0]["content_hash"]=reader.digest(pages[0]["text"])
        data=reader.package(pages,{**claims,"claims":[]},"a"*64)
        self.assertEqual([r["title"] for r in data["linkage"] if r["linked_from_root"]],["Lúa OM5451"])

    def test_interface_refresh_preserves_embedded_data_and_never_reextracts(self):
        output=Path(self.tmp.name)/"refresh"
        reader.build(self.dump,output)
        original=(output/"index.html").read_bytes()
        self.dump.unlink()
        render_original=reader.render
        def newer_ui(data):
            return render_original(data).replace("Tra cứu giống lúa", "Tra cứu đã cập nhật")
        with patch.object(reader,"extract_sources",side_effect=AssertionError("No SQL reads")), patch.object(reader,"render",side_effect=newer_ui):
            refreshed=reader.refresh_document(original)
        self.assertIn("Tra cứu đã cập nhật".encode(),refreshed)
        def payload(html):
            return json.loads(re.search(r'<script type="application/json" id="demo-data">(.*?)</script>',html.decode(),re.S).group(1))
        self.assertEqual(payload(original),payload(refreshed))
        self.assertEqual((output/"index.html").read_bytes(),original)

    def test_refreshed_server_uses_current_ui_but_frozen_mode_does_not(self):
        output=Path(self.tmp.name)/"modes"
        reader.build(self.dump,output)
        with patch.object(reader,"refresh_document",wraps=reader.refresh_document) as refresh:
            server=reader.new_server(output,0)
            server.server_close()
            self.assertEqual(refresh.call_count,1)
            server=reader.new_server(output,0,frozen_ui=True)
            server.server_close()
            self.assertEqual(refresh.call_count,1)

    def test_refresh_refuses_changed_evidence_and_outside_scope_pages(self):
        _,_,data=self.package()
        data["pages"][0]["text"]+=" changed"
        with self.assertRaisesRegex(ValueError,"changed source"):
            reader.refresh_document(reader.render(data).encode())
        _,_,data=self.package()
        data["pages"][0]["title"]="Not an allowed page"
        with self.assertRaisesRegex(ValueError,"outside the allowed"):
            reader.refresh_document(reader.render(data).encode())

    def test_export_handoff_contains_only_two_offline_files_and_preserves_data(self):
        source=Path(self.tmp.name)/"source"
        destination=Path(self.tmp.name)/"handoff"
        reader.build(self.dump,source)
        original=(source/"index.html").read_bytes()
        self.dump.unlink()
        with patch.object(reader,"extract_sources",side_effect=AssertionError("No SQL reads")):
            receipt=reader.export_handoff(source,destination)
        self.assertEqual(set(p.name for p in destination.iterdir()),{"WikiCrop-demo.html","Huong-dan.html"})
        self.assertEqual(stat.S_IMODE(destination.stat().st_mode),0o700)
        self.assertTrue(all(stat.S_IMODE(p.stat().st_mode)==0o600 for p in destination.iterdir()))
        def payload(content):
            return json.loads(re.search(r'<script type="application/json" id="demo-data">(.*?)</script>',content.decode(),re.S).group(1))
        self.assertEqual(payload(original),payload((destination/"WikiCrop-demo.html").read_bytes()))
        self.assertEqual((source/"index.html").read_bytes(),original)
        guide=(destination/"Huong-dan.html").read_text()
        self.assertIn('href="WikiCrop-demo.html"',guide)
        self.assertIn("Microsoft Edge",guide)
        self.assertIn("Google Chrome",guide)
        self.assertFalse(receipt["sql_copied"])
        self.assertFalse(receipt["source_snapshot_changed"])
        for name,meta in receipt["files"].items():
            self.assertEqual(meta["sha256"],reader.hashlib.sha256((destination/name).read_bytes()).hexdigest())

    def test_export_refuses_overwrite_and_checkout_destination(self):
        source=Path(self.tmp.name)/"source"
        destination=Path(self.tmp.name)/"handoff"
        reader.build(self.dump,source)
        reader.export_handoff(source,destination)
        with self.assertRaisesRegex(ValueError,"new private handoff"):
            reader.export_handoff(source,destination)
        with self.assertRaisesRegex(ValueError,"outside the checkout"):
            reader.export_handoff(source,reader.REPO/"not-created-handoff")

    def test_export_refuses_modified_snapshot_before_creating_destination(self):
        source=Path(self.tmp.name)/"source"
        destination=Path(self.tmp.name)/"handoff"
        reader.build(self.dump,source)
        (source/"index.html").write_text("changed")
        with self.assertRaisesRegex(ValueError,"integrity"):
            reader.export_handoff(source,destination)
        self.assertFalse(destination.exists())

    def test_exported_file_fixture(self):
        """Generate a fictional exported bundle for file:// browser verification."""
        source=Path(self.tmp.name)/"source"
        destination=Path(self.tmp.name)/"handoff"
        reader.build(self.dump,source)
        reader.export_handoff(source,destination)
        if os.environ.get("RICE_READER_BROWSER_STDOUT")=="1":
            print(json.dumps({name:base64.b64encode((destination/name).read_bytes()).decode("ascii")
                              for name in ("WikiCrop-demo.html","Huong-dan.html")}))

    def test_browser_document(self):
        """A synthetic-only transport fixture for the Playwright frontend suite."""
        pages=reader.extract_sources(self.dump)
        for page in pages:
            page["text"]=("Đoạn mở đầu minh họa.\n" * 40) + "🧑‍🌾 " + page["text"].replace("thời gian sinh trưởng", "thời gian sinh trưởng vụ Đông Xuân") + '\n<script>window.sourceExecuted=true</script>'
            if page["kind"]=="variety":
                page["text"]+='\nGiống kháng rầy nâu. Giống nhiễm bệnh bạc lá.'
            page["wikitext"]=page["text"]
            page["content_hash"]=reader.digest(page["text"])
        claims=reader.extract_claims(pages)
        self.assertTrue(any(c["predicate"]=="growth_duration" and c["qualifiers"].get("season")=="Đông Xuân" for c in claims["claims"]))
        self.assertTrue(any(c["predicate"]=="RESISTANT_TO" and c.get("object",{}).get("id")=="Rầy nâu" for c in claims["claims"]))
        html=reader.render(reader.package(pages,claims,"a"*64))
        self.assertIn("\\u003cscript\\u003e",html)
        if os.environ.get("RICE_READER_BROWSER_STDOUT")=="1":
            print(base64.b64encode(html.encode("utf-8")).decode("ascii"))


if __name__ == "__main__":
    unittest.main()
