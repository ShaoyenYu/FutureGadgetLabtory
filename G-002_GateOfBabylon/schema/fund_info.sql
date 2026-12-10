CREATE TABLE IF NOT EXISTS public.fund_info (
  fund_id TEXT PRIMARY KEY,
  fund_name TEXT NOT NULL,
  fund_type TEXT,
  _create_timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  _update_timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE public.fund_info ADD COLUMN IF NOT EXISTS fund_type TEXT;
ALTER TABLE public.fund_info ALTER COLUMN fund_name TYPE TEXT;

CREATE OR REPLACE FUNCTION public.set_fund_info_updated_timestamp()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
  NEW._update_timestamp := NOW();
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS fund_info_set_updated ON public.fund_info;
CREATE TRIGGER fund_info_set_updated
BEFORE UPDATE ON public.fund_info
FOR EACH ROW
EXECUTE FUNCTION public.set_fund_info_updated_timestamp();
