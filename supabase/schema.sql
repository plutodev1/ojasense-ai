-- Run once in Supabase > SQL Editor. Stores live market price reports for OjaSense.
create table if not exists public.reports (
  id bigint generated always as identity primary key,
  item text not null,
  market text not null,
  price integer not null check (price > 0),
  reporter text,
  ts double precision not null
);
create index if not exists reports_item_ts on public.reports (item, ts desc);

-- Only the server (service key) reads and writes. No public access.
alter table public.reports enable row level security;
