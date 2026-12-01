-- Trang Nhiệt độ - Độ ẩm và cài đặt thu dữ liệu định kỳ. Chạy trong Supabase SQL Editor.
create table if not exists public.sensor_settings (
    id               int primary key default 1 check (id = 1),   -- chỉ một dòng
    enabled          boolean not null default false,
    interval_minutes int not null default 5 check (interval_minutes between 1 and 1440),
    updated_by       text,
    updated_at       timestamptz not null default now(),
    last_seen_at     timestamptz,     -- bộ thu (collector.py) báo còn chạy
    last_error       text
);
insert into public.sensor_settings (id) values (1) on conflict (id) do nothing;
alter table public.sensor_settings enable row level security;
revoke all on public.sensor_settings from anon, authenticated;
grant all on public.sensor_settings to service_role;

-- Gộp theo giờ (giờ Việt Nam) để vẽ biểu đồ
create or replace view public.v_sensor_hourly with (security_invoker = true) as
select date_trunc('hour', recorded_at at time zone 'Asia/Ho_Chi_Minh') as hour_local,
       is_simulated,
       count(temperature) as temp_count, sum(temperature) as temp_sum,
       min(temperature) as temp_min, max(temperature) as temp_max,
       count(humidity) as hum_count, sum(humidity) as hum_sum,
       min(humidity) as hum_min, max(humidity) as hum_max
from public.sensor_readings
group by 1, 2;
revoke all on public.v_sensor_hourly from anon, authenticated;
grant select on public.v_sensor_hourly to authenticated, service_role;

-- Tài khoản tạo mới mặc định có chức năng Nhiệt độ - Độ ẩm
alter table public.app_users alter column features set default
    '["dashboard","assistant","energy","climate","history","chats"]'::jsonb;
