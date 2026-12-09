PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_info (key TEXT PRIMARY KEY, value TEXT);

-- Nguồn: mỗi dòng dữ liệu phải trỏ về một nguồn (nguyên tắc 1)
CREATE TABLE IF NOT EXISTS sources (
  id            INTEGER PRIMARY KEY,
  url           TEXT,
  file_path     TEXT,                 -- file người dùng nạp (input/manual) hoặc tên file gốc
  raw_path      TEXT,                 -- bản gốc đã lưu trong data/raw/
  sha256        TEXT,
  kind          TEXT NOT NULL DEFAULT 'web',   -- web | manual | project | legal
  accessed_at   TEXT NOT NULL,
  CHECK (url IS NOT NULL OR file_path IS NOT NULL)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_sources_sha ON sources(sha256) WHERE sha256 IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_sources_url ON sources(url) WHERE url IS NOT NULL AND sha256 IS NULL;

-- Nguồn không truy cập được (captcha, đăng nhập, lỗi, scan không đọc được)
CREATE TABLE IF NOT EXISTS inaccessible_sources (
  id          INTEGER PRIMARY KEY,
  project     TEXT,
  session_id  INTEGER REFERENCES sessions(id),
  url         TEXT NOT NULL,
  reason      TEXT NOT NULL,
  logged_at   TEXT NOT NULL
);

-- Bảng A: kết quả LCNT
CREATE TABLE IF NOT EXISTS tenders (
  id                 INTEGER PRIMARY KEY,
  project            TEXT NOT NULL,           -- dự án đang nghiên cứu (VD AWOS-04): để không trộn dữ liệu
  package_name       TEXT NOT NULL,           -- tên gói thầu
  tender_project     TEXT,                    -- dự án của gói thầu tham chiếu
  owner              TEXT,                    -- chủ đầu tư / bên mời thầu
  airport            TEXT,
  notice_no          TEXT,                    -- số TBMT / KHLCNT
  procurement_form   TEXT,
  method             TEXT,
  package_price      REAL,                    -- VNĐ
  award_price        REAL,                    -- VNĐ
  vat_included       INTEGER,                 -- 1 có, 0 chưa, NULL chưa rõ
  currency           TEXT NOT NULL DEFAULT 'VND',
  fx_rate            REAL,
  fx_source          TEXT,
  winner             TEXT,
  joint_venture      TEXT,
  equipment_brand    TEXT,
  scope              TEXT,                    -- số trạm / phạm vi
  scope_stations     INTEGER,                 -- số trạm nếu xác định được
  comparable         INTEGER NOT NULL DEFAULT 1,   -- 0 = không so sánh trực tiếp
  approval_date      TEXT,                    -- ISO yyyy-mm-dd
  source_id          INTEGER NOT NULL REFERENCES sources(id),
  evidence           TEXT NOT NULL,           -- trích dẫn bằng chứng
  confidence         TEXT NOT NULL CHECK (confidence IN ('Cao','Trung bình','Thấp')),
  confidence_reason  TEXT,
  conflict           INTEGER NOT NULL DEFAULT 0,    -- 1 = lệch số liệu giữa các nguồn
  notes              TEXT,
  created_at         TEXT NOT NULL,
  UNIQUE (notice_no, source_id)
);
CREATE INDEX IF NOT EXISTS ix_tenders_notice ON tenders(notice_no);
CREATE INDEX IF NOT EXISTS ix_tenders_date ON tenders(approval_date);

-- Bảng B: đơn giá hạng mục
CREATE TABLE IF NOT EXISTS unit_prices (
  id                 INTEGER PRIMARY KEY,
  project            TEXT NOT NULL,
  category           TEXT NOT NULL,           -- cảm biến gió, ceilometer, UPS, lắp đặt...
  item_name          TEXT NOT NULL,
  unit               TEXT NOT NULL,
  price_vnd          REAL NOT NULL,
  vat_included       INTEGER,
  year               INTEGER,
  tender_id          INTEGER REFERENCES tenders(id),
  source_id          INTEGER NOT NULL REFERENCES sources(id),
  evidence           TEXT NOT NULL,
  confidence         TEXT NOT NULL CHECK (confidence IN ('Cao','Trung bình','Thấp')),
  notes              TEXT,
  created_at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_up_cat ON unit_prices(category);

CREATE TABLE IF NOT EXISTS sessions (
  id              INTEGER PRIMARY KEY,
  project         TEXT NOT NULL,
  agent           TEXT NOT NULL,
  prompt_version  TEXT,
  started_at      TEXT NOT NULL,
  ended_at        TEXT,
  done            TEXT,        -- đã làm gì
  sources_used    TEXT,
  errors          TEXT,
  open_items      TEXT
);

-- Phản hồi rà soát cuối ngày
CREATE TABLE IF NOT EXISTS feedback (
  id                INTEGER PRIMARY KEY,
  session_id        INTEGER REFERENCES sessions(id),
  review_date       TEXT NOT NULL,
  output_ref        TEXT NOT NULL,     -- file / sheet / dòng được rà soát
  verdict           TEXT NOT NULL CHECK (verdict IN ('đúng','sai','thiếu')),
  comment           TEXT,
  prompt_suggestion TEXT,
  applied           INTEGER NOT NULL DEFAULT 0,
  created_at        TEXT NOT NULL
);
