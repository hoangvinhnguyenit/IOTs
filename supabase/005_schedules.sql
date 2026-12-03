-- Hẹn giờ bật/tắt thiết bị. Chạy trong Supabase SQL Editor (sau schema.sql).
create table if not exists public.schedules (
    id          bigint generated always as identity primary key,
    name        text not null,
    device_ids  text[] not null,
    on_time     time,                                   -- giờ bật (để trống: không bật)
    off_time    time,                                   -- giờ tắt (để trống: không tắt)
    days        smallint[] not null default '{1,2,3,4,5,6,7}',   -- 1 = Thứ Hai ... 7 = Chủ nhật
    run_date    date,                                   -- hẹn MỘT LẦN: ngày bắt đầu; để trống = lặp lại hằng tuần
    is_active   boolean not null default true,
    created_by  text references public.app_users(username) on update cascade on delete cascade,
    created_at  timestamptz not null default now(),
    last_on_at  timestamptz,                            -- mốc bật gần nhất đã chạy
    last_off_at timestamptz,                            -- mốc tắt gần nhất đã chạy
    last_error  text,
    constraint schedules_has_time check (on_time is not null or off_time is not null),
    constraint schedules_has_device check (cardinality(device_ids) > 0)
);
create index if not exists idx_schedules_active on public.schedules (is_active);

-- Bộ chạy hẹn giờ (dịch vụ cron bên ngoài gọi /cron/schedules mỗi phút) báo còn sống
create table if not exists public.scheduler_state (
    id          int primary key default 1 check (id = 1),
    last_run_at timestamptz,
    last_error  text
);
insert into public.scheduler_state (id) values (1) on conflict (id) do nothing;

do $$
declare t text;
begin
    foreach t in array array['schedules','scheduler_state']
    loop
        execute format('alter table public.%I enable row level security', t);
        execute format('revoke all on public.%I from anon, authenticated', t);
        execute format('grant all on public.%I to service_role', t);
    end loop;
end $$;
