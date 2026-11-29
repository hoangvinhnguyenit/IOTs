create table if not exists public.app_users (
    username      text primary key,
    password_hash text not null,
    role          text not null default 'member' check (role in ('admin', 'member')),
    devices       jsonb not null default '[]'::jsonb,
    active        boolean not null default true
);
-- Bật RLS và không tạo policy: chỉ server (service key) đọc/ghi được.
alter table public.app_users enable row level security;
