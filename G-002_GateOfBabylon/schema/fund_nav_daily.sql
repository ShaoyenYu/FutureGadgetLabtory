-- 每日净值表（历史上由 fund_nav_daily 改名为 fund_nav，约束 / 触发器沿用 fund_nav_daily_* 命名）
-- 东方财富净值为 4 位小数，且存在 >= 1000 的净值，因此使用 NUMERIC(14, 4)
CREATE TABLE IF NOT EXISTS public.fund_nav (
  fund_id VARCHAR(16) NOT NULL,
  date DATE NOT NULL,
  net_asset_value NUMERIC(14, 4),
  accumulated_asset_value NUMERIC(14, 4),
  _create_timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  _update_timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT fund_nav_daily_pkey PRIMARY KEY (fund_id, date)
);

CREATE INDEX IF NOT EXISTS idx_fund_nav_cover
ON public.fund_nav (fund_id, date)
INCLUDE (net_asset_value, accumulated_asset_value);

CREATE OR REPLACE FUNCTION public.set_fund_nav_daily_updated_timestamp()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
  NEW._update_timestamp := NOW();
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS fund_nav_daily_set_updated ON public.fund_nav;
CREATE TRIGGER fund_nav_daily_set_updated
BEFORE UPDATE ON public.fund_nav
FOR EACH ROW
EXECUTE FUNCTION public.set_fund_nav_daily_updated_timestamp();
