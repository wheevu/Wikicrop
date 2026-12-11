# WIKICROP - Đồ thị tri thức nông nghiệp & Hỏi đáp GraphRAG trên MediaWiki

Kho mã nguồn luận văn tốt nghiệp đại học (Ngành Khoa học Máy tính, Trường CNTT&TT – Đại học Cần Thơ): **Xây dựng Đồ thị tri thức nông nghiệp trên nền tảng Bách khoa tri thức mở WikiCrop** (nhánh `feat/wikicrop-kg-full-corpus`).

## Kiến trúc & các thành phần chính (Bản toàn kho 52 cây trồng)

- `extensions/WikiKGExtractor/`: Tiện ích mở rộng MediaWiki tích hợp khung đồ thị trên bài viết (`ArticleGraphPanel`), trang tra cứu tổng quan (`Special:WikiKGGraph`), hàng đợi kiểm duyệt HITL (`Special:WikiKGReview`), cổng chứng cứ theo phiên bản bài viết (`CurrentEvidenceGate`) và điểm cuối REST `POST /w/rest.php/wikikg/v1/ask`.
- `extensions/WikiKGExtractor/bin/kg_worker_2_6_0.py` & `tools/full_corpus_pipeline_v3.py`: Bộ trích xuất tất định theo Infobox (`InfoPlant1`, `InfoCropPlant`) và luật tiếng Việt, kèm quy trình kiểm duyệt lô và nạp đồ thị toàn kho Neo4j (806 nút miền, 2.074 quan hệ, 52 cây trồng, 22 họ, 69 loài, 326 giống có trang riêng, 0 nút cô lập).
- `extensions/WikiChatbot/`: Giao diện trợ lý hỏi đáp tiếng Việt nhúng trực tiếp trong MediaWiki.
- `deploy/assistant/`: Dịch vụ FastAPI truy vấn Cypher trực tiếp 9 lớp thực thể trên Neo4j, xếp hạng mã chứng cứ JSON bằng Google Gemini API (`gemini-3.5-flash-lite`) có kiểm tra song ánh (`validate_llm_order`) và kết xuất mẫu tất định kèm trích dẫn `?oldid=`.
- `deploy/compose.yml` & `deploy/compose.full.yml`: Cấu hình Docker Compose triển khai 4 dịch vụ (`wiki` trên cổng `127.0.0.1:8092`, `db` MariaDB 10.11, `graph` Neo4j, `assistant` FastAPI).

Xem hướng dẫn dựng môi trường Docker chi tiết tại [`deploy/README.md`](deploy/README.md) và [`deploy/INSTALL.md`](deploy/INSTALL.md). Bản sao dữ liệu gốc WikiCrop (`mediawiki_20261027.sql`) và tệp Cypher đã kiểm duyệt không đưa công khai lên GitHub mà đi kèm hồ sơ bàn giao luận văn.

## Kiểm thử nhanh (từ thư mục gốc kho mã nguồn)

```bash
pip install -r deploy/assistant/requirements.txt pytest jsonschema
pytest extensions/WikiKGExtractor/tests/python/test_kg_worker_2_6_0.py deploy/assistant/tests/test_assistant.py
```

---

## Tài liệu hướng dẫn gốc (MediaWiki / XAMPP kế thừa từ WikiCrop)
Do cấu hình bảo mật, file cấu hình gốc không được đưa lên GitHub. Vui lòng làm theo các bước sau để chạy dự án trên máy của bạn (Môi trường khuyến nghị: **XAMPP** trên Windows).

### Bước 1: Tải mã nguồn (Clone Source)
Mở **Terminal** (hoặc PowerShell) tại thư mục `C:\xampp\htdocs\` và chạy lệnh:

```bash
# 1. Clone dự án về máy
git clone https://github.com/nphphat/Wikicrop.git

# 2. Truy cập vào thư mục dự án
cd wikicrop 
```

### Bước 2: Cài đặt thư viện (QUAN TRỌNG)
> Dự án không lưu thư mục vendor trên Git để giảm dung lượng. Bạn bắt buộc phải chạy lệnh sau để tải các thư viện cần thiết:
```bash
composer install --no-dev
```

### Bước 3: Thiết lập Cấu hình (Configuration)
> Hệ thống sử dụng file mẫu để bảo mật mật khẩu. Bạn cần tạo file cấu hình chính thức từ file mẫu này.
```bash
copy LocalSettings.sample.php LocalSettings.php
```

Sau đó, mở file LocalSettings.php bằng VS Code hoặc Notepad và sửa các dòng sau:
- `YOUR_CLARITY_ID` nếu dùng Clarity
- `YOUR_CLARITY_SECRET` nếu dùng Clarity
- `YOUR_CLIENT_ID` nếu dùng Keycloak, tạo client mới trong keycloak sẽ có client id
- `YOUR_KEYCLOAK_CLIENT_SECRET` Xem chi tiết trong file: Cai dat MediaWiki va tich hop Keycloak (1).pdf, client mới sẽ có client secret
- `YOUR_GOOGLE_APP_PASSWORD` Xem chi tiết trong file: Cai dat MediaWiki va tich hop Keycloak (1).pdf.

### Bước 4: Khởi tạo Cơ sở dữ liệu (Database)
> Xem chi tiết trong file: Cai dat MediaWiki va tich hop Keycloak (1).pdf
Lưu ý: Tạo db là mediawiki_new1, user là root, password là rỗng (Không có password) để khớp với LocalSettings.php
### Bước 5: Kiểm tra
> Mở trình duyệt và truy cập: http://localhost/wikicrop/index.php/Main_Page

-------------------------------------------------------------------------------
# MediaWiki

MediaWiki is a free and open-source wiki software package written in PHP. It
serves as the platform for Wikipedia and the other Wikimedia projects, used
by hundreds of millions of people each month. MediaWiki is localised in over
350 languages and its reliability and robust feature set have earned it a large
and vibrant community of third-party users and developers.

MediaWiki is:

* feature-rich and extensible, both on-wiki and with hundreds of extensions;
* scalable and suitable for both small and large sites;
* simple to install, working on most hardware/software combinations; and
* available in your language.

For system requirements, installation, and upgrade details, see the files
RELEASE-NOTES, INSTALL, and UPGRADE.

* Ready to get started?
  * https://www.mediawiki.org/wiki/Special:MyLanguage/Download
* Setting up your local development environment?
  * https://www.mediawiki.org/wiki/Local_development_quickstart
* Looking for the technical manual?
  * https://www.mediawiki.org/wiki/Special:MyLanguage/Manual:Contents
* Seeking help from a person?
  * https://www.mediawiki.org/wiki/Special:MyLanguage/Communication
* Looking to file a bug report or a feature request?
  * https://bugs.mediawiki.org/
* Interested in helping out?
  * https://www.mediawiki.org/wiki/Special:MyLanguage/How_to_contribute

MediaWiki is the result of global collaboration and cooperation. The CREDITS
file lists technical contributors to the project. The COPYING file explains
MediaWiki's copyright and license (GNU General Public License, version 2 or
later). Many thanks to the Wikimedia community for testing and suggestions.

