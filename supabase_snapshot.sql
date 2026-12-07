CREATE TABLE IF NOT EXISTS public.event_bot_snapshots (id TEXT PRIMARY KEY, payload JSONB NOT NULL);
ALTER TABLE public.event_bot_snapshots ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.event_bot_snapshots FROM anon, authenticated;
GRANT SELECT ON public.event_bot_snapshots TO anon, authenticated;
GRANT SELECT, INSERT, UPDATE ON public.event_bot_snapshots TO service_role;
DROP POLICY IF EXISTS "public event snapshot read" ON public.event_bot_snapshots;
CREATE POLICY "public event snapshot read" ON public.event_bot_snapshots FOR SELECT TO anon, authenticated USING (id = 'current');
