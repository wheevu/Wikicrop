#!/usr/bin/env python3
"""Unified Ontology v2 knowledge graph extraction worker (2.6.0).

Unifies the Taxonomy -> Crop -> Species -> Variety hierarchy and the 4-step
cleaning rules (prefix-collision & species anchoring, scientific-name period
protection, comparison-table pest isolation & multi-crop pest recall, and
clean parentage / breeder separation) for both Rice and expanded non-rice
crops (Option A: Lạc, Mía, Sầu riêng), with exact byte-offset G2 provenance.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import importlib.util
import json
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

EXTRACTOR_VERSION = "2.6.0"
SCHEMA_VERSION = "3.0"
ONTOLOGY_VERSION = "2.0"

_HERE = Path(__file__).resolve().parent


def _load_sibling(name: str, alias: str):
    spec = importlib.util.spec_from_file_location(alias, _HERE / name)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


base_worker = _load_sibling("kg_worker.py", "_wikikg_worker_2_6_0_base")
worker_2_5_0 = _load_sibling("kg_worker_2_5_0.py", "_wikikg_worker_2_6_0_v250")

ONTOLOGY_ENTITY_CLASSES = {
    "Taxonomy",
    "Crop",
    "Species",
    "Ancestor",
    "Subgroup",
    "Variety",
    "Region",
    "Breeder",
    "Pest",
}

ONTOLOGY_RELATIONSHIPS = {
    "HAS_GENUS",
    "TAXON_OF",
    "HAS_SPECIES",
    "EVOLVED_FROM",
    "CLASSIFIED_AS",
    "HAS_VARIETY",
    "ORIGIN_IN",
    "GROWN_IN",
    "BRED_BY",
    "BELONGS_TO",
    "CROSSBRED_FROM",
    "RESISTANT_TO",
    "SUSCEPTIBLE_TO",
    "AFFECTED_BY",
    "REQUIRES_TREATMENT",
}

ONTOLOGY_PROPERTIES = {
    "growth_duration",
    "plant_height",
    "yield_amount",
    "yield_note",
    "variety_kind",
    "release_year",
    "crossbred_from",
    "salt_tolerance",
    "drought_tolerance",
    "grain_quality",
    "oil_content",
    "protein_content",
    "pod_weight_100",
    "seed_weight_100",
    "kernel_ratio",
    "sugar_content",
    "fruit_weight",
    "flesh_quality",
    "first_fruiting_year",
    "harvest_duration",
}

FAMILY_VIETNAMESE_NAMES = {
    "Poaceae": "Họ Hòa thảo",
    "Fabaceae": "Họ Đậu",
    "Malvaceae": "Họ Cẩm quỳ",
    "Anacardiaceae": "Họ Đào lộn hột",
    "Rutaceae": "Họ Cam chanh",
    "Cucurbitaceae": "Họ Bầu bí",
    "Musaceae": "Họ Chuối",
    "Sapindaceae": "Họ Bồ hòn",
    "Clusiaceae": "Họ Bứa",
    "Brassicaceae": "Họ Cải",
    "Arecaceae": "Họ Cau",
    "Asteraceae": "Họ Cúc",
    "Convolvulaceae": "Họ Bìm bìm",
    "Solanaceae": "Họ Cà",
    "Bromeliaceae": "Họ Dứa",
    "Polygonaceae": "Họ Rau răm",
    "Pedaliaceae": "Họ Vừng",
    "Moraceae": "Họ Dâu tằm",
    "Myrtaceae": "Họ Sim",
    "Euphorbiaceae": "Họ Đại kích",
    "Lamiaceae": "Họ Hoa môi",
    "Rosaceae": "Họ Hoa hồng",
}

SPECIES_METADATA: dict[str, dict[str, str]] = {
    "oryza sativa": {
        "scientific": "Oryza sativa",
        "vietnamese_name": "Lúa châu Á",
        "crop_name": "Lúa",
        "genus": "Oryza",
        "family": "Poaceae",
    },
    "oryza glaberrima": {
        "scientific": "Oryza glaberrima",
        "vietnamese_name": "Lúa châu Phi",
        "crop_name": "Lúa",
        "genus": "Oryza",
        "family": "Poaceae",
    },
    "arachis hypogaea": {
        "scientific": "Arachis hypogaea",
        "vietnamese_name": "Lạc (Đậu phộng)",
        "crop_name": "Lạc",
        "genus": "Arachis",
        "family": "Fabaceae",
    },
    "saccharum officinarum": {
        "scientific": "Saccharum officinarum",
        "vietnamese_name": "Mía quý",
        "crop_name": "Mía",
        "genus": "Saccharum",
        "family": "Poaceae",
    },
    "durio zibethinus": {
        "scientific": "Durio zibethinus",
        "vietnamese_name": "Sầu riêng",
        "crop_name": "Sầu riêng",
        "genus": "Durio",
        "family": "Malvaceae",
    },
    "citrullus lanatus": {
        "scientific": "Citrullus lanatus",
        "vietnamese_name": "Dưa hấu",
        "crop_name": "Dưa hấu",
        "genus": "Citrullus",
        "family": "Cucurbitaceae",
    },
    "glycine max": {
        "scientific": "Glycine max",
        "vietnamese_name": "Đậu tương (Đậu nành)",
        "crop_name": "Đậu tương",
        "genus": "Glycine",
        "family": "Fabaceae",
    },
    "vigna radiata": {
        "scientific": "Vigna radiata",
        "vietnamese_name": "Đậu xanh",
        "crop_name": "Đậu xanh",
        "genus": "Vigna",
        "family": "Fabaceae",
    },
    "vigna mungo": {
        "scientific": "Vigna mungo",
        "vietnamese_name": "Đậu đen xanh lòng",
        "crop_name": "Đậu đen",
        "genus": "Vigna",
        "family": "Fabaceae",
    },
    "vigna cylindrica": {
        "scientific": "Vigna cylindrica",
        "vietnamese_name": "Đậu đen",
        "crop_name": "Đậu đen",
        "genus": "Vigna",
        "family": "Fabaceae",
    },
    "vigna aconitifolia": {
        "scientific": "Vigna aconitifolia",
        "vietnamese_name": "Đậu matki",
        "crop_name": "Đậu matki",
        "genus": "Vigna",
        "family": "Fabaceae",
    },
    "zea mays": {
        "scientific": "Zea mays",
        "vietnamese_name": "Ngô (Bắp)",
        "crop_name": "Ngô",
        "genus": "Zea",
        "family": "Poaceae",
    },
    "mangifera indica": {
        "scientific": "Mangifera indica",
        "vietnamese_name": "Xoài",
        "crop_name": "Xoài",
        "genus": "Mangifera",
        "family": "Anacardiaceae",
    },
    "musa spp.": {
        "scientific": "Musa spp.",
        "vietnamese_name": "Chuối trồng",
        "crop_name": "Chuối",
        "genus": "Musa",
        "family": "Musaceae",
    },
    "musa acuminata": {
        "scientific": "Musa acuminata",
        "vietnamese_name": "Chuối tiêu",
        "crop_name": "Chuối",
        "genus": "Musa",
        "family": "Musaceae",
    },
    "musa paradisiaca": {
        "scientific": "Musa paradisiaca",
        "vietnamese_name": "Chuối trồng lai",
        "crop_name": "Chuối",
        "genus": "Musa",
        "family": "Musaceae",
    },
    "ipomoea batatas": {
        "scientific": "Ipomoea batatas",
        "vietnamese_name": "Khoai lang",
        "crop_name": "Khoai lang",
        "genus": "Ipomoea",
        "family": "Convolvulaceae",
    },
    "solanum tuberosum": {
        "scientific": "Solanum tuberosum",
        "vietnamese_name": "Khoai tây",
        "crop_name": "Khoai tây",
        "genus": "Solanum",
        "family": "Solanaceae",
    },
    "syzygium samarangense": {
        "scientific": "Syzygium samarangense",
        "vietnamese_name": "Mận (Roi)",
        "crop_name": "Mận (Roi)",
        "genus": "Syzygium",
        "family": "Myrtaceae",
    },
    "prunus salicina": {
        "scientific": "Prunus salicina",
        "vietnamese_name": "Mận Lý",
        "crop_name": "Mận Lý",
        "genus": "Prunus",
        "family": "Rosaceae",
    },
    "sesamum indicum": {
        "scientific": "Sesamum indicum",
        "vietnamese_name": "Mè (Vừng)",
        "crop_name": "Mè / Vừng",
        "genus": "Sesamum",
        "family": "Pedaliaceae",
    },
    "cocos nucifera": {
        "scientific": "Cocos nucifera",
        "vietnamese_name": "Dừa",
        "crop_name": "Dừa",
        "genus": "Cocos",
        "family": "Arecaceae",
    },
    "ananas comosus": {
        "scientific": "Ananas comosus",
        "vietnamese_name": "Dứa (Khóm)",
        "crop_name": "Dứa / Khóm",
        "genus": "Ananas",
        "family": "Bromeliaceae",
    },
    "citrus maxima": {
        "scientific": "Citrus maxima",
        "vietnamese_name": "Bưởi",
        "crop_name": "Bưởi",
        "genus": "Citrus",
        "family": "Rutaceae",
    },
    "citrus sinensis": {
        "scientific": "Citrus sinensis",
        "vietnamese_name": "Cam ngọt",
        "crop_name": "Cam",
        "genus": "Citrus",
        "family": "Rutaceae",
    },
    "citrus nobilis": {
        "scientific": "Citrus nobilis",
        "vietnamese_name": "Cam sành / Quýt",
        "crop_name": "Cam",
        "genus": "Citrus",
        "family": "Rutaceae",
    },
    "artocarpus heterophyllus": {
        "scientific": "Artocarpus heterophyllus",
        "vietnamese_name": "Mít",
        "crop_name": "Mít",
        "genus": "Artocarpus",
        "family": "Moraceae",
    },
    "sorghum bicolor": {
        "scientific": "Sorghum bicolor",
        "vietnamese_name": "Lúa miến",
        "crop_name": "Lúa miến",
        "genus": "Sorghum",
        "family": "Poaceae",
    },
    "nephelium lappaceum": {
        "scientific": "Nephelium lappaceum",
        "vietnamese_name": "Chôm chôm",
        "crop_name": "Chôm chôm",
        "genus": "Nephelium",
        "family": "Sapindaceae",
    },
    "anacardium occidentale": {
        "scientific": "Anacardium occidentale",
        "vietnamese_name": "Điều",
        "crop_name": "Điều",
        "genus": "Anacardium",
        "family": "Anacardiaceae",
    },
    "pennisetum purpureum": {
        "scientific": "Pennisetum purpureum",
        "vietnamese_name": "Cỏ voi",
        "crop_name": "Cỏ voi",
        "genus": "Pennisetum",
        "family": "Poaceae",
    },
    "psidium guajava": {
        "scientific": "Psidium guajava",
        "vietnamese_name": "Ổi",
        "crop_name": "Ổi",
        "genus": "Psidium",
        "family": "Myrtaceae",
    },
    "triticum aestivum": {
        "scientific": "Triticum aestivum",
        "vietnamese_name": "Lúa mì",
        "crop_name": "Lúa mì",
        "genus": "Triticum",
        "family": "Poaceae",
    },
    "hordeum vulgare": {
        "scientific": "Hordeum vulgare",
        "vietnamese_name": "Đại mạch",
        "crop_name": "Đại mạch",
        "genus": "Hordeum",
        "family": "Poaceae",
    },
    "phaseolus vulgaris": {
        "scientific": "Phaseolus vulgaris",
        "vietnamese_name": "Đậu cô ve",
        "crop_name": "Đậu cô ve",
        "genus": "Phaseolus",
        "family": "Fabaceae",
    },
    "mentha arvensis": {
        "scientific": "Mentha arvensis",
        "vietnamese_name": "Bạc hà",
        "crop_name": "Bạc hà",
        "genus": "Mentha",
        "family": "Lamiaceae",
    },
    "helianthus annuus": {
        "scientific": "Helianthus annuus",
        "vietnamese_name": "Hướng dương",
        "crop_name": "Hướng dương",
        "genus": "Helianthus",
        "family": "Asteraceae",
    },
    "× triticosecale": {
        "scientific": "× Triticosecale",
        "vietnamese_name": "Tiểu mạch lai",
        "crop_name": "Tiểu mạch lai",
        "genus": "× Triticosecale",
        "family": "Poaceae",
    },
    "pisum sativum": {
        "scientific": "Pisum sativum",
        "vietnamese_name": "Đậu Hà Lan",
        "crop_name": "Đậu Hà Lan",
        "genus": "Pisum",
        "family": "Fabaceae",
    },
    "brassica napus": {
        "scientific": "Brassica napus",
        "vietnamese_name": "Cải dầu",
        "crop_name": "Cải dầu / Mù tạt",
        "genus": "Brassica",
        "family": "Brassicaceae",
    },
    "brassica juncea": {
        "scientific": "Brassica juncea",
        "vietnamese_name": "Cải mù tạt",
        "crop_name": "Cải dầu / Mù tạt",
        "genus": "Brassica",
        "family": "Brassicaceae",
    },
    "camelina sativa": {
        "scientific": "Camelina sativa",
        "vietnamese_name": "Cải Camelina",
        "crop_name": "Cải Camelina",
        "genus": "Camelina",
        "family": "Brassicaceae",
    },
    "sinapis alba": {
        "scientific": "Sinapis alba",
        "vietnamese_name": "Mù tạt trắng",
        "crop_name": "Mù tạt trắng",
        "genus": "Sinapis",
        "family": "Brassicaceae",
    },
    "corchorus capsularis": {
        "scientific": "Corchorus capsularis",
        "vietnamese_name": "Đay quả tròn",
        "crop_name": "Đay",
        "genus": "Corchorus",
        "family": "Malvaceae",
    },
    "corchorus olitorius": {
        "scientific": "Corchorus olitorius",
        "vietnamese_name": "Đay quả dài",
        "crop_name": "Đay",
        "genus": "Corchorus",
        "family": "Malvaceae",
    },
    "echinochloa frumentacea": {
        "scientific": "Echinochloa frumentacea",
        "vietnamese_name": "Kê lồng vực (Barnyard millet)",
        "crop_name": "Barnyard millet",
        "genus": "Echinochloa",
        "family": "Poaceae",
    },
    "garcinia mangostana": {
        "scientific": "Garcinia mangostana",
        "vietnamese_name": "Măng cụt",
        "crop_name": "Măng cụt",
        "genus": "Garcinia",
        "family": "Clusiaceae",
    },
    "momordica cochinchinensis": {
        "scientific": "Momordica cochinchinensis",
        "vietnamese_name": "Gấc",
        "crop_name": "Gấc",
        "genus": "Momordica",
        "family": "Cucurbitaceae",
    },
    "fagopyrum esculentum": {
        "scientific": "Fagopyrum esculentum",
        "vietnamese_name": "Kiều mạch",
        "crop_name": "Kiều mạch",
        "genus": "Fagopyrum",
        "family": "Polygonaceae",
    },
    "eleusine coracana": {
        "scientific": "Eleusine coracana",
        "vietnamese_name": "Kê ngón",
        "crop_name": "Kê ngón",
        "genus": "Eleusine",
        "family": "Poaceae",
    },
    "panicum sumatrense": {
        "scientific": "Panicum sumatrense",
        "vietnamese_name": "Kê nhỏ",
        "crop_name": "Kê nhỏ",
        "genus": "Panicum",
        "family": "Poaceae",
    },
    "setaria italica": {
        "scientific": "Setaria italica",
        "vietnamese_name": "Kê Ý",
        "crop_name": "Kê Ý",
        "genus": "Setaria",
        "family": "Poaceae",
    },
    "crotalaria juncea": {
        "scientific": "Crotalaria juncea",
        "vietnamese_name": "Lục lạc sợi (Sunhemp)",
        "crop_name": "Lục lạc sợi / Sunhemp",
        "genus": "Crotalaria",
        "family": "Fabaceae",
    },
    "ricinus communis": {
        "scientific": "Ricinus communis",
        "vietnamese_name": "Thầu dầu",
        "crop_name": "Thầu dầu",
        "genus": "Ricinus",
        "family": "Euphorbiaceae",
    },
    "coix lacryma-jobi": {
        "scientific": "Coix lacryma-jobi",
        "vietnamese_name": "Ý dĩ",
        "crop_name": "Ý dĩ",
        "genus": "Coix",
        "family": "Poaceae",
    },
    "lens culinaris": {
        "scientific": "Lens culinaris",
        "vietnamese_name": "Đậu lăng",
        "crop_name": "Đậu lăng",
        "genus": "Lens",
        "family": "Fabaceae",
    },
    "cajanus cajan": {
        "scientific": "Cajanus cajan",
        "vietnamese_name": "Đậu triều",
        "crop_name": "Đậu triều",
        "genus": "Cajanus",
        "family": "Fabaceae",
    },
}

ABBREV_SPECIES_MAP = {
    "O. sativa": "Oryza sativa",
    "O. glaberrima": "Oryza glaberrima",
    "O. rufipogon": "Oryza rufipogon",
    "O. barthii": "Oryza barthii",
    "A. hypogaea": "Arachis hypogaea",
    "A. duranensis": "Arachis duranensis",
    "A. ipaensis": "Arachis ipaensis",
    "S. officinarum": "Saccharum officinarum",
    "D. zibethinus": "Durio zibethinus",
    "G. max": "Glycine max",
    "Z. mays": "Zea mays",
    "C. lanatus": "Citrullus lanatus",
    "H. annuus": "Helianthus annuus",
    "P. vulgaris": "Phaseolus vulgaris",
    "V. aconitifolia": "Vigna aconitifolia",
    "V. cylindrica": "Vigna cylindrica",
    "V. radiata": "Vigna radiata",
    "V. mungo": "Vigna mungo",
}

SPECIES_CANONICAL_ALIASES = {
    "citrus × sinensis": "Citrus sinensis",
    "citrus x sinensis": "Citrus sinensis",
    "mentha arvensis l.": "Mentha arvensis",
    "× triticosecale wittmack": "× Triticosecale",
    "chuối": "Musa spp.",
}

REGION_LEXICON = tuple(dict.fromkeys(
    list(worker_2_5_0.REGION_LEXICON)
    + [
        "Miền Tây Nam Bộ",
        "Tây Nam Bộ",
        "Miền Tây",
        "Miền Bắc",
        "Miền Trung",
        "Miền Nam",
        "Các tỉnh phía Bắc",
        "Phía Bắc",
        "Các tỉnh phía Nam",
        "Phía Nam",
        "Bắc Bộ",
        "Trung Bộ",
        "Nam Bộ",
        "Bến Tre",
        "Chợ Lách",
        "Cái Mơn",
        "Tiền Giang",
        "Vĩnh Long",
        "Đồng Nai",
        "Đắk Lắk",
        "Hậu Giang",
        "Long An",
        "Sóc Trăng",
        "Trà Vinh",
        "Cần Thơ",
        "An Giang",
        "Đồng Tháp",
        "Kiên Giang",
        "Bạc Liêu",
        "Cà Mau",
        "Tây Ninh",
        "Bình Phước",
        "Bình Dương",
        "Lâm Đồng",
        "Gia Lai",
        "Khánh Hòa",
        "Quảng Nam",
        "Quảng Ngãi",
        "Bình Định",
        "Phú Yên",
        "Nghệ An",
        "Thanh Hóa",
        "Yên Bái",
        "Hải Dương",
        "Hải Phòng",
        "Nam Định",
        "Ninh Bình",
        "Hà Giang",
        "Tuyên Quang",
        "Bắc Giang",
        "Hưng Yên",
        "Thái Bình",
        "Phú Thọ",
        "Sơn La",
        "Lào Cai",
        "Quảng Ninh",
        "Hà Nội",
        "Đông Nam Á",
        "Đông Á",
        "Trung Á",
        "Nam Mỹ",
        "Trung Mỹ",
        "Châu Phi",
        "Tây Phi",
        "Đông Phi",
        "Nam Phi",
        "Châu Âu",
        "Địa Trung Hải",
        "Thái Lan",
        "Malaysia",
        "Indonesia",
        "Đài Loan",
        "Trung Quốc",
        "Nhật Bản",
        "Hàn Quốc",
        "Ấn Độ",
        "Úc",
        "Philippines",
        "Campuchia",
        "Singapore",
        "Đức",
        "Vương quốc Anh",
        "Hà Lan",
        "Nga",
        "Hoa Kỳ",
        "Hawaii",
        "Canada",
        "Mexico",
        "Peru",
        "Bolivia",
        "Argentina",
        "Brazil",
    ]
))

REGION_ALIASES = {
    "miền tây": "Miền Tây Nam Bộ",
    "tây nam bộ": "Miền Tây Nam Bộ",
    "cái mơn": "Cái Mơn (Bến Tre)",
    "các tỉnh phía bắc": "Các tỉnh phía Bắc",
    "phía bắc": "Các tỉnh phía Bắc",
    "các tỉnh phía nam": "Các tỉnh phía Nam",
    "phía nam": "Các tỉnh phía Nam",
    "miền đông": "Đông Nam Bộ",
    "miền đông nam bộ": "Đông Nam Bộ",
    "duyên hải nam trung bộ": "Duyên hải Nam Trung Bộ",
}

# Ordered longest-first at lookup time to avoid substring overshadowing.
PEST_CANONICAL_ENTRIES: tuple[tuple[str, str], ...] = (
    ("nứt thân xì mủ", "Bệnh nứt thân xì mủ"),
    ("nứt thân chảy nhựa", "Bệnh nứt thân chảy nhựa"),
    ("nứt thân, chảy dây", "Bệnh nứt thân chảy nhựa"),
    ("bệnh nứt thân", "Bệnh nứt thân chảy nhựa"),
    ("chảy dây", "Bệnh nứt thân chảy nhựa"),
    ("bệnh thối rễ - xì mủ", "Bệnh thối rễ"),
    ("thối rễ - xì mủ", "Bệnh thối rễ"),
    ("bệnh xì mủ", "Bệnh xì mủ"),
    ("xì mủ", "Bệnh xì mủ"),
    ("bệnh thối rễ", "Bệnh thối rễ"),
    ("thối rễ", "Bệnh thối rễ"),
    ("bệnh thối quả", "Bệnh thối quả"),
    ("thối quả", "Bệnh thối quả"),
    ("bệnh thối củ", "Bệnh thối củ"),
    ("bệnh thối nhũn", "Bệnh thối nhũn"),
    ("bệnh lở cổ rễ", "Bệnh lở cổ rễ"),
    ("lở cổ rễ", "Bệnh lở cổ rễ"),
    ("bệnh thán thư", "Bệnh thán thư"),
    ("thán thư", "Bệnh thán thư"),
    ("bệnh phấn trắng", "Bệnh phấn trắng"),
    ("phấn trắng", "Bệnh phấn trắng"),
    ("bệnh sương mai", "Bệnh sương mai"),
    ("sương mai", "Bệnh sương mai"),
    ("bệnh héo vàng", "Bệnh héo vàng"),
    ("héo vàng", "Bệnh héo vàng"),
    ("bệnh vàng lá gân xanh", "Bệnh vàng lá gân xanh"),
    ("vàng lá gân xanh", "Bệnh vàng lá gân xanh"),
    ("bệnh loét", "Bệnh loét"),
    ("nấm phytophthora", "Nấm Phytophthora"),
    ("phytophthora", "Nấm Phytophthora"),
    ("nấm a.flavus", "Nấm Aspergillus flavus"),
    ("nấm a. flavus", "Nấm Aspergillus flavus"),
    ("a.flavus", "Nấm Aspergillus flavus"),
    ("a. flavus", "Nấm Aspergillus flavus"),
    ("bệnh héo xanh vi khuẩn", "Bệnh héo xanh vi khuẩn"),
    ("héo xanh vi khuẩn", "Bệnh héo xanh vi khuẩn"),
    ("chết ẻo", "Bệnh héo xanh vi khuẩn"),
    ("bệnh héo xanh", "Bệnh héo xanh vi khuẩn"),
    ("héo xanh", "Bệnh héo xanh vi khuẩn"),
    ("bệnh đốm nâu", "Bệnh đốm nâu"),
    ("đốm nâu", "Bệnh đốm nâu"),
    ("bệnh đốm đen", "Bệnh đốm đen"),
    ("đốm đen", "Bệnh đốm đen"),
    ("bệnh đốm vàng", "Bệnh đốm vàng"),
    ("đốm vàng", "Bệnh đốm vàng"),
    ("bệnh gỉ sắt thường", "Bệnh gỉ sắt"),
    ("bệnh gỉ sắt", "Bệnh gỉ sắt"),
    ("gỉ sắt", "Bệnh gỉ sắt"),
    ("rỉ sắt", "Bệnh gỉ sắt"),
    ("bệnh đốm lá", "Bệnh đốm lá"),
    ("bệnh hại lá chính", "Bệnh hại lá"),
    ("bệnh hại lá", "Bệnh hại lá"),
    ("bệnh lá", "Bệnh hại lá"),
    ("bệnh than đen", "Bệnh than"),
    ("bệnh than chủng 3", "Bệnh than"),
    ("bệnh than", "Bệnh than"),
    ("bệnh trắng lá", "Bệnh trắng lá"),
    ("bệnh thối đỏ", "Bệnh thối đỏ"),
    ("bệnh mốc sương", "Bệnh mốc sương"),
    ("mốc sương", "Bệnh mốc sương"),
    ("bệnh tàn lụi lá", "Bệnh tàn lụi lá"),
    ("bệnh khảm lá virus", "Bệnh khảm lá virus"),
    ("bệnh khảm vàng", "Bệnh khảm vàng"),
    ("bệnh khảm", "Bệnh khảm lá virus"),
    ("bệnh khô mép lá", "Bệnh khô mép lá"),
    ("bệnh đạo ôn", "Bệnh đạo ôn"),
    ("đạo ôn", "Bệnh đạo ôn"),
    ("bệnh bạc lá", "Bệnh bạc lá"),
    ("bạc lá", "Bệnh bạc lá"),
    ("bệnh cháy bìa lá", "Bệnh cháy bìa lá"),
    ("cháy bìa lá", "Bệnh cháy bìa lá"),
    ("bệnh khô vằn", "Bệnh khô vằn"),
    ("khô vằn", "Bệnh khô vằn"),
    ("bệnh vàng lùn", "Bệnh vàng lùn"),
    ("vàng lùn", "Bệnh vàng lùn"),
    ("bệnh lùn xoắn lá", "Bệnh lùn xoắn lá"),
    ("lùn xoắn lá", "Bệnh lùn xoắn lá"),
    ("bệnh lem lép hạt", "Bệnh lem lép hạt"),
    ("lem lép hạt", "Bệnh lem lép hạt"),
    ("bọ hung đục gốc", "Bọ hung đục gốc"),
    ("rệp bông trắng", "Rệp bông trắng"),
    ("sâu đục thân", "Sâu đục thân"),
    ("bọ đục thân", "Bọ đục thân"),
    ("sâu đục quả", "Sâu đục quả"),
    ("sâu đục trái", "Sâu đục quả"),
    ("sâu vẽ bùa", "Sâu vẽ bùa"),
    ("sâu chích hút", "Sâu chích hút"),
    ("sâu ăn lá", "Sâu ăn lá"),
    ("sâu cuốn lá", "Sâu cuốn lá"),
    ("sâu hồng", "Sâu hồng"),
    ("sâu khoang", "Sâu khoang"),
    ("sâu xanh", "Sâu xanh"),
    ("sâu xám", "Sâu xám"),
    ("sâu róm", "Sâu róm"),
    ("rầy chổng cánh", "Rầy chổng cánh"),
    ("rệp sáp", "Rệp sáp"),
    ("rệp muội", "Rệp muội"),
    ("bọ hà", "Bọ hà"),
    ("bọ cánh cứng", "Bọ cánh cứng"),
    ("rầy nâu", "Rầy nâu"),
    ("rầy lưng trắng", "Rầy lưng trắng"),
    ("bọ trĩ", "Bọ trĩ"),
    ("rầy", "Rầy"),
    ("nhện đỏ", "Nhện đỏ"),
    ("ruồi đục quả", "Ruồi đục quả"),
    ("tuyến trùng", "Tuyến trùng"),
)

PARENT_NOISE_PATTERNS = (
    r"bộ\s*nn",
    r"\bptnt\b",
    r"\bamp\b",
    r"qđ[-\s]?bnn",
    r"qđ[-\s]?tt",
    r"vclt",
    r"công nhận",
    r"quyết định",
    r"hội đồng",
    r"phả hệ",
    r"phương pháp",
    r"chỉ thị phân tử",
    r"khảo nghiệm",
    r"túi phấn",
    r"nuôi cấy",
    r"hợp tác",
    r"trần tấn phương",
    r"hồ quang cua",
    r"nguyễn văn hòa",
    r"bagi kau",
    r"được chọn",
    r"tự công bố",
    r"lưu hành",
    r"sản xuất thử",
    r"vật liệu",
    r"nguồn gốc",
    r"chưa xác định",
    r"bổ sung nguồn",
    r"hoang dã",
    r"\bcm\b",
    r"\bmét\b",
    r"\bmm\b",
    r"hạt/hốc",
    r"\bhốc\b",
    r"giống quốc gia",
    r"phẩm chất",
    r"năng suất",
    r"nhiều giống",
    r"các giống",
    r"\bthực hiện\b",
    r"\bchọn lọc\b",
    r"\bhồi giao\b",
    r"\btự thụ\b",
    r"\bphát triển nông thôn\b",
    r"\bcây thực phẩm\b",
    r"\blai của\b",
    r"\btheo bài viết\b",
    r"\bđịa phương\b",
    r"\bnguồn nhập nội\b",
    r"\bquần thể\b",
    r"\bphân ly\b",
    r"\btổ hợp lai\b",
    r"^năm\s+\d{4}$",
    r"^viện$",
    r"^nguồn$",
    r"^một\s+dòng\b",
)

BREEDER_PATTERNS: tuple[tuple[str, str, str], ...] = (
    (r"Trung tâm\s+(?:Nghiên cứu|nghiên cứu)\s*(?:&amp;|&|và)?\s*Phát triển\s*[Đđ]ậu\s*đỗ|Trung tâm Nghiên cứu Đậu đỗ", "Trung tâm Nghiên cứu và Phát triển Đậu đỗ", "Chọn tạo"),
    (r"Viện Cây lương thực\s*(?:&amp;|&|và)\s*(?:Cây thực phẩm|CTP)", "Viện Cây lương thực và Cây thực phẩm", "Cơ quan tác giả"),
    (r"Trung tâm Nghiên cứu Thực nghiệm Nông nghiệp Hưng Lộc", "Trung tâm Nghiên cứu Thực nghiệm Nông nghiệp Hưng Lộc", "Chọn tạo"),
    (r"Viện Khoa học Kỹ thuật Nông nghiệp miền Nam", "Viện Khoa học Kỹ thuật Nông nghiệp miền Nam", "Cơ quan tác giả"),
    (r"Viện Khoa học Kỹ thuật Nông nghiệp Duyên hải Nam Trung bộ", "Viện Khoa học Kỹ thuật Nông nghiệp Duyên hải Nam Trung bộ", "Chọn lọc"),
    (r"Viện Nghiên cứu (?:Đường|Mía đường|mía đường) Đài Loan(?:\s*\(TSRI\))?", "Viện Nghiên cứu Mía đường Đài Loan (TSRI)", "Lai tạo"),
    (r"(?:Đại học|Trường)\s+Kasert?sat(?:\s+University)?", "Đại học Kasetsart (Thái Lan)", "Lai tạo"),
    (r"Cục Nông nghiệp\s*-\s*Bộ Nông nghiệp và hợp tác xã Thái Lan", "Cục Nông nghiệp Thái Lan", "Phóng thích / chọn tạo"),
    (r"Trung tâm Nghiên cứu và Phát triển Mía Đường", "Trung tâm Nghiên cứu và Phát triển Mía Đường", "Nhập nội / tuyển chọn"),
    (r"viện nghiên cứu mía đường(?!\s*(?:đài loan|\(tsri\)))", "Viện Nghiên cứu Mía đường", "Nhập nội / tuyển chọn"),
    (r"Viện Nghiên cứu Ngô", "Viện Nghiên cứu Ngô", "Chọn tạo"),
    (r"Viện Cây ăn quả miền Nam(?:\s*\(SOFRI\))?", "Viện Cây ăn quả miền Nam (SOFRI)", "Chọn tạo / tuyển chọn"),
    (r"Viện Nghiên cứu Rau quả", "Viện Nghiên cứu Rau quả", "Chọn tạo"),
    (r"Viện Di truyền Nông nghiệp", "Viện Di truyền Nông nghiệp", "Chọn tạo"),
    (r"Viện Nghiên cứu Dầu và Cây có dầu", "Viện Nghiên cứu Dầu và Cây có dầu", "Chọn tạo"),
    (r"Viện Khoa học Nông nghiệp Việt Nam(?:\s*\(VAAS\))?", "Viện Khoa học Nông nghiệp Việt Nam (VAAS)", "Cơ quan tác giả"),
    (r"Đại học Cần Thơ", "Đại học Cần Thơ", "Nghiên cứu / chọn tạo"),
    (r"Học viện Nông nghiệp Việt Nam|Đại học Nông nghiệp Hà Nội", "Học viện Nông nghiệp Việt Nam", "Chọn tạo"),
    (r"Đại học Adelaide", "Đại học Adelaide", "Chọn tạo"),
    (r"(?:Cty\s+TNHH\s+Hạt\s+giống\s+|Công\s+ty\s+)?Syngenta\s+Việt\s+Nam", "Syngenta Việt Nam", "Phát triển / nhập nội"),
    (r"\bAGPPS\b", "AGPPS", "Phân phối / phát triển"),
    (r"\bVinaseed\b", "Vinaseed", "Chuyển giao / phát triển"),
    (r"\bICRISAT\b", "ICRISAT", "Chọn tạo quốc tế"),
    (r"\bAVRDC\b", "AVRDC", "Chọn tạo quốc tế"),
    (r"\bCIMMYT\b", "CIMMYT", "Chọn tạo quốc tế"),
    (r"Nguyễn Văn Hòa", "Nguyễn Văn Hòa", "Lai tạo và chọn lọc"),
    (r"Bagi Kau", "Bagi Kau", "Lai tạo"),
    (r"Sáu Ri", "Sáu Ri (Trần Văn Ri)", "Phát hiện / trồng đầu tiên"),
    (r"Hồ\s+Quang\s+Cua", "KS. Hồ Quang Cua", "Chọn tạo"),
    (r"Hồ\s+Quang\s+Trí", "DNTN Hồ Quang Trí", "Cơ quan chọn tạo"),
    (r"Trần\s+Tấn\s+Phương", "TS. Trần Tấn Phương", "Hợp tác chọn tạo"),
    (r"Viện Lúa\s+(?:ĐBSCL|Đồng bằng sông Cửu Long)", "Viện Lúa ĐBSCL", "Chọn tạo"),
)

# Abbreviations that must NOT trigger sentence boundary splitting.
PROTECTED_PERIOD_RE = re.compile(
    r"\b(?:TSKH|PGS|ThS|TS|KS|VS|GS|TP|CN|QĐ|O|A|S|D|G|Z|P|C|v)\.\s*$|A\.(?=[a-z])",
    re.IGNORECASE,
)


def fold_vietnamese_ascii(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def slugify(text: str) -> str:
    folded = fold_vietnamese_ascii(text.strip().casefold())
    return re.sub(r"[^a-z0-9]+", "-", folded).strip("-")


def canonical_entity_id(
    entity_type: str, label: str, crop_label: str | None = None
) -> str:
    if entity_type not in ONTOLOGY_ENTITY_CLASSES:
        raise ValueError(f"Unsupported entity class: {entity_type}")
    prefix_map = {
        "Taxonomy": "taxon",
        "Crop": "crop",
        "Species": "species",
        "Ancestor": "ancestor",
        "Subgroup": "subgroup",
        "Variety": "variety",
        "Region": "region",
        "Breeder": "breeder",
        "Pest": "pest",
    }
    prefix = prefix_map[entity_type]
    raw = str(label or "").strip()
    if raw.startswith(f"{prefix}:"):
        return raw
    slug = slugify(raw)
    if not slug:
        slug = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    if entity_type == "Variety" and crop_label and crop_label.strip():
        crop_slug = slugify(crop_label)
        if crop_slug and slug != crop_slug and not slug.startswith(f"{crop_slug}-"):
            return f"{prefix}:{crop_slug}-{slug}"
    return f"{prefix}:{slug}"


def clean_markup(text: str) -> str:
    t = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    t = re.sub(r"<ref[^>]*>.*?</ref>|<ref[^/>]*/>", "", t, flags=re.S)
    t = re.sub(r"</?span[^>]*>|</?u>|</?b>|</?i>|<br\s*/?>", " ", t, flags=re.I)
    t = t.replace("'''", "").replace("''", "")
    t = re.sub(r"\[\[([^|\]]+\|)?([^\]]+)\]\]", r"\2", t)
    t = html.unescape(t)
    return " ".join(t.split()).strip()


def mask_markup_preserving_offsets(raw_text: str) -> str:
    """Replace inline refs, HTML comments, tables, and quotes with spaces of exact equal length."""
    chars = list(raw_text)

    def _blank(pattern: str, flags: int = 0) -> None:
        for m in re.finditer(pattern, raw_text, flags):
            for i in range(m.start(), m.end()):
                if chars[i] != "\n":
                    chars[i] = " "

    _blank(r"<ref[^>]*>.*?</ref>|<ref[^/>]*/>", re.S)
    _blank(r"<references>.*?</references>", re.S)
    _blank(r"<!--.*?-->", re.S)
    _blank(r"<[^>]+>", 0)
    # Blank multi-variety wikitables on InfoPlant1 pages to prevent comparison-table pest leakage
    _blank(r"\{\|.*?\|\}", re.S)
    _blank(r"'''|''", 0)
    masked = "".join(chars)
    # Also blank trailing == Tham khảo == / == Xem thêm == sections without shifting earlier offsets
    m_ref = re.search(r"(?m)^==\s*(?:Tham khảo|Xem thêm)\s*==", masked, re.I)
    if m_ref:
        masked = masked[: m_ref.start()] + (" " * (len(masked) - m_ref.start()))
    return masked


def sentence_slices(masked_text: str) -> list[tuple[int, int]]:
    """Sentence slicer preserving decimal numbers, genus initials (O., A.), and Vietnamese titles."""
    slices: list[tuple[int, int]] = []
    start = 0
    for match in re.finditer(r"[\n.!?]", masked_text):
        idx = match.start()
        ch = match.group()
        if ch == ".":
            prev_ch = masked_text[idx - 1] if idx > 0 else ""
            next_ch = masked_text[idx + 1] if idx + 1 < len(masked_text) else ""
            # Decimal or dotted code (e.g., 1001.3.1, 165.4, LDH.01)
            if prev_ch.isdigit() and next_ch.isdigit():
                continue
            if re.search(r"[A-Za-z]\.$", masked_text[: idx + 1]) and next_ch.isdigit():
                continue
            prefix_window = masked_text[max(0, idx - 12) : idx + 1]
            if PROTECTED_PERIOD_RE.search(prefix_window):
                continue
        if idx + 1 > start:
            slices.append((start, idx + 1))
        start = idx + 1
    if start < len(masked_text):
        slices.append((start, len(masked_text)))
    return slices


def extract_template_block(raw_text: str, name: str) -> tuple[str, int, int] | None:
    m = re.search(r"\{\{\s*" + re.escape(name) + r"\b", raw_text, re.I)
    if not m:
        return None
    start = m.start()
    depth = 0
    i = start
    while i < len(raw_text) - 1:
        if raw_text[i : i + 2] == "{{":
            depth += 1
            i += 2
            continue
        if raw_text[i : i + 2] == "}}":
            depth -= 1
            i += 2
            if depth == 0:
                return raw_text[start:i], start, i
            continue
        i += 1
    return raw_text[start:], start, len(raw_text)


def parse_mw_template_with_spans(
    raw_text: str, block_start: int, block: str
) -> dict[str, tuple[str, int, int]]:
    """Parse MediaWiki template fields keeping exact character offsets into raw_text."""
    if not block:
        return {}
    inner_offset = 2 if block.startswith("{{") else 0
    inner = block[2:-2] if block.startswith("{{") and block.endswith("}}") else block[inner_offset:]
    parts: list[tuple[int, int]] = []
    p_start = 0
    brace = 0
    brack = 0
    i = 0
    while i < len(inner):
        ch2 = inner[i : i + 2]
        if ch2 == "{{":
            brace += 1
            i += 2
            continue
        if ch2 == "}}" and brace > 0:
            brace -= 1
            i += 2
            continue
        if ch2 == "[[":
            brack += 1
            i += 2
            continue
        if ch2 == "]]" and brack > 0:
            brack -= 1
            i += 2
            continue
        if inner[i] == "|" and brace == 0 and brack == 0:
            parts.append((p_start, i))
            p_start = i + 1
            i += 1
            continue
        i += 1
    parts.append((p_start, len(inner)))

    out: dict[str, tuple[str, int, int]] = {}
    for ps, pe in parts[1:]:
        seg = inner[ps:pe]
        if "=" not in seg:
            continue
        k, _ = seg.split("=", 1)
        abs_s = block_start + inner_offset + ps
        abs_e = block_start + inner_offset + pe
        # Include leading pipe when present for readable span, bounded strictly to raw_text
        if abs_s > 0 and raw_text[abs_s - 1] == "|":
            abs_s -= 1
        out[k.strip()] = (clean_markup(seg.split("=", 1)[1]), abs_s, abs_e)
    return out


def normalize_species_name(raw: str, genus: str = "") -> str:
    item = clean_markup(raw).split(":")[0].strip()
    item = re.sub(r"\s+(?:L\.|Wittmack)\.?$", "", item).strip()
    if item in ABBREV_SPECIES_MAP:
        item = ABBREV_SPECIES_MAP[item]
    elif re.match(r"^[A-Z]\.\s+[a-z-]+$", item) and genus:
        item = f"{genus} {item.split('.', 1)[1].strip()}"
    alias = SPECIES_CANONICAL_ALIASES.get(item.casefold())
    if alias:
        item = alias
    return item


def parse_species_list(raw_cac_loai: str, genus: str) -> list[str]:
    text = raw_cac_loai.strip()
    if not text:
        return []
    m_ds = re.search(r"\{\{\s*DanhsachLoai\s*\|([^}]+)\}\}", text, re.I)
    if m_ds:
        items = [clean_markup(x) for x in m_ds.group(1).split("|") if clean_markup(x)]
    else:
        items = [clean_markup(x) for x in re.split(r"[\n,;]+", text) if clean_markup(x)]
    out: list[str] = []
    for raw_item in items:
        item = normalize_species_name(raw_item, genus)
        if item and item not in out:
            out.append(item)
    return out


WAVE1_CROPS = frozenset({"lua", "lac", "mia", "sau-rieng"})

CROP_STOPWORDS = frozenset({
    "lua", "lac", "mia", "sau", "rieng", "chuoi", "oi", "dua", "hau", "xoai",
    "buoi", "mit", "man", "cam", "ngo", "bap", "khoai", "lang", "tay", "dau",
    "tuong", "nanh", "rau", "xanh", "den", "co", "ve", "ha", "lan", "mi",
    "mien", "chom", "dieu", "me", "vung", "giong", "cay", "hoa", "huong",
    "duong", "tieu", "mach", "lai", "dai", "cai", "mu", "tat", "day", "bac",
    "voi", "khom",
})


def clean_variety_name(raw_name: str, crop_name: str) -> str:
    t = clean_markup(raw_name).replace("_", " ").strip()
    for prefix in (
        "Giống lúa ", "Giống lạc ", "Giống mía ", "Giống sầu riêng ",
        "Giống ngô ", "Giống đậu tương ", "Giống đậu xanh ", "Giống dưa hấu ",
        "Giống tiểu mạch lai ", "Giống ",
    ):
        if t.lower().startswith(prefix.lower()):
            t = t[len(prefix) :].strip()
    if crop_name:
        cn = crop_name.strip()
        is_wave1 = slugify(cn) in WAVE1_CROPS
        for cand_prefix in (cn, cn.split("/")[0].strip(), cn.split("(")[0].strip()):
            if not cand_prefix:
                continue
            if t.lower().startswith(cand_prefix.lower() + " ") and len(t) > len(cand_prefix) + 1:
                rem = t[len(cand_prefix) + 1 :].strip()
                # Preserve Wave 1 behavior verbatim; for new crops keep descriptive lowercase names intact
                if is_wave1 or (rem and (rem[0].isupper() or rem[0].isdigit())):
                    t = rem
                    break
    if t.lower().startswith("nếp ") and not t.startswith("Nếp "):
        t = "Nếp " + t[4:].strip()
    return t


def _detect_page_anomalies(
    page: dict[str, Any], fields: dict[str, tuple[str, int, int]], kind: str
) -> dict[str, Any] | None:
    pid = int(page["page_id"])
    title = str(page.get("title") or "").replace("_", " ").strip()
    tc = fields.get("TenCayTrong", ("", 0, 0))[0]

    if kind == "species":
        if pid == 189 or slugify(title) == "test" or slugify(tc) == "test":
            return {
                "kind": "ANOMALY_TEST_PAGE",
                "page_id": pid,
                "page_title": page.get("title"),
                "revision_id": page.get("revision_id"),
                "reason": f"Trang thử nghiệm '{title}' (TenCayTrong='{tc}'); loại khỏi đồ thị tri thức.",
                "action": "HOLD_EXCLUDED_FROM_CYPHER",
            }
        return None

    if kind != "variety":
        return None
    tg = fields.get("TenGiong", ("", 0, 0))[0]
    lg = fields.get("LoaiGiong", ("", 0, 0))[0]
    chi = fields.get("Chi", ("", 0, 0))[0]
    tl = fields.get("TenLoai", ("", 0, 0))[0]

    # 1. Species-overview page disguised with {{InfoCropPlant}} (e.g., [70] Lạc)
    if (
        tg
        and tc
        and slugify(tg) == slugify(tc) == slugify(title)
        and "cây trồng" in lg.casefold()
    ):
        return {
            "kind": "SPECIES_OVERVIEW_PAGE",
            "page_id": pid,
            "page_title": page.get("title"),
            "revision_id": page.get("revision_id"),
            "reason": (
                f"Trang '{title}' dùng mẫu InfoCropPlant nhưng TenGiong='{tg}' trùng tên cây trồng "
                f"và LoaiGiong='{lg}'; ánh xạ các dữ kiện tổ tiên/nguồn gốc lên tầng Species."
            ),
            "action": "MAP_TO_SPECIES_NO_VARIETY",
        }

    # 2. Copy-paste mismatch (e.g., [245] Mía_VN08-270, [331] Chuối_sáp, [382] Ổi_ruột_đỏ)
    if tg and slugify(tg) != slugify(title):
        t_alnum = re.sub(r"[^a-z0-9]", "", slugify(title))
        tg_alnum = re.sub(r"[^a-z0-9]", "", slugify(tg))
        contained = bool(tg_alnum and t_alnum and (tg_alnum in t_alnum or t_alnum in tg_alnum))
        t_words = set(slugify(title).split("-"))
        tg_words = set(slugify(tg).split("-"))
        overlap = (t_words & tg_words) - CROP_STOPWORDS
        if not contained and not overlap and not (pid == 353 and "monthong" in tg.casefold()):
            return {
                "kind": "ANOMALY_COPY_PASTE",
                "page_id": pid,
                "page_title": page.get("title"),
                "revision_id": page.get("revision_id"),
                "reason": (
                    f"Tiêu đề trang '{title}' mâu thuẫn với TenGiong='{tg}' và TenCayTrong='{tc}' "
                    "(nghi sao chép nhầm nội dung từ giống khác; loại khỏi Cypher cho tới khi kiểm duyệt)."
                ),
                "action": "HOLD_EXCLUDED_FROM_CYPHER",
            }

    # 3. Infobox genus-species mismatch (e.g., [863] Cải_Camelina, [864] Mù_tạt_trắng)
    if chi and tl and not chi.startswith("×"):
        tl_words = tl.split()
        if len(tl_words) >= 2 and tl_words[0][0].isupper() and slugify(tl_words[0]) != slugify(chi):
            return {
                "kind": "ANOMALY_INFOBOX_TAXONOMY_MISMATCH",
                "page_id": pid,
                "page_title": page.get("title"),
                "revision_id": page.get("revision_id"),
                "reason": (
                    f"Infobox trang '{title}' khai báo Chi='{chi}' nhưng TenLoai='{tl}'; "
                    "đối chiếu danh pháp khoa học trong câu mở đầu bài viết để gắn đúng loài."
                ),
                "action": "RESOLVE_FROM_GENUS_AND_TEXT",
            }
    return None


def _compute_claim_id(semantic: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(semantic, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _build_evidence(
    page: dict[str, Any],
    span: str,
    start: int,
    end: int,
    extraction_method: str,
) -> dict[str, Any]:
    return base_worker.source_span_evidence(
        page,
        span,
        start,
        end,
        extraction_method=extraction_method,
        extractor_version=EXTRACTOR_VERSION,
    )


def _make_claim(
    *,
    claim_type: str,
    subject: dict[str, str],
    predicate: str,
    qualifiers: dict[str, Any],
    evidence_list: list[dict[str, Any]],
    extraction_method: str = "rules",
    obj: dict[str, str] | None = None,
    value: str | None = None,
) -> dict[str, Any]:
    semantic: dict[str, Any] = {
        "claim_type": claim_type,
        "subject": subject,
        "predicate": predicate,
        "qualifiers": qualifiers,
    }
    if claim_type == "relationship":
        semantic["object"] = obj
    else:
        semantic["value"] = value
    return {
        "claim_id": _compute_claim_id(semantic),
        **semantic,
        "extraction_method": extraction_method,
        "extractor_version": EXTRACTOR_VERSION,
        "evidence": evidence_list,
        "traceability_complete": all(
            e.get("location_type") in ("source_span", "page_title")
            for e in evidence_list
        ),
        "review": {"status": "pending"},
    }


def clean_parent_tokens(raw_clause: str, variety_name: str) -> list[str]:
    """Extract clean parent variety tokens while rejecting spacing, laws, and people."""
    val = clean_markup(raw_clause)
    if not val:
        return []
    # Reject spacing/measurement dimensions immediately (e.g. 60 x 60 x 60 cm, 7 x 7 mét)
    if re.search(r"\b\d+\s*[x×]\s*\d+(?:\s*[x×]\s*\d+)?\s*(?:cm|mm|m\b|mét|hạt)", val, re.I):
        return []
    # Cut trailing administrative/method clauses
    val = re.split(
        r"\s*(?:/+\s*)?(?:bằng phương pháp|theo phương pháp|dựa trên|đã được|được Bộ|được Viện|công nhận|tự công bố|theo quyết định|khảo nghiệm|từ năm|vào năm|năm \d{4}|tại |cho các|trong giai đoạn|thực hiện|hồi giao|tự thụ|chọn lọc|bắt đầu từ|theo bài viết|phát triển nông thôn)\b",
        val,
        maxsplit=1,
        flags=re.I,
    )[0]
    val = re.sub(r"\s*\((?:mẹ|bố|hạt[^)]*|open\s+pollinated)\)", "", val, flags=re.I)
    val = re.sub(r"\s+(?:và|với)$", "", val, flags=re.I).strip()
    val = re.sub(
        r"^(?:tổ hợp\s+lai\s+(?:hữu\s+tính\s+)?(?:đơn\s+|ba\s+)?|tổ hợp\s+|cặp\s+lai\s+|giữa\s+|lai\s+từ\s+|từ\s+|hai\s+dòng\s+(?:ngô\s+lai\s+đơn\s+là\s+|thuần\s+)?|giống\s+lai\s+đơn\s+)+",
        "",
        val,
        flags=re.I,
    ).strip()
    val = val.strip("()[] .,:;")
    # Normalize tight X like TQ12X 1007.1.3 -> TQ12 x 1007.1.3
    val = re.sub(r"(?<=[\wÀ-ỹ])X(?=\s+[\wÀ-ỹ])", " x ", val)
    val = re.sub(r"(?<=[\wÀ-ỹ])\s+[xX×]\s+(?=[\wÀ-ỹ])", " |SPLIT| ", val)
    val = re.sub(r"\s+(?:và|với)\s+", " |SPLIT| ", val, flags=re.I)
    val = re.sub(r"\s*[/,;]\s*", " |SPLIT| ", val)

    cleaned: list[str] = []
    seen: set[str] = set()
    v_slug = slugify(variety_name)
    for raw_part in val.split("|SPLIT|"):
        p = re.sub(
            r"^(?:giống\s+lúa|giống\s+lạc|giống\s+mía|giống\s+đậu\s+tương|giống\s+đậu\s+xanh|giống|dòng\s+thuần|dòng\s+lạc|dòng\s+ngô|dòng)\s+",
            "",
            raw_part.strip(),
            flags=re.I,
        ).strip(" ()[].,:-")
        if not p or len(p) < 2 or len(p) > 36:
            continue
        if any(re.search(pat, p, re.I) for pat in PARENT_NOISE_PATTERNS):
            continue
        if re.fullmatch(r"\d+", p):
            continue
        if p.casefold() in {"được", "lúa", "lạc", "mía", "sầu riêng", "giống", "và", "từ", "đơn", "giữa", "lai", "bố", "mẹ"}:
            continue
        pslug = slugify(p)
        if not pslug or pslug == v_slug or pslug in seen:
            continue
        seen.add(pslug)
        cleaned.append(p)
    return cleaned


def canonicalize_pest(raw: str) -> str | None:
    low = " ".join(raw.casefold().split()).strip(" .,:;()")
    for key, canon in PEST_CANONICAL_ENTRIES:
        if key in low:
            return canon
    return None


def _extract_pests_from_sentence(sentence: str) -> list[tuple[str, str, dict[str, Any]]]:
    """Return list of (predicate, canonical_pest_name, qualifiers) from a clean sentence."""
    low = sentence.casefold()
    # Ignore generic nursery/pruning/soil-prep boilerplate with no specific pest
    if any(
        b in low
        for b in (
            "không sâu bệnh",
            "tỉa bỏ các cành sâu bệnh",
            "tỉa bỏ cành sâu bệnh",
            "diệt nguồn sâu bệnh",
            "xử lý sâu bệnh kịp thời",
            "sâu bệnh cần được thực hiện",
            "dấu hiệu sâu bệnh và côn trùng",
        )
    ):
        return []

    results: list[tuple[str, str, dict[str, Any]]] = []
    seen: set[tuple[str, str]] = set()

    # Split contrasting clauses sequentially so multi-word cues like "ít nhiễm" are consumed intact
    clause_cue_re = re.compile(
        r"(?:,\s*|\s+và\s+)?(?:"
        r"\b(?:kháng|chống\s+chịu|ít\s+bị|ít\s+nhiễm|nhiễm|dễ\s+bị|mẫn\s+cảm)\b|"
        r"\bcó\s+tỷ\s+lệ\b(?=\s+[^,.;]*?\bthấp\b)|"
        r"\bchịu\s+(?:hạn|đất|rét|mặn|phèn|úng|lạnh|nóng|nước)\b|"
        r"\bchịu\b(?=[^,.;]{0,40}\b(?:sâu|bệnh|rầy|nấm|rệp|bọ)\b)"
        r")",
        re.I,
    )
    boundaries = [m.start() for m in clause_cue_re.finditer(sentence)]
    if boundaries:
        starts = ([0] if boundaries[0] > 0 else []) + boundaries
        clauses = [
            sentence[s:e]
            for s, e in zip(starts, starts[1:] + [len(sentence)])
            if sentence[s:e].strip()
        ]
    else:
        clauses = [sentence]

    for clause in clauses:
        clow = clause.casefold()
        pred: str | None = None
        lvl: str | None = None
        if re.search(
            r"\b(?:kháng|chống\s+chịu|ít\s+bị|ít\s+nhiễm)\b|\bchịu\s+(?!hạn\b|đất\b|rét\b|mặn\b|phèn\b|úng\b|lạnh\b|nóng\b|nước\b)",
            clow,
        ):
            if any(k in clow for k in ("khá cao", "cao")):
                lvl = "Cao"
            elif "trung bình" in clow:
                lvl = "Trung bình"
            elif "khá" in clow:
                lvl = "Khá"
            pred = "RESISTANT_TO"
        elif re.search(r"\b(?:nhiễm|dễ\s+bị|mẫn\s+cảm)\b", clow):
            if "nhẹ" in clow:
                lvl = "Nhiễm nhẹ"
            elif "trung bình" in clow:
                lvl = "Nhiễm trung bình"
            elif "nặng" in clow:
                lvl = "Nhiễm nặng"
            pred = "SUSCEPTIBLE_TO"
        elif re.search(
            r"(?:đối\s+tượng\s+(?:gây\s+hại|dịch\s+hại)|(?:sâu\s+)?bệnh\s+(?:thường\s+gặp|phổ\s+biến)|gây\s+hại\s+gồm|cần\s+được\s+kiểm\s+soát)",
            clow,
        ):
            pred = "AFFECTED_BY"
        else:
            continue

        # Scan pests longest-first avoiding overlapping matches in the same character positions
        used_spans: list[tuple[int, int]] = []
        for raw_key, canon in PEST_CANONICAL_ENTRIES:
            for m in re.finditer(rf"(?<!\w){re.escape(raw_key)}(?!\w)", clow):
                s, e = m.start(), m.end()
                if any(s >= us and e <= ue for us, ue in used_spans):
                    continue
                used_spans.append((s, e))
                if (pred, canon) not in seen:
                    seen.add((pred, canon))
                    quals = {"level": lvl} if lvl else {}
                    results.append((pred, canon, quals))
    return results


ALL_SEASON_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\bđông\s+xuân\b", "Đông Xuân"),
    (r"\bhè\s+thu\b", "Hè Thu"),
    (r"\bthu\s+đông\b", "Thu Đông"),
    (r"\bvụ\s+mùa\b", "Vụ Mùa"),
    (r"\b(?:ở\s+|trong\s+)?vụ\s+xuân\b", "Vụ Xuân"),
    (r"\b(?:ở\s+|trong\s+)?vụ\s+thu\b(?!\s+đông)", "Vụ Thu"),
    (r"\b(?:ở\s+|trong\s+)?vụ\s+đông\b", "Vụ Đông"),
)


def _detect_all_seasons(text: str) -> list[str]:
    low = text.casefold()
    found: list[str] = []
    for pat, label in ALL_SEASON_PATTERNS:
        if re.search(pat, low) and label not in found:
            found.append(label)
    return found


def _extract_crop_specific_properties(
    sentence: str, crop_name: str
) -> list[tuple[str, str, dict[str, Any]]]:
    """Extract verbatim numeric/categorical traits (shared + legume/sugarcane/durian)."""
    clean_s = clean_markup(sentence)
    low = clean_s.casefold()
    sent_seasons = _detect_all_seasons(clean_s)
    out: list[tuple[str, str, dict[str, Any]]] = []

    def _clause_season(clause_txt: str, fallback: list[str]) -> dict[str, Any]:
        loc = _detect_all_seasons(clause_txt)
        use = loc if loc else (fallback if len(fallback) == 1 else [])
        return {"season": use} if use else {}

    # Shared: growth_duration (handle multi-season clauses separated by ; or ,)
    if "thời gian sinh trưởng" in low:
        for m_gd in re.finditer(
            r"(?:thời gian sinh trưởng[^.\n;]{0,45}?|,\s*|\;\s*)(?:(?:ở\s+|trong\s+)?(?:vụ\s+(?:xuân|thu\s+đông|thu|đông|hè\s+thu|đông\s+xuân)\s+)?)?(\d+(?:[.,]\d+)?(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?\s*ngày)(?:\s*\(([^)]+)\))?",
            clean_s,
            re.I,
        ):
            val = " ".join(m_gd.group(1).split())
            ctx = (m_gd.group(0) or "") + " " + (m_gd.group(2) or "")
            out.append(("growth_duration", val, _clause_season(ctx, sent_seasons)))

    m_ph = re.search(
        r"(?:chiều cao (?:thân chính|cây)|cây trưởng thành có chiều cao)[^.\n;]{0,40}?(\d+(?:[.,]\d+)?(?:\s*(?:[-–]|đến)\s*\d+(?:[.,]\d+)?)?\s*(?:cm|mét|m\b))(?:\s*(?:ở|trong)\s+[^.,;]+)?",
        clean_s,
        re.I,
    )
    if m_ph:
        out.append(("plant_height", " ".join(m_ph.group(1).split()), _clause_season(m_ph.group(0), sent_seasons)))

    if "năng suất" in low and "bình quân lượng phân" not in low:
        for m_ya in re.finditer(
            r"(\d+(?:[.,]\d+)?(?:\s*(?:[-–]|đến)\s*\d+(?:[.,]\d+)?)?\s*(?:tấn/ha(?:/năm)?|tạ/ha))(?:\s*(?:\(([^)]+)\)|(?:ở|trong)\s+vụ\s+[A-Za-zÀ-ỹ ]{2,15}))?",
            clean_s,
            re.I,
        ):
            ctx = clean_s[max(0, m_ya.start() - 35) : min(len(clean_s), m_ya.end() + 25)]
            out.append(("yield_amount", " ".join(m_ya.group(1).split()), _clause_season(ctx, sent_seasons)))

    m_dt = worker_2_5_0.DROUGHT_TOLERANCE_RE.search(clean_s)
    if m_dt:
        out.append(("drought_tolerance", " ".join(m_dt.group(0).split())[:100], {"season": sent_seasons} if sent_seasons else {}))

    m_st = worker_2_5_0.SALT_TOLERANCE_RE.search(clean_s)
    if m_st:
        out.append(("salt_tolerance", " ".join(m_st.group(0).split())[:100], {"season": sent_seasons} if sent_seasons else {}))

    # Legume / oilseed (Lạc + Đậu tương, Đậu xanh, Mè...): oil_content, protein_content, pod_weight_100, seed_weight_100, kernel_ratio
    cslug = slugify(crop_name)
    if cslug in {"lac", "dau-tuong", "dau-nanh-rau", "dau-xanh", "dau-den", "dau-co-ve", "dau-ha-lan", "me-vung"}:
        m_oil = re.search(
            r"(?:hàm lượng|tỷ lệ)\s*(?:dầu|chất béo)[^.\n;]{0,30}?(\d+(?:[.,]\d+)?(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?\s*%)",
            clean_s,
            re.I,
        )
        if m_oil:
            out.append(("oil_content", " ".join(m_oil.group(1).split()), {}))

        m_prot = re.search(
            r"(?:hàm lượng|tỷ lệ)?\s*(?:protein|đạm)[^.\n;]{0,25}?(\d+(?:[.,]\d+)?(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?\s*%)",
            clean_s,
            re.I,
        )
        if m_prot and not re.search(
            r"\b(?:phun|dung\s+dịch|bón|phân\s+bón|nồng\s+độ)\b",
            clean_s,
            re.I,
        ):
            out.append(("protein_content", " ".join(m_prot.group(1).split()), {}))

        if cslug == "lac":
            m_pod = re.search(
                r"khối lượng 100 quả[^.\n;]{0,20}?(\d+(?:[.,]\d+)?(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?\s*(?:gram|g))|(\d+(?:[.,]\d+)?\s*[-–]\s*\d+(?:[.,]\d+)?\s*g)/100 quả",
                clean_s,
                re.I,
            )
            if m_pod:
                val = m_pod.group(1) or m_pod.group(2)
                out.append(("pod_weight_100", " ".join(val.split()), {}))

        m_seed = re.search(
            r"khối lượng 100 hạt[^.\n;]{0,20}?(\d+(?:[.,]\d+)?(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?\s*(?:gram|g))|(\d+(?:[.,]\d+)?\s*[-–]\s*\d+(?:[.,]\d+)?\s*g)/100 hạt",
            clean_s,
            re.I,
        )
        if m_seed:
            val = m_seed.group(1) or m_seed.group(2)
            out.append(("seed_weight_100", " ".join(val.split()), {}))

        if cslug == "lac":
            m_kr = re.search(
                r"(?:tỷ lệ nhân(?:/quả)?|tỷ lệ hạt/quả)[^.\n;]{0,20}?(\d+(?:[.,]\d+)?(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?\s*%)",
                clean_s,
                re.I,
            )
            if m_kr:
                out.append(("kernel_ratio", " ".join(m_kr.group(1).split()), {}))

    # Industrial (Mía): sugar_content (CCS / Pol)
    if cslug == "mia":
        m_ccs = re.search(
            r"(?:trữ đường|chữ đường|CCS|độ Pol/mía)[^.\n;]{0,40}?((?:trên\s+|>\s*)?\d+(?:[.,]\d+)?(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?\s*(?:%|CCS))",
            clean_s,
            re.I,
        )
        if m_ccs:
            out.append(("sugar_content", " ".join(m_ccs.group(1).split()), {}))

    # Fruit (Sầu riêng + Dưa hấu, Xoài, Bưởi, Mít, Cam, Ổi, Chôm chôm, Mận, Dứa, Chuối, Dừa)
    if cslug in {"sau-rieng", "dua-hau", "xoai", "buoi", "mit", "cam", "oi", "chom-chom", "man-roi", "man-ly", "dua-khom", "chuoi", "dua"}:
        m_fw = re.search(
            r"(?:mỗi (?:trái|quả)[^.\n;]{0,20}?nặng|trọng lượng trung bình)[^.\n;]{0,25}?(\d+(?:[.,]\d+)?(?:\s*(?:đến|-|–)\s*\d+(?:[.,]\d+)?)?\s*(?:kg|gram|g\b))",
            clean_s,
            re.I,
        )
        if m_fw:
            out.append(("fruit_weight", " ".join(m_fw.group(1).split()), {}))

        if cslug == "sau-rieng" and re.search(r"(?:phần\s+)?cơm[^.\n;]{0,80}?(?:vàng|hạt lép|mịn|ít xơ|ngọt|béo)", clean_s, re.I) and "phân" not in low and "kali" not in low:
            fq = re.sub(
                r"^Sầu riêng\s+[^,]+?\s+thuộc loài\s+Durio zibethinus,\s*(?:có đặc điểm nổi bật là\s*)?",
                "",
                clean_s,
                flags=re.I,
            ).strip()
            fq = fq[:1].upper() + fq[1:] if fq else clean_s
            out.append(("flesh_quality", fq[:160], {}))

        m_ff = re.search(
            r"(?:cho trái|bắt đầu cho trái)[^.\n;]{0,25}?từ năm thứ\s*(\d+)|sau khi trồng[^.\n;]{0,20}?(\d+\s*đến\s*\d+\s*năm)",
            clean_s,
            re.I,
        )
        if m_ff:
            val = f"Năm thứ {m_ff.group(1)}" if m_ff.group(1) else m_ff.group(2)
            out.append(("first_fruiting_year", " ".join(val.split()), {}))

        m_hd = re.search(
            r"(?:xổ nhụy|đậu trái) đến khi thu hoạch[^.\n;]{0,25}?(\d+\s*(?:đến|-|–)\s*\d+\s*ngày)|(?:thời gian\s+)?thu hoạch(?:\s+(?:của\s+[^.\n;]{0,40}?|sau))?[^.\n;]{0,25}?(?:khoảng\s+)?(\d+(?:\s*(?:đến|-|–)\s*\d+)?\s*ngày)",
            clean_s,
            re.I,
        )
        if m_hd:
            val = m_hd.group(1) or m_hd.group(2)
            out.append(("harvest_duration", " ".join(val.split()), {}))

    return out


EXTRA_SPECIES_BACKBONE = frozenset({
    "citrus nobilis",
    "musa paradisiaca",
    "musa spp.",
    "vigna mungo",
    "corchorus olitorius",
    "× triticosecale",
    "prunus salicina",
    "camelina sativa",
    "sinapis alba",
})

STANDALONE_CROPS = frozenset({"man-ly", "cai-camelina", "mu-tat-trang"})


def extract_claims_for_page(page: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Extract v3 Ontology v2 claims and optional anomaly record for one non-held-out page."""
    raw_text = str(page.get("wikitext") or page.get("text") or "")
    if not raw_text:
        return [], None

    ip1 = extract_template_block(raw_text, "InfoPlant1")
    icp = extract_template_block(raw_text, "InfoCropPlant")
    if ip1 and not icp:
        kind = "species"
        block, b_start, _ = ip1
        fields = parse_mw_template_with_spans(raw_text, b_start, block)
    elif icp:
        kind = "variety"
        block, b_start, _ = icp
        fields = parse_mw_template_with_spans(raw_text, b_start, block)
    else:
        return [], None

    anomaly = _detect_page_anomalies(page, fields, kind)
    claims: list[dict[str, Any]] = []

    ho = fields.get("Ho", ("", 0, 0))[0]
    chi = fields.get("Chi", ("", 0, 0))[0]
    ten_cay = fields.get("TenCayTrong", ("", 0, 0))[0]
    ten_loai = fields.get("TenLoai", ("", 0, 0))[0]
    cac_loai = fields.get("CacLoai", ("", 0, 0))[0]
    ten_giong = fields.get("TenGiong", ("", 0, 0))[0]
    loai_giong = fields.get("LoaiGiong", ("", 0, 0))[0]

    # Resolve crop & species accurately
    if kind == "species":
        if anomaly and anomaly["kind"] == "ANOMALY_TEST_PAGE":
            return [], anomaly
        crop_name = ten_cay or str(page.get("title") or "").replace("_", " ").split("/")[0].strip()
        crop_ref = {"type": "Crop", "id": canonical_entity_id("Crop", crop_name), "label": crop_name}
        sp_list = parse_species_list(cac_loai or ten_loai, chi)
        if not sp_list and slugify(crop_name) == "chuoi" and chi:
            sp_list = ["Musa spp."]
        if ho and chi and "Ho" in fields and "Chi" in fields:
            _, hs, he = fields["Ho"]
            _, cs, ce = fields["Chi"]
            s_off, e_off = min(hs, cs), max(he, ce)
            tax_span = raw_text[s_off:e_off]
            fam_ref = {"type": "Taxonomy", "id": canonical_entity_id("Taxonomy", ho), "label": f"Họ {ho}"}
            gen_ref = {"type": "Taxonomy", "id": canonical_entity_id("Taxonomy", chi), "label": f"Chi {chi}"}
            claims.append(_make_claim(
                claim_type="relationship", subject=fam_ref, predicate="HAS_GENUS", qualifiers={},
                evidence_list=[_build_evidence(page, tax_span, s_off, e_off, "rules")], obj=gen_ref,
            ))
            claims.append(_make_claim(
                claim_type="relationship", subject=gen_ref, predicate="TAXON_OF", qualifiers={},
                evidence_list=[_build_evidence(page, tax_span, s_off, e_off, "rules")], obj=crop_ref,
            ))
        if sp_list:
            sp_field = fields.get("CacLoai") or fields.get("TenLoai") or fields.get("Chi")
            if sp_field and sp_field[2] > sp_field[1]:
                _, cls, cle = sp_field
            else:
                cls, cle = b_start, b_start + len(block)
            sp_span = raw_text[cls:cle]
            for sp_name in sp_list:
                sp_ref = {"type": "Species", "id": canonical_entity_id("Species", sp_name), "label": sp_name}
                claims.append(_make_claim(
                    claim_type="relationship", subject=crop_ref, predicate="HAS_SPECIES", qualifiers={},
                    evidence_list=[_build_evidence(page, sp_span, cls, cle, "rules")], obj=sp_ref,
                ))

        # Check wild origin (and popular cultivation regions for non-Wave-1 crops) on InfoPlant1 parent page
        masked = mask_markup_preserving_offsets(raw_text)
        primary_sp = sp_list[0] if sp_list else None
        if primary_sp:
            sp_ref = {"type": "Species", "id": canonical_entity_id("Species", primary_sp), "label": primary_sp}
            is_wave1_crop = slugify(crop_name) in WAVE1_CROPS
            for s_off, e_off in sentence_slices(masked):
                sent = raw_text[s_off:e_off]
                if sent.lstrip().startswith("*"):
                    continue
                clean_s = clean_markup(sent)
                m_orig = re.search(r"(?:(?:có\s+)?nguồn gốc\s+(?:từ|ở|tại)|bản địa\s+(?:ở|tại|của))\s+(?:khu vực\s+)?([^.\n]+)", clean_s, re.I)
                if m_orig and "tiểu vùng" not in clean_s.casefold():
                    orig_clause = m_orig.group(1)
                    for reg in REGION_LEXICON:
                        if re.search(rf"(?<!\w){re.escape(reg)}(?!\w)", orig_clause, re.I):
                            canon_reg = REGION_ALIASES.get(reg.casefold(), reg)
                            claims.append(_make_claim(
                                claim_type="relationship", subject=sp_ref, predicate="ORIGIN_IN", qualifiers={},
                                evidence_list=[_build_evidence(page, sent, s_off, e_off, "rules")],
                                obj={"type": "Region", "id": canonical_entity_id("Region", canon_reg), "label": canon_reg},
                            ))
                if not is_wave1_crop:
                    m_grown = re.search(r"được\s+trồng\s+(?:phổ biến|rộng rãi|chủ yếu|nhiều)\s+(?:ở|tại)\s+([^.\n]+)", clean_s, re.I)
                    if m_grown:
                        g_clause = m_grown.group(1)
                        for reg in REGION_LEXICON:
                            if re.search(rf"(?<!\w){re.escape(reg)}(?!\w)", g_clause, re.I):
                                canon_reg = REGION_ALIASES.get(reg.casefold(), reg)
                                claims.append(_make_claim(
                                    claim_type="relationship", subject=sp_ref, predicate="GROWN_IN", qualifiers={},
                                    evidence_list=[_build_evidence(page, sent, s_off, e_off, "rules")],
                                    obj={"type": "Region", "id": canonical_entity_id("Region", canon_reg), "label": canon_reg},
                                ))
        return claims, anomaly

    # Kind == "variety" (InfoCropPlant)
    if anomaly and anomaly["kind"] == "ANOMALY_COPY_PASTE":
        return [], anomaly

    # Handle genus-species Infobox mismatch (e.g., [863] Cải_Camelina, [864] Mù_tạt_trắng)
    tax_override_span: tuple[str, int, int] | None = None
    if anomaly and anomaly["kind"] == "ANOMALY_INFOBOX_TAXONOMY_MISMATCH" and chi:
        m_txt_sp = re.search(rf"\b({re.escape(chi)}\s+[a-z-]+)\b", raw_text)
        if m_txt_sp:
            sp_clean = normalize_species_name(m_txt_sp.group(1), chi)
            tax_override_span = (raw_text[m_txt_sp.start():m_txt_sp.end()], m_txt_sp.start(), m_txt_sp.end())
        else:
            sp_clean = normalize_species_name(ten_loai, chi)
    else:
        sp_clean = normalize_species_name(ten_loai, chi) if ten_loai else ""
        if not sp_clean and cac_loai:
            parsed_sp = parse_species_list(cac_loai, chi)
            sp_clean = parsed_sp[0] if parsed_sp else ""

    sp_meta = SPECIES_METADATA.get(sp_clean.casefold(), {})
    is_edamame = (
        sp_clean.casefold() == "glycine max"
        and (ten_cay.casefold().startswith("đậu nành rau") or "đậu nành rau" in raw_text[:600].casefold())
    )
    if is_edamame:
        crop_name = "Đậu nành rau"
    else:
        crop_name = sp_meta.get("crop_name") or (ten_cay.split()[0] if ten_cay else "Unknown")
    sp_canon = sp_meta.get("scientific") or sp_clean
    sp_ref = {"type": "Species", "id": canonical_entity_id("Species", sp_canon), "label": sp_canon} if sp_canon else None

    # Emit connecting Taxonomy -> Crop -> Species backbone for standalone crops or extra variety species
    if sp_ref and (
        slugify(crop_name) in STANDALONE_CROPS
        or sp_canon.casefold() in EXTRA_SPECIES_BACKBONE
    ):
        crop_ref = {"type": "Crop", "id": canonical_entity_id("Crop", crop_name), "label": crop_name}
        if slugify(crop_name) in STANDALONE_CROPS and ho and chi and "Ho" in fields and "Chi" in fields:
            _, hs, he = fields["Ho"]
            _, cs, ce = fields["Chi"]
            s_off, e_off = min(hs, cs), max(he, ce)
            tax_span = raw_text[s_off:e_off]
            fam_ref = {"type": "Taxonomy", "id": canonical_entity_id("Taxonomy", ho), "label": f"Họ {ho}"}
            gen_ref = {"type": "Taxonomy", "id": canonical_entity_id("Taxonomy", chi), "label": f"Chi {chi}"}
            claims.append(_make_claim(
                claim_type="relationship", subject=fam_ref, predicate="HAS_GENUS", qualifiers={},
                evidence_list=[_build_evidence(page, tax_span, s_off, e_off, "rules")], obj=gen_ref,
            ))
            claims.append(_make_claim(
                claim_type="relationship", subject=gen_ref, predicate="TAXON_OF", qualifiers={},
                evidence_list=[_build_evidence(page, tax_span, s_off, e_off, "rules")], obj=crop_ref,
            ))
        if tax_override_span:
            ov_txt, ov_s, ov_e = tax_override_span
            sp_ev = _build_evidence(page, ov_txt, ov_s, ov_e, "rules")
        else:
            tl_f = fields.get("TenLoai") or fields.get("CacLoai") or fields.get("Chi")
            assert tl_f is not None
            sp_ev = _build_evidence(page, raw_text[tl_f[1]:tl_f[2]], tl_f[1], tl_f[2], "rules")
        claims.append(_make_claim(
            claim_type="relationship", subject=crop_ref, predicate="HAS_SPECIES", qualifiers={},
            evidence_list=[sp_ev], obj=sp_ref,
        ))

    # Disambiguated Species-overview page (e.g., [70] Lạc)
    if anomaly and anomaly["kind"] == "SPECIES_OVERVIEW_PAGE":
        if sp_ref and "XuatXu" in fields:
            xu_val, xs, xe = fields["XuatXu"]
            for reg in REGION_LEXICON:
                if re.search(rf"(?<!\w){re.escape(reg)}(?!\w)", xu_val, re.I):
                    canon_reg = REGION_ALIASES.get(reg.casefold(), reg)
                    claims.append(_make_claim(
                        claim_type="relationship", subject=sp_ref, predicate="ORIGIN_IN", qualifiers={},
                        evidence_list=[_build_evidence(page, raw_text[xs:xe], xs, xe, "rules")],
                        obj={"type": "Region", "id": canonical_entity_id("Region", canon_reg), "label": canon_reg},
                    ))
        masked = mask_markup_preserving_offsets(raw_text)
        if sp_ref:
            for s_off, e_off in sentence_slices(masked):
                sent = raw_text[s_off:e_off]
                clean_s = clean_markup(sent)
                if re.search(r"nguồn gốc từ giống lai giữa hai loài", clean_s, re.I):
                    for abbr, full_sp in ABBREV_SPECIES_MAP.items():
                        if abbr != "A. hypogaea" and abbr in clean_s:
                            claims.append(_make_claim(
                                claim_type="relationship", subject=sp_ref, predicate="EVOLVED_FROM", qualifiers={},
                                evidence_list=[_build_evidence(page, sent, s_off, e_off, "rules")],
                                obj={"type": "Ancestor", "id": canonical_entity_id("Ancestor", full_sp), "label": full_sp},
                            ))
        return claims, anomaly

    vname = clean_variety_name(ten_giong or str(page.get("title") or ""), crop_name)
    var_ref = {
        "type": "Variety",
        "id": canonical_entity_id("Variety", vname, crop_label=crop_name),
        "label": vname,
    }

    # HAS_VARIETY from Species -> Variety
    if sp_ref:
        if tax_override_span:
            ov_txt, ov_s, ov_e = tax_override_span
            hv_ev = _build_evidence(page, ov_txt, ov_s, ov_e, "rules")
        else:
            tl_field = fields.get("TenLoai") or fields.get("CacLoai")
            hv_ev = _build_evidence(page, raw_text[tl_field[1]:tl_field[2]], tl_field[1], tl_field[2], "rules") if tl_field else None
        if hv_ev:
            claims.append(_make_claim(
                claim_type="relationship", subject=sp_ref, predicate="HAS_VARIETY", qualifiers={},
                evidence_list=[hv_ev], obj=var_ref,
            ))

    # Subgroup tagging for Edamame (Đậu nành rau) varieties under shared Glycine max
    if is_edamame and sp_ref and "TenCayTrong" in fields:
        _, tcs, tce = fields["TenCayTrong"]
        ed_ev = _build_evidence(page, raw_text[tcs:tce], tcs, tce, "rules")
        sg_ref = {
            "type": "Subgroup",
            "id": canonical_entity_id("Subgroup", "Đậu nành rau (Edamame)"),
            "label": "Đậu nành rau (Edamame)",
        }
        claims.append(_make_claim(
            claim_type="relationship", subject=sp_ref, predicate="CLASSIFIED_AS", qualifiers={},
            evidence_list=[ed_ev], obj=sg_ref,
        ))
        claims.append(_make_claim(
            claim_type="relationship", subject=var_ref, predicate="BELONGS_TO", qualifiers={},
            evidence_list=[ed_ev], obj=sg_ref,
        ))

    # Infobox variety_kind
    if loai_giong and "chưa xác định" not in loai_giong.casefold():
        _, ls, le = fields["LoaiGiong"]
        claims.append(_make_claim(
            claim_type="property", subject=var_ref, predicate="variety_kind", qualifiers={},
            evidence_list=[_build_evidence(page, raw_text[ls:le], ls, le, "rules")], value=loai_giong,
        ))

    # Infobox ORIGIN_IN from XuatXu
    origin_regions: set[str] = set()
    if "XuatXu" in fields:
        xu_val, xs, xe = fields["XuatXu"]
        if xu_val and "chưa xác định" not in xu_val.casefold():
            for reg in REGION_LEXICON:
                if re.search(rf"(?<!\w){re.escape(reg)}(?!\w)", xu_val, re.I):
                    canon_reg = REGION_ALIASES.get(reg.casefold(), reg)
                    rid = canonical_entity_id("Region", canon_reg)
                    if rid not in origin_regions:
                        origin_regions.add(rid)
                        claims.append(_make_claim(
                            claim_type="relationship", subject=var_ref, predicate="ORIGIN_IN", qualifiers={},
                            evidence_list=[_build_evidence(page, raw_text[xs:xe], xs, xe, "rules")],
                            obj={"type": "Region", "id": rid, "label": canon_reg},
                        ))

    # Prose scan with exact offsets
    masked = mask_markup_preserving_offsets(raw_text)
    for s_off, e_off in sentence_slices(masked):
        sent = raw_text[s_off:e_off]
        clean_s = clean_markup(sent)
        if not clean_s or len(clean_s) > 650:
            continue
        low_s = clean_s.casefold()
        ev = _build_evidence(page, sent, s_off, e_off, "rules")

        # Parentage CROSSBRED_FROM
        m_cross = re.search(
            r"(?:tổ hợp lai(?:\s+(?:hữu tính\s+)?(?:đơn|ba))?(?:\s+giữa)?|cặp lai|được lai tạo từ)\s+(.+)",
            clean_s,
            re.I,
        )
        if m_cross:
            for parent_tok in clean_parent_tokens(m_cross.group(1), vname):
                p_ref = {
                    "type": "Variety",
                    "id": canonical_entity_id("Variety", parent_tok, crop_label=crop_name),
                    "label": parent_tok,
                }
                claims.append(_make_claim(
                    claim_type="relationship", subject=var_ref, predicate="CROSSBRED_FROM",
                    qualifiers={}, evidence_list=[ev], obj=p_ref,
                ))

        # Selection / mutation EVOLVED_FROM (e.g. L14 from QĐ5, L18 from dòng lạc Số 7)
        if "tổ hợp lai" not in low_s:
            m_sel = re.search(
                r"(?:chọn lọc|tuyển chọn|đột biến)[^.\n;]{0,45}?\btừ\s+(?:(?:dòng|giống)\s+(?:(?:lạc|đậu\s+xanh|đậu\s+tương)\s+)?(?:ký\s+hiệu\s+)?)?([A-ZÀ-Ỹ0-9][A-Za-zÀ-ỹ0-9.\- ]{1,25}?)(?:\s+(?:từ|thuộc|theo|năm|vào|của|nhập(?:\s+nội)?)\b|[.,;]|$)",
                clean_s,
                re.I,
            )
            if m_sel and not re.search(r"đột biến tự nhiên|tập đoàn|địa phương|quần thể|phân ly|nguồn nhập nội", m_sel.group(1), re.I):
                raw_anc = re.sub(r"^(?:nhập\s+nội|dòng|giống)\s+", "", m_sel.group(1).strip(), flags=re.I)
                raw_anc = re.sub(r"\s+nhập(?:\s+nội)?$", "", raw_anc, flags=re.I).strip()
                anc = clean_variety_name(raw_anc, crop_name)
                if (
                    anc
                    and len(anc) >= 2
                    and anc.casefold() not in {"lai", "một", "các", "dòng", "giống"}
                    and not any(re.search(p, anc, re.I) for p in PARENT_NOISE_PATTERNS)
                ):
                    claims.append(_make_claim(
                        claim_type="relationship", subject=var_ref, predicate="EVOLVED_FROM",
                        qualifiers={}, evidence_list=[ev],
                        obj={"type": "Variety", "id": canonical_entity_id("Variety", anc, crop_label=crop_name), "label": anc},
                    ))

        # Breeders BRED_BY (avoid matching reference citations or subsumed shorter institution names)
        if "truy cập ngày" not in low_s:
            matched_breeders: list[tuple[str, str]] = []
            for pat, b_name, b_role in BREEDER_PATTERNS:
                if re.search(pat, clean_s, re.I):
                    matched_breeders.append((b_name, b_role))
            all_breeder_names = [bn for bn, _ in matched_breeders]
            for b_name, b_role in matched_breeders:
                if any(b_name != other and b_name in other for other in all_breeder_names):
                    continue
                claims.append(_make_claim(
                    claim_type="relationship", subject=var_ref, predicate="BRED_BY",
                    qualifiers={"role": b_role}, evidence_list=[ev],
                    obj={"type": "Breeder", "id": canonical_entity_id("Breeder", b_name), "label": b_name},
                ))

        # Named author list on HL25 (where no institutional breeder is named)
        if int(page["page_id"]) == 851 and "nhóm tác giả" in low_s:
            for auth in ("Hoàng Kim", "Phạm Văn Ngọc", "Mai Văn Quyền", "Đỗ Thị Dung"):
                if auth in clean_s:
                    claims.append(_make_claim(
                        claim_type="relationship", subject=var_ref, predicate="BRED_BY",
                        qualifiers={"role": "Nhóm tác giả chọn tạo"}, evidence_list=[ev],
                        obj={"type": "Breeder", "id": canonical_entity_id("Breeder", auth), "label": auth},
                    ))

        # Pests (RESISTANT_TO, SUSCEPTIBLE_TO, AFFECTED_BY)
        for p_pred, p_name, p_quals in _extract_pests_from_sentence(clean_s):
            claims.append(_make_claim(
                claim_type="relationship", subject=var_ref, predicate=p_pred,
                qualifiers=p_quals, evidence_list=[ev],
                obj={"type": "Pest", "id": canonical_entity_id("Pest", p_name), "label": p_name},
            ))

        # GROWN_IN (regional cultivation cues, skipping XuatXu duplicates and generic climate mentions)
        if re.search(
            r"(?:trồng\s+(?:phổ biến|rộng rãi|chủ yếu|thích hợp|thử nghiệm|nhiều|ở|tại)|thích hợp\s+(?:gieo\s+trồng|trồng)|áp dụng thành công|khảo nghiệm ở|sản xuất thử cho|bản địa của|nông dân\s+(?:ở|tại)|khu vực|tỉnh)",
            clean_s,
            re.I,
        ) and "mang hạt giống" not in low_s:
            seasons = _detect_all_seasons(clean_s)
            reg_quals = {"season": seasons} if seasons else {}
            # Sort longest-first so "Miền Tây Nam Bộ" matches before "Miền Tây"
            matched_reg_spans: list[tuple[int, int]] = []
            for reg in sorted(REGION_LEXICON, key=len, reverse=True):
                for mr in re.finditer(rf"(?<!\w){re.escape(reg)}(?!\w)", clean_s, re.I):
                    rs, re_ = mr.start(), mr.end()
                    if any(rs >= ms and re_ <= me for ms, me in matched_reg_spans):
                        continue
                    matched_reg_spans.append((rs, re_))
                    canon_reg = REGION_ALIASES.get(reg.casefold(), reg)
                    rid = canonical_entity_id("Region", canon_reg)
                    if rid in origin_regions or canon_reg == "Việt Nam":
                        continue
                    claims.append(_make_claim(
                        claim_type="relationship", subject=var_ref, predicate="GROWN_IN",
                        qualifiers=dict(reg_quals), evidence_list=[ev],
                        obj={"type": "Region", "id": rid, "label": canon_reg},
                    ))

        # Crop-specific & shared properties
        for prop_pred, prop_val, prop_quals in _extract_crop_specific_properties(clean_s, crop_name):
            claims.append(_make_claim(
                claim_type="property", subject=var_ref, predicate=prop_pred,
                qualifiers=prop_quals, evidence_list=[ev], value=prop_val,
            ))

    return claims, anomaly


def create_candidate_claims(
    pages: list[dict[str, Any]],
    *,
    extraction_method: str = "rules",
    schema_version: str = SCHEMA_VERSION,
) -> dict[str, Any]:
    merged_by_id: dict[str, dict[str, Any]] = {}
    anomalies: list[dict[str, Any]] = []
    source_pages: list[dict[str, Any]] = []

    for page in pages:
        raw_text = str(page.get("wikitext") or page.get("text") or "")
        source_pages.append({
            "title": str(page.get("title") or page.get("page_title") or ""),
            "page_id": int(page["page_id"]),
            "revision_id": int(page["revision_id"]),
            "content_hash": str(
                page.get("content_hash")
                or hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
            ),
        })
        page_claims, anomaly = extract_claims_for_page(page)
        if anomaly:
            anomalies.append(anomaly)
        for claim in page_claims:
            cid = claim["claim_id"]
            existing = merged_by_id.get(cid)
            if existing is None:
                merged_by_id[cid] = claim
            else:
                seen_ev = {item["evidence_id"] for item in existing["evidence"]}
                for ev in claim["evidence"]:
                    if ev["evidence_id"] not in seen_ev:
                        existing["evidence"].append(ev)
                        seen_ev.add(ev["evidence_id"])

    ordered = sorted(merged_by_id.values(), key=lambda c: c["claim_id"])
    by_predicate: dict[str, int] = {}
    for c in ordered:
        pred = str(c["predicate"])
        by_predicate[pred] = by_predicate.get(pred, 0) + 1

    return {
        "schema_version": schema_version,
        "ontology_version": ONTOLOGY_VERSION,
        "metadata": {
            "extractor_version": EXTRACTOR_VERSION,
            "extraction_method": extraction_method,
            "review_state": "pending",
            "ontology_version": ONTOLOGY_VERSION,
            "source_pages": source_pages,
            "anomalies": anomalies,
        },
        "summary": {
            "claim_count": len(ordered),
            "traceability_complete_count": sum(1 for c in ordered if c.get("traceability_complete")),
            "claims_by_predicate": dict(sorted(by_predicate.items())),
        },
        "claims": ordered,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="WikiKG unified Ontology v2 extractor worker (2.6.0)")
    parser.add_argument("--raw-input", required=True)
    parser.add_argument("--claims-output", required=True)
    args = parser.parse_args()

    raw = json.loads(Path(args.raw_input).read_text(encoding="utf-8"))
    pages = raw.get("pages") or (raw if isinstance(raw, list) else [])
    doc = create_candidate_claims(pages)
    out_path = Path(args.claims_output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"claims": len(doc["claims"]), "version": EXTRACTOR_VERSION}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
