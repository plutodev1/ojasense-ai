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

-- Anonymous usage events (no message text, names or numbers).
create table if not exists public.events (
  id bigint generated always as identity primary key,
  ts double precision not null,
  channel text not null,
  user_hash text not null,
  kind text not null,
  item text
);
create index if not exists events_ts on public.events (ts desc);
alter table public.events enable row level security;

-- Market agents (invite-code sign-up, stall listings, referral links).
create table if not exists public.agents (
  user_key text primary key,
  username text,
  name text,
  kind text not null default 'trader',
  market text,
  stall text,
  ref_code text unique,
  joined_ts double precision not null
);
alter table public.agents enable row level security;

create table if not exists public.invites (
  code text primary key,
  kind text not null default 'trader',
  market text,
  created_ts double precision not null,
  used_by text,
  used_ts double precision
);
alter table public.invites enable row level security;

-- One row per new user brought in by an agent's invite link (anonymous hash only).
create table if not exists public.referrals (
  user_hash text primary key,
  ref_code text not null,
  ts double precision not null
);
create index if not exists referrals_ref on public.referrals (ref_code);
alter table public.referrals enable row level security;
