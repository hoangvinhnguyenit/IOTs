-- Phân quyền theo chức năng web. Chạy trong Supabase SQL Editor.
alter table public.app_users add column if not exists features jsonb not null
    default '["dashboard","assistant","energy","history","chats"]'::jsonb;
grant select (features) on public.app_users to authenticated;
