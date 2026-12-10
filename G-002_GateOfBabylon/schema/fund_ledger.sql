-- T-002 / G-001 基金交易账本表结构（独立 schema: ledger）
-- 从 G-001 SQLite (fund_ledger.db) 平移，与 public schema 全市场行情表隔离

CREATE SCHEMA IF NOT EXISTS ledger;

CREATE OR REPLACE FUNCTION ledger.set_updated_timestamp()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
  NEW._update_timestamp := NOW();
  RETURN NEW;
END;
$$;

-- 1. 账本基金维度表
CREATE TABLE IF NOT EXISTS ledger.funds (
  fund_id           TEXT PRIMARY KEY,
  fund_name         TEXT NOT NULL,
  latest_nav        DOUBLE PRECISION,
  latest_acc_nav    DOUBLE PRECISION,
  latest_nav_date   TEXT,
  updated_at        TEXT NOT NULL,
  _create_timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  _update_timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DROP TRIGGER IF EXISTS ledger_funds_set_updated ON ledger.funds;
CREATE TRIGGER ledger_funds_set_updated
BEFORE UPDATE ON ledger.funds
FOR EACH ROW
EXECUTE FUNCTION ledger.set_updated_timestamp();

-- 2. 基金原始名称别名映射表
CREATE TABLE IF NOT EXISTS ledger.fund_name_aliases (
  raw_name          TEXT PRIMARY KEY,
  fund_id           TEXT NOT NULL REFERENCES ledger.funds (fund_id),
  match_method      TEXT NOT NULL,
  match_confidence  DOUBLE PRECISION NOT NULL,
  updated_at        TEXT NOT NULL,
  _create_timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  _update_timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DROP TRIGGER IF EXISTS ledger_fund_name_aliases_set_updated ON ledger.fund_name_aliases;
CREATE TRIGGER ledger_fund_name_aliases_set_updated
BEFORE UPDATE ON ledger.fund_name_aliases
FOR EACH ROW
EXECUTE FUNCTION ledger.set_updated_timestamp();

-- 3. 账本基金净值缓存表（含东方财富兜底抓取的净值）
CREATE TABLE IF NOT EXISTS ledger.fund_nav_cache (
  fund_id  TEXT NOT NULL REFERENCES ledger.funds (fund_id),
  nav_date TEXT NOT NULL,
  unit_nav DOUBLE PRECISION NOT NULL,
  acc_nav  DOUBLE PRECISION,
  PRIMARY KEY (fund_id, nav_date)
);

-- 4. 基金历史交易明细表
CREATE TABLE IF NOT EXISTS ledger.fund_transactions (
  record_uid        TEXT PRIMARY KEY,
  contract_no       TEXT NOT NULL DEFAULT '',
  fund_id           TEXT REFERENCES ledger.funds (fund_id),
  raw_fund_name     TEXT NOT NULL,
  trade_date        TEXT,
  confirm_date      TEXT NOT NULL,
  effective_date    TEXT NOT NULL,
  raw_trade_type    TEXT NOT NULL,
  trade_category    TEXT NOT NULL,
  status            TEXT NOT NULL,
  currency          TEXT NOT NULL DEFAULT '人民币',
  nav               DOUBLE PRECISION,
  shares            DOUBLE PRECISION NOT NULL DEFAULT 0,
  shares_delta      DOUBLE PRECISION NOT NULL DEFAULT 0,
  fee               DOUBLE PRECISION NOT NULL DEFAULT 0,
  amount            DOUBLE PRECISION NOT NULL DEFAULT 0,
  cash_flow         DOUBLE PRECISION NOT NULL DEFAULT 0,
  list_amount_raw   TEXT NOT NULL DEFAULT '',
  source_file       TEXT NOT NULL DEFAULT '',
  imported_at       TEXT NOT NULL,
  _create_timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  _update_timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_ledger_tx_fund_date
  ON ledger.fund_transactions (fund_id, effective_date);
CREATE INDEX IF NOT EXISTS idx_ledger_tx_confirm_date
  ON ledger.fund_transactions (confirm_date);
CREATE INDEX IF NOT EXISTS idx_ledger_tx_category
  ON ledger.fund_transactions (trade_category);
CREATE INDEX IF NOT EXISTS idx_ledger_tx_status
  ON ledger.fund_transactions (status);

DROP TRIGGER IF EXISTS ledger_fund_transactions_set_updated ON ledger.fund_transactions;
CREATE TRIGGER ledger_fund_transactions_set_updated
BEFORE UPDATE ON ledger.fund_transactions
FOR EACH ROW
EXECUTE FUNCTION ledger.set_updated_timestamp();

-- 5. 同步元数据表
CREATE TABLE IF NOT EXISTS ledger.sync_metadata (
  key               TEXT PRIMARY KEY,
  value             TEXT NOT NULL,
  updated_at        TEXT NOT NULL,
  _create_timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  _update_timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DROP TRIGGER IF EXISTS ledger_sync_metadata_set_updated ON ledger.sync_metadata;
CREATE TRIGGER ledger_sync_metadata_set_updated
BEFORE UPDATE ON ledger.sync_metadata
FOR EACH ROW
EXECUTE FUNCTION ledger.set_updated_timestamp();
