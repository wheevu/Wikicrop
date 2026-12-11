"""Tests for unified Ontology v2 extractor kg_worker_2_6_0 and multicrop_pipeline."""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import jsonschema

EXTENSION_ROOT = Path(__file__).resolve().parents[2]
ONTOLOGY_V2_PATH = EXTENSION_ROOT / "schema" / "ontology-v2.json"
SCHEMA_V3_PATH = EXTENSION_ROOT / "schema" / "candidate-claims.v3.schema.json"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


worker_260 = _load(EXTENSION_ROOT / "bin" / "kg_worker_2_6_0.py", "kg_worker_2_6_0")
pipeline = _load(EXTENSION_ROOT / "tools" / "multicrop_pipeline.py", "multicrop_pipeline")


def _page(pid: int, title: str, wikitext: str) -> dict:
    return {
        "page_id": pid,
        "revision_id": pid * 10,
        "title": title,
        "wikitext": wikitext,
        "content_hash": hashlib.sha256(wikitext.encode("utf-8")).hexdigest(),
    }


class KgWorker260Test(unittest.TestCase):
    def test_ontology_v2_and_schema_v3_contract(self) -> None:
        ont = json.loads(ONTOLOGY_V2_PATH.read_text(encoding="utf-8"))
        self.assertEqual(ont["schema_version"], "wikikg.ontology.v2")
        self.assertEqual(ont["ontology_version"], "2.0")
        self.assertEqual(
            ont["entity_classes"],
            ["Taxonomy", "Crop", "Species", "Ancestor", "Subgroup", "Variety", "Region", "Breeder", "Pest"],
        )
        prop_names = {p["predicate"] for p in ont["properties"]}
        self.assertTrue({"oil_content", "protein_content", "pod_weight_100", "seed_weight_100", "kernel_ratio", "sugar_content", "fruit_weight", "flesh_quality", "first_fruiting_year", "harvest_duration"}.issubset(prop_names))

        schema_v3 = json.loads(SCHEMA_V3_PATH.read_text(encoding="utf-8"))
        self.assertEqual(schema_v3["properties"]["schema_version"]["const"], "3.0")

    def test_taxonomy_crop_species_variety_and_shared_poaceae(self) -> None:
        mia_parent = _page(
            81,
            "Mía",
            "{{InfoPlant1|TenCayTrong=Mía|Ho=Poaceae|Chi=Saccharum|CacLoai={{DanhsachLoai|Saccharum officinarum|Saccharum sinense}}}}",
        )
        sr_parent = _page(
            194,
            "Sầu_Riêng",
            "{{InfoPlant1|TenCayTrong=Sầu riêng|Ho=Malvaceae|Chi=Durio|CacLoai={{DanhsachLoai|Durio zibethinus}}}}",
        )
        sr_var = _page(
            352,
            "Sầu_riêng_Ri6",
            "{{InfoCropPlant|TenCayTrong=Sầu riêng Ri6|Ho=Malvaceae|TenGiong=Ri6|Chi=Durio|TenLoai=Durio zibethinus|LoaiGiong=Lai tạo|XuatXu=Việt Nam}}\n"
            "Sầu riêng Ri6 thuộc loài ''Durio zibethinus'', cơm vàng, hạt lép, vị ngọt béo. Mỗi trái nặng từ 3 đến 5 kg, cho trái từ năm thứ 4, thu hoạch 95 đến 105 ngày.",
        )
        doc = worker_260.create_candidate_claims([mia_parent, sr_parent, sr_var])
        schema_v3 = json.loads(SCHEMA_V3_PATH.read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(schema_v3).validate(doc)

        # No truncated crop:sau
        entity_ids = {c["subject"]["id"] for c in doc["claims"]} | {
            c["object"]["id"] for c in doc["claims"] if c.get("object")
        }
        self.assertNotIn("crop:sau", entity_ids)
        self.assertIn("crop:sau-rieng", entity_ids)
        self.assertIn("taxon:poaceae", entity_ids)
        self.assertIn("species:durio-zibethinus", entity_ids)
        self.assertIn("variety:sau-rieng-ri6", entity_ids)

        preds = {c["predicate"] for c in doc["claims"]}
        self.assertTrue({"HAS_GENUS", "TAXON_OF", "HAS_SPECIES", "HAS_VARIETY", "fruit_weight", "flesh_quality", "first_fruiting_year", "harvest_duration"}.issubset(preds))

        # Verify byte-exact G2 source span offsets
        by_pid = {p["page_id"]: p["wikitext"] for p in (mia_parent, sr_parent, sr_var)}
        for c in doc["claims"]:
            for ev in c["evidence"]:
                wt = by_pid[ev["page_id"]]
                s, e = ev["source_offset_start"], ev["source_offset_end"]
                self.assertEqual(wt[s:e], ev["supporting_span"])
                self.assertEqual(hashlib.sha256(ev["supporting_span"].encode("utf-8")).hexdigest(), ev["span_hash"])

    def test_rules_2_3_4_scientific_abbrev_parentage_and_durian_pests(self) -> None:
        lac_overview = _page(
            70,
            "Lạc",
            "{{InfoCropPlant|TenCayTrong=Lạc|TenGiong=Lạc|Ho=Fabaceae|Chi=Arachis|TenLoai=Arachis hypogaea|LoaiGiong=Cây trồng nông nghiệp|XuatXu=Nam Mỹ}}\n"
            "Đậu phộng trồng ( A. hypogaea ) có nguồn gốc từ giống lai giữa hai loài đậu phộng hoang dã, được cho là A. duranensis và A. ipaensis .",
        )
        lac_l17 = _page(
            72,
            "Lạc_L17",
            "{{InfoCropPlant|TenCayTrong=Lạc L17|TenGiong=Lạc L17|TenLoai=Arachis hypogaea|LoaiGiong=Cây công nghiệp ngắn ngày|XuatXu=Việt Nam}}\n"
            "Giống lạc mới L17 được Trung tâm Nghiên cứu và Phát triển Đậu đỗ chọn ra theo phương pháp chọn lọc phả hệ từ tổ hợp lai (L08 x TQ6) đã được Bộ NN&amp;PTNT công nhận chính thức theo quyết định số 142/QĐ-BNN-TT.\n"
            "Hàm lượng dầu 53,0%, khối lượng 100 quả 145-152g, khối lượng 100 hạt 50-55g, tỷ lệ nhân 70-73%.",
        )
        sr_360 = _page(
            360,
            "Sầu_riêng_không_gai",
            "{{InfoCropPlant|TenCayTrong=Sầu riêng Không Gai|TenGiong=Không Gai|TenLoai=Durio zibethinus|LoaiGiong=Biến dị chọn lọc|XuatXu=Đông Nam Á}}\n"
            "Hố trồng thường có kích thước khoảng 60 x 60 x 60 cm và khoảng cách 7 x 7 mét.\n"
            "Nên chọn cây giống khỏe mạnh, không sâu bệnh và tỉa bỏ các cành sâu bệnh.\n"
            "Các bệnh thường gặp trên cây gồm thối rễ, xì mủ do nấm ''Phytophthora'', rệp sáp và bọ đục thân.",
        )
        mia_copypaste = _page(
            245,
            "Mía_VN08-270",
            "{{InfoCropPlant|TenCayTrong=Mía ROC27|TenGiong=ROC27|TenLoai=Saccharum officinarum|LoaiGiong=Lai tạo|XuatXu=Việt Nam}}\nROC27 là giống mía...",
        )
        lac_l32 = _page(
            78,
            "Lạc_L32",
            "{{InfoCropPlant|TenCayTrong=Lạc L32|TenGiong=Lạc L32|TenLoai=Arachis hypogaea|LoaiGiong=Cây công nghiệp ngắn ngày|XuatXu=Việt Nam}}\n"
            "Giống lạc L32 được Trung tâm nghiên cứu &amp; Phát triển đậu đỗ – Viện Cây lương thực &amp; CTP chọn tạo bằng phương pháp phả hệ từ tổ hợp lai hữu tính đơn giữa giống TQ9 và dòng thuần 1001.3.1 từ năm 2012.",
        )
        doc = worker_260.create_candidate_claims([lac_overview, lac_l17, lac_l32, sr_360, mia_copypaste])
        schema_v3 = json.loads(SCHEMA_V3_PATH.read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(schema_v3).validate(doc)

        # Anomalies caught cleanly
        anom_kinds = {a["page_id"]: a["kind"] for a in doc["metadata"]["anomalies"]}
        self.assertEqual(anom_kinds[70], "SPECIES_OVERVIEW_PAGE")
        self.assertEqual(anom_kinds[245], "ANOMALY_COPY_PASTE")
        # Copy-paste [245] emits zero claims; [70] maps to Species, not Variety
        self.assertFalse(any(ev["page_id"] == 245 for c in doc["claims"] for ev in c["evidence"]))
        self.assertFalse(any(c["subject"]["id"] == "variety:lac-lac" for c in doc["claims"]))

        # Rule 2: A. duranensis and A. ipaensis expanded cleanly onto Species
        evo_targets = {c["object"]["label"] for c in doc["claims"] if c["predicate"] == "EVOLVED_FROM"}
        self.assertEqual(evo_targets, {"Arachis duranensis", "Arachis ipaensis"})

        # Rule 4: L08, TQ6, TQ9, 1001.3.1 extracted; Bộ NN&PTNT & 60x60x60 spacing rejected
        cross_targets = {c["object"]["label"] for c in doc["claims"] if c["predicate"] == "CROSSBRED_FROM"}
        self.assertEqual(cross_targets, {"L08", "TQ6", "TQ9", "1001.3.1"})

        # Rule 3: Durian pests extracted, nursery boilerplate excluded
        durian_pests = {
            c["object"]["label"]
            for c in doc["claims"]
            if c["subject"]["id"] == "variety:sau-rieng-khong-gai" and c["predicate"] == "AFFECTED_BY"
        }
        self.assertEqual(
            durian_pests,
            {"Bệnh thối rễ", "Bệnh xì mủ", "Nấm Phytophthora", "Rệp sáp", "Bọ đục thân"},
        )

    def test_heldout_pages_rejected_and_finalize_gate_enforced(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            batch_dir = tdir / "batches" / "batch_001"
            batch_dir.mkdir(parents=True)
            (batch_dir / "raw_data.json").write_text(
                json.dumps({"pages": [_page(200, "Lúa_OM6976", "text")]}),
                encoding="utf-8",
            )
            with self.assertRaises(AssertionError):
                pipeline.load_non_heldout_pages(tdir / "batches")

            # Test finalize rejects PENDING CSV, then succeeds when all approved
            (tdir / "option_a_candidates_v3.json").write_text(
                json.dumps(worker_260.create_candidate_claims([
                    _page(352, "Sầu_riêng_Ri6", "{{InfoCropPlant|TenCayTrong=Sầu riêng Ri6|TenGiong=Ri6|TenLoai=Durio zibethinus|XuatXu=Việt Nam}}"),
                ]), ensure_ascii=False),
                encoding="utf-8",
            )
            csv_path = tdir / "hitl.csv"
            rows = pipeline._review_rows_from_doc(
                json.loads((tdir / "option_a_candidates_v3.json").read_text(encoding="utf-8")),
                {352: "Sầu riêng"},
            )
            with csv_path.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
                w.writeheader()
                w.writerows(rows)

            ns = pipeline.build_parser().parse_args([
                "finalize", "--review-csv", str(csv_path), "--staged-dir", str(tdir), "--reviewer", "Tester",
            ])
            with self.assertRaises(ValueError):
                pipeline.cmd_finalize(ns)

            # Verify finalize succeeds on an isolated non-held-out batch once all rows are decided
            ri6_page = _page(
                352,
                "Sầu_riêng_Ri6",
                "{{InfoCropPlant|TenCayTrong=Sầu riêng Ri6|TenGiong=Ri6|TenLoai=Durio zibethinus|XuatXu=Việt Nam}}\n"
                "Giống này dễ bị bệnh xì mủ và nặng 3 đến 5 kg.",
            )
            (batch_dir / "raw_data.json").write_text(json.dumps({"pages": [ri6_page]}), encoding="utf-8")
            cand_doc = worker_260.create_candidate_claims([ri6_page])
            (tdir / "option_a_candidates_v3.json").write_text(json.dumps(cand_doc, ensure_ascii=False), encoding="utf-8")
            rows2 = pipeline._review_rows_from_doc(cand_doc, {352: "Sầu riêng"})
            for r in rows2:
                r["review_decision"] = "APPROVE"
            with csv_path.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows2[0].keys()))
                w.writeheader()
                w.writerows(rows2)
            lua_stub = tdir / "lua_stub.py"
            lua_stub.write_text(
                "STATUS_VALUE='reviewed_rice_subset'\n"
                "def combine_qualified_values(items):\n"
                "    return '; '.join(v for v,_ in items) if items else None\n"
                "def build_graph(_d):\n"
                "    return {}, [], {'expected_total_nodes':0,'expected_total_rels':0,'expected_node_counts':{},'expected_rel_counts':{}}\n"
                "def emit_cypher(nodes, rels, out):\n"
                "    out.write_text(f'// nodes={len(nodes)} rels={len(rels)}\\n', encoding='utf-8')\n",
                encoding="utf-8",
            )
            # Satisfy durian_pests > 0 invariant inside verify_combined_invariants using the real Ri6 pest row above
            ns2 = pipeline.build_parser().parse_args([
                "finalize",
                "--review-csv", str(csv_path),
                "--staged-dir", str(tdir),
                "--reviewer", "Tester",
                "--corpus-dir", str(tdir / "batches"),
                "--lua-builder", str(lua_stub),
            ])
            self.assertEqual(pipeline.cmd_finalize(ns2), 0)
            self.assertTrue((tdir / "neo4j" / "reviewed_option_a_multicrop_import.cypher").exists())
            manifest = json.loads((tdir / "neo4j" / "reviewed_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["status"], "REVIEWED_READY_FOR_NEO4J")
            self.assertEqual(manifest["hitl_reviewer"], "Tester")

    def test_gate_b_c_d_precision_fixes(self) -> None:
        # Gate B: foliar fertilizer spray must not emit protein_content; kernel protein must
        lac_spray = _page(
            77,
            "Lạc_L29",
            "{{InfoCropPlant|TenCayTrong=Lạc L29|TenGiong=L29|TenLoai=Arachis hypogaea|XuatXu=Việt Nam}}\n"
            "* Bón bổ sung bằng cách phun lên lá dung dịch đạm và lân (5%).\n"
            "Hàm lượng protein: 26%.",
        )
        doc_lac = worker_260.create_candidate_claims([lac_spray])
        prot_vals = [
            c["value"]
            for c in doc_lac["claims"]
            if c["claim_type"] == "property" and c["predicate"] == "protein_content"
        ]
        self.assertEqual(prot_vals, ["26%"])

        # Gate C: TSRI must not also emit subsumed generic 'Viện Nghiên cứu Mía đường'
        mia_tsri = _page(
            160,
            "Mía_ROC10_(ROC5_X_F152)",
            "{{InfoCropPlant|TenCayTrong=Mía ROC10|TenGiong=ROC10|TenLoai=Saccharum officinarum|XuatXu=Đài Loan}}\n"
            "Giống mía ROC10 do Viện Nghiên cứu Đường Đài Loan (TSRI) lai tạo.",
        )
        doc_tsri = worker_260.create_candidate_claims([mia_tsri])
        breeders = {
            c["object"]["label"] for c in doc_tsri["claims"] if c["predicate"] == "BRED_BY"
        }
        self.assertEqual(breeders, {"Viện Nghiên cứu Mía đường Đài Loan (TSRI)"})

        # Gate D: pest polarity and abiotic chịu hạn / low incidence / ít nhiễm
        p_md7 = _page(
            853,
            "Lạc_MD7",
            "{{InfoCropPlant|TenCayTrong=Lạc MD7|TenGiong=MD7|TenLoai=Arachis hypogaea|XuatXu=Việt Nam}}\n"
            "Giống nhiễm trung bình với bệnh đốm nâu, chịu hạn khá và chịu đất ướt tốt.",
        )
        p_l17 = _page(
            72,
            "Lạc_L17",
            "{{InfoCropPlant|TenCayTrong=Lạc L17|TenGiong=L17|TenLoai=Arachis hypogaea|XuatXu=Việt Nam}}\n"
            "Giống lạc L17 nhiễm trung bình với các bệnh hại lá chính và có tỷ lệ thối quả thấp, kháng nấm A.flavus ở mức trung bình.",
        )
        p_k95 = _page(
            246,
            "Mía_K95-156",
            "{{InfoCropPlant|TenCayTrong=Mía K95-156|TenGiong=K95-156|TenLoai=Saccharum officinarum|XuatXu=Thái Lan}}\n"
            "Giống này có khả năng chống chịu sâu đục thân và bệnh than tốt, đồng thời ít nhiễm bệnh trắng lá và bệnh thối đỏ (bệnh rượu).",
        )
        doc_pests = worker_260.create_candidate_claims([p_md7, p_l17, p_k95])
        pairs_by_pid: dict[int, set[tuple[str, str]]] = {}
        for c in doc_pests["claims"]:
            if c["predicate"] in {"RESISTANT_TO", "SUSCEPTIBLE_TO", "AFFECTED_BY"}:
                pid = int(c["evidence"][0]["page_id"])
                pairs_by_pid.setdefault(pid, set()).add((c["predicate"], c["object"]["label"]))

        self.assertNotIn(("RESISTANT_TO", "Bệnh đốm nâu"), pairs_by_pid.get(853, set()))
        self.assertIn(("SUSCEPTIBLE_TO", "Bệnh đốm nâu"), pairs_by_pid.get(853, set()))
        self.assertNotIn(("SUSCEPTIBLE_TO", "Bệnh thối quả"), pairs_by_pid.get(72, set()))
        self.assertIn(("RESISTANT_TO", "Bệnh trắng lá"), pairs_by_pid.get(246, set()))
        self.assertIn(("RESISTANT_TO", "Bệnh thối đỏ"), pairs_by_pid.get(246, set()))
        self.assertNotIn(("SUSCEPTIBLE_TO", "Bệnh trắng lá"), pairs_by_pid.get(246, set()))
        self.assertNotIn(("SUSCEPTIBLE_TO", "Bệnh thối đỏ"), pairs_by_pid.get(246, set()))

    def test_full_corpus_49_crops_and_edge_cases(self) -> None:
        pages = [
            _page(
                24,
                "Dưa_hấu",
                "{{InfoPlant1|TenCayTrong=Dưa hấu|Ho=Cucurbitaceae|Chi=Citrullus|CacLoai={{DanhsachLoai|Citrullus lanatus}}}}\n"
                "Dưa hấu có nguồn gốc từ khu vực Tây Phi.",
            ),
            _page(
                26,
                "Dưa_hấu_Hắc_Mỹ_Nhân",
                "{{InfoCropPlant|TenCayTrong=Dưa hấu Hắc Mỹ Nhân|TenGiong=Dưa hấu Hắc Mỹ Nhân|Ho=Cucurbitaceae|Chi=Citrullus|TenLoai=Citrullus lanatus|XuatXu=Thái Lan}}\n"
                "Đây là giống dưa đặc sản được bà con nông dân ở miền Bắc lựa chọn cho vụ mùa. Thời gian thu hoạch khoảng 60 ngày.",
            ),
            _page(
                28,
                "Dưa_hấu_ruột_vàng",
                "{{InfoCropPlant|TenCayTrong=Dưa hấu ruột vàng|TenGiong=Dưa hấu ruột vàng|Ho=Cucurbitaceae|Chi=Citrullus|TenLoai=Citrullus lanatus|XuatXu=Nam Phi}}\n"
                "Giống có khả năng kháng bệnh tốt, đặc biệt là bệnh nứt thân, chảy dây.",
            ),
            _page(
                91,
                "Ngô_lai_đơn_F1_biến_đổi_gen_NK66_Bt_GT",
                "{{InfoCropPlant|TenCayTrong=Ngô NK66|Ho=Poaceae|Chi=Zea|CacLoai=Z. mays|TenGiong=Ngô lai đơn F1 biến đổi gen NK66 Bt GT}}\nNK66 là giống ngô lai đơn.",
            ),
            _page(189, "Test", "{{InfoPlant1|TenCayTrong=Test|Ho=Test|Chi=Test|CacLoai=test}}"),
            _page(
                331,
                "Chuối_sáp",
                "{{InfoCropPlant|TenCayTrong=Chuối Cau|TenGiong=Chuối Cau|Ho=Musaceae|Chi=Musa|TenLoai=Musa acuminata|XuatXu=Việt Nam}}\nChuối Cau là giống chuối truyền thống.",
            ),
            _page(
                382,
                "Ổi_ruột_đỏ",
                "{{InfoCropPlant|TenCayTrong=Ổi Đài Loan (Ổi Lê)|TenGiong=Psidium|Ho=Myrtaceae|Chi=Psidium|TenLoai=Psidium guajava|XuatXu=Đài Loan}}\nỔi Đài Loan.",
            ),
            _page(
                350,
                "Mận_Lý",
                "{{InfoCropPlant|TenCayTrong=Mận Lý|TenGiong=Mận Lý|Ho=Rosaceae|Chi=Prunus|TenLoai=Prunus salicina|XuatXu=Trung Quốc}}\nMận Lý thuộc họ Rosaceae.",
            ),
            _page(
                395,
                "Iwahime",
                "{{InfoCropPlant|TenCayTrong=Đậu nành rau Iwahime|TenGiong=Iwahime|Ho=Fabaceae|Chi=Glycine|TenLoai=Glycine max|XuatXu=Nhật Bản}}\nIwahime là giống đậu nành rau.",
            ),
            _page(
                863,
                "Cải_Camelina",
                "{{InfoCropPlant|TenCayTrong=Cải Camelina|TenGiong=Camelina|Ho=Brassicaceae|Chi=Camelina|TenLoai=Brassica napus|XuatXu=Châu Âu}}\nCải Camelina (''Camelina sativa'') là cây thuộc họ Cải.",
            ),
            _page(
                111,
                "Đậu_tương_Đ2101",
                "{{InfoCropPlant|TenCayTrong=Đậu tương Đ2101|TenGiong=Đ2101|Ho=Fabaceae|Chi=Glycine|TenLoai=Glycine max|XuatXu=Việt Nam}}\n"
                "Giống đậu tương Đ2101 được chọn tạo từ tổ hợp lai Đ95 x Đ9037, thực hiện tại viện.",
            ),
        ]
        doc = worker_260.create_candidate_claims(pages)
        schema_v3 = json.loads(SCHEMA_V3_PATH.read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(schema_v3).validate(doc)

        anoms = {a["page_id"]: a["kind"] for a in doc["metadata"]["anomalies"]}
        self.assertEqual(anoms[189], "ANOMALY_TEST_PAGE")
        self.assertEqual(anoms[331], "ANOMALY_COPY_PASTE")
        self.assertEqual(anoms[382], "ANOMALY_COPY_PASTE")
        self.assertEqual(anoms[863], "ANOMALY_INFOBOX_TAXONOMY_MISMATCH")
        # Excluded pages emit zero claims
        for bad_pid in (189, 331, 382):
            self.assertFalse(any(ev["page_id"] == bad_pid for c in doc["claims"] for ev in c["evidence"]))

        rels = {(c["subject"]["id"], c["predicate"], c["object"]["id"]) for c in doc["claims"] if c["claim_type"] == "relationship"}
        # Dưa hấu full chain + varieties + pest + region
        self.assertIn(("taxon:cucurbitaceae", "HAS_GENUS", "taxon:citrullus"), rels)
        self.assertIn(("taxon:citrullus", "TAXON_OF", "crop:dua-hau"), rels)
        self.assertIn(("crop:dua-hau", "HAS_SPECIES", "species:citrullus-lanatus"), rels)
        self.assertIn(("species:citrullus-lanatus", "ORIGIN_IN", "region:tay-phi"), rels)
        self.assertIn(("species:citrullus-lanatus", "HAS_VARIETY", "variety:dua-hau-hac-my-nhan"), rels)
        self.assertIn(("variety:dua-hau-hac-my-nhan", "GROWN_IN", "region:mien-bac"), rels)
        self.assertIn(("variety:dua-hau-ruot-vang", "RESISTANT_TO", "pest:benh-nut-than-chay-nhua"), rels)
        # Ngô CacLoai fallback
        self.assertIn(("species:zea-mays", "HAS_VARIETY", "variety:ngo-lai-don-f1-bien-doi-gen-nk66-bt-gt"), rels)
        # Mận Lý Rosaceae separation
        self.assertIn(("taxon:rosaceae", "HAS_GENUS", "taxon:prunus"), rels)
        self.assertIn(("crop:man-ly", "HAS_SPECIES", "species:prunus-salicina"), rels)
        # Edamame subgroup tagging under shared Glycine max
        self.assertIn(("variety:dau-nanh-rau-iwahime", "BELONGS_TO", "subgroup:dau-nanh-rau-edamame"), rels)
        # Cải Camelina resolved from genus + opening sentence
        self.assertIn(("crop:cai-camelina", "HAS_SPECIES", "species:camelina-sativa"), rels)
        self.assertIn(("species:camelina-sativa", "HAS_VARIETY", "variety:cai-camelina-camelina"), rels)
        # Unicode Đ parentage split cleanly without 'thực hiện'
        d2101_parents = {c["object"]["label"] for c in doc["claims"] if c["predicate"] == "CROSSBRED_FROM" and c["evidence"][0]["page_id"] == 111}
        self.assertEqual(d2101_parents, {"Đ95", "Đ9037"})


if __name__ == "__main__":
    unittest.main()
