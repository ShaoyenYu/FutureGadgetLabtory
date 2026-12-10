-- 基金披露持仓相关表结构（asset_info / fund_holding_report / fund_holding_detail）
-- 所有变长字符串统一使用 TEXT（避免 VARCHAR 截断），货币代码使用 ISO 4217 CHAR(3)

CREATE OR REPLACE FUNCTION public.set_updated_timestamp()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
  NEW._update_timestamp := NOW();
  RETURN NEW;
END;
$$;

-- 1. 标的静态元数据维表
CREATE TABLE IF NOT EXISTS public.asset_info (
  asset_id           TEXT PRIMARY KEY,
  asset_type         TEXT NOT NULL,
  asset_code         TEXT,
  asset_name         TEXT NOT NULL,
  market             TEXT,
  currency           CHAR(3) NOT NULL DEFAULT 'CNY',
  industry           TEXT,
  issuer             TEXT,
  canonical_asset_id TEXT,
  external_ids       JSONB NOT NULL DEFAULT '{}'::jsonb,
  extra              JSONB NOT NULL DEFAULT '{}'::jsonb,
  _create_timestamp  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  _update_timestamp  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT asset_info_id_fmt_chk CHECK (asset_id ~ '^[A-Z]+:[A-Z0-9._-]+(:[A-Za-z0-9._/-]+)?$'),
  CONSTRAINT asset_info_type_chk CHECK (
    asset_type IN ('STOCK', 'BOND', 'FUND', 'CASH', 'COMMODITY', 'REPO', 'DERIVATIVE', 'OTHER')
  ),
  CONSTRAINT asset_info_currency_chk CHECK (currency ~ '^[A-Z]{3}$')
);

DROP TRIGGER IF EXISTS asset_info_set_updated ON public.asset_info;
CREATE TRIGGER asset_info_set_updated
BEFORE UPDATE ON public.asset_info
FOR EACH ROW
EXECUTE FUNCTION public.set_updated_timestamp();

-- 2. 基金持仓披露报告 & 大类资产配置表
CREATE TABLE IF NOT EXISTS public.fund_holding_report (
  fund_id               TEXT NOT NULL,
  report_date           DATE NOT NULL,
  report_type           TEXT NOT NULL DEFAULT 'OTHER',
  publish_date          DATE,
  disclosure_scope      TEXT NOT NULL DEFAULT 'TOP_ONLY',
  net_asset_value_total NUMERIC(20, 2),
  stock_ratio           NUMERIC(10, 4),
  bond_ratio            NUMERIC(10, 4),
  cash_ratio            NUMERIC(10, 4),
  fund_ratio            NUMERIC(10, 4),
  other_ratio           NUMERIC(10, 4),
  source                TEXT NOT NULL DEFAULT 'eastmoney',
  extra                 JSONB NOT NULL DEFAULT '{}'::jsonb,
  _create_timestamp     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  _update_timestamp     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT fund_holding_report_pkey PRIMARY KEY (fund_id, report_date),
  CONSTRAINT fund_holding_report_fund_fk FOREIGN KEY (fund_id) REFERENCES public.fund_info (fund_id),
  CONSTRAINT fund_holding_report_type_chk CHECK (report_type IN ('Q1', 'H1', 'Q3', 'FY', 'OTHER')),
  CONSTRAINT fund_holding_report_scope_chk CHECK (disclosure_scope IN ('TOP_ONLY', 'FULL'))
);

CREATE INDEX IF NOT EXISTS idx_fund_holding_report_date
  ON public.fund_holding_report (report_date DESC);

DROP TRIGGER IF EXISTS fund_holding_report_set_updated ON public.fund_holding_report;
CREATE TRIGGER fund_holding_report_set_updated
BEFORE UPDATE ON public.fund_holding_report
FOR EACH ROW
EXECUTE FUNCTION public.set_updated_timestamp();

-- 3. 基金持仓标的明细表
CREATE TABLE IF NOT EXISTS public.fund_holding_detail (
  fund_id           TEXT NOT NULL,
  report_date       DATE NOT NULL,
  asset_id          TEXT NOT NULL,
  asset_type        TEXT NOT NULL,
  asset_code        TEXT,
  asset_name        TEXT NOT NULL,
  market            TEXT,
  holding_ratio     NUMERIC(10, 4),
  holding_quantity  NUMERIC(20, 4),
  quantity_unit     TEXT,
  market_value      NUMERIC(20, 2),
  currency          CHAR(3) NOT NULL DEFAULT 'CNY',
  holding_rank      SMALLINT,
  is_top_holding    BOOLEAN NOT NULL DEFAULT TRUE,
  extra             JSONB NOT NULL DEFAULT '{}'::jsonb,
  _create_timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  _update_timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT fund_holding_detail_pkey PRIMARY KEY (fund_id, report_date, asset_id),
  CONSTRAINT fund_holding_detail_report_fk FOREIGN KEY (fund_id, report_date)
    REFERENCES public.fund_holding_report (fund_id, report_date) ON DELETE CASCADE,
  CONSTRAINT fund_holding_detail_asset_fk FOREIGN KEY (asset_id)
    REFERENCES public.asset_info (asset_id),
  CONSTRAINT fund_holding_detail_id_fmt_chk CHECK (asset_id ~ '^[A-Z]+:[A-Z0-9._-]+(:[A-Za-z0-9._/-]+)?$'),
  CONSTRAINT fund_holding_detail_type_chk CHECK (
    asset_type IN ('STOCK', 'BOND', 'FUND', 'CASH', 'COMMODITY', 'REPO', 'DERIVATIVE', 'OTHER')
  ),
  CONSTRAINT fund_holding_detail_currency_chk CHECK (currency ~ '^[A-Z]{3}$')
);

CREATE INDEX IF NOT EXISTS idx_fund_holding_detail_asset_date
  ON public.fund_holding_detail (asset_id, report_date DESC);

CREATE INDEX IF NOT EXISTS idx_fund_holding_detail_report_date
  ON public.fund_holding_detail (report_date DESC, asset_type);

DROP TRIGGER IF EXISTS fund_holding_detail_set_updated ON public.fund_holding_detail;
CREATE TRIGGER fund_holding_detail_set_updated
BEFORE UPDATE ON public.fund_holding_detail
FOR EACH ROW
EXECUTE FUNCTION public.set_updated_timestamp();
