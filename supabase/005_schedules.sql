-- Hẹn giờ bật/tắt thiết bị. ESP32 tự lấy lịch và tự chạy, không cần dịch vụ cron bên ngoài.
-- Chạy trong Supabase SQL Editor SAU 004_esp32_push.sql (dùng lại bảng esp_devices và mã thiết bị).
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
    constraint schedules_has_time check (on_time is not null or off_time is not null),
    constraint schedules_has_device check (cardinality(device_ids) > 0)
);
create index if not exists idx_schedules_active on public.schedules (is_active);

-- ESP32 báo đã đồng bộ lịch lúc nào (để trang web hiện trạng thái)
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

-- ESP32 gọi hàm này mỗi phút: kiểm tra mã thiết bị, trả về các lịch đang bật (gọn để ESP32 xử lý nhẹ).
create or replace function public.esp_schedules(p_token text)
returns jsonb
language plpgsql security definer set search_path = public as $$
declare
    today date := (now() at time zone 'Asia/Ho_Chi_Minh')::date;
    result jsonb;
begin
    if not exists (select 1 from public.esp_devices
                   where token_hash = encode(sha256(convert_to(coalesce(p_token, ''), 'UTF8')), 'hex')) then
        raise exception 'unauthorized' using errcode = '28000';
    end if;

    select coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object(
               'id', s.id, 'd', to_jsonb(s.device_ids),
               'on', to_char(s.on_time, 'HH24:MI'), 'off', to_char(s.off_time, 'HH24:MI'),
               'days', to_jsonb(s.days), 'date', s.run_date))), '[]'::jsonb)
      into result
      from public.schedules s
      left join public.app_users u on u.username = s.created_by
     where s.is_active
       and coalesce(u.active, false)                                     -- chủ lịch còn hoạt động
       and (s.run_date is null or s.run_date >= today - 1);              -- lịch một lần đã qua ngày thì bỏ

    update public.scheduler_state set last_run_at = now(), last_error = null where id = 1;
    return result;
end $$;

-- ESP32 báo mỗi lần tự bật/tắt để vào nhật ký và thống kê điện. p_ago = số giây đã trôi qua từ lúc bật/tắt.
create or replace function public.esp_event(p_token text, p_device text, p_is_on boolean, p_ago int default 0)
returns void
language plpgsql security definer set search_path = public as $$
begin
    if not exists (select 1 from public.esp_devices
                   where token_hash = encode(sha256(convert_to(coalesce(p_token, ''), 'UTF8')), 'hex')) then
        raise exception 'unauthorized' using errcode = '28000';
    end if;
    if not exists (select 1 from public.devices where id = p_device) then
        return;   -- thiết bị không có trong CSDL: bỏ qua
    end if;
    insert into public.device_events (device_id, is_on, source, occurred_at)
    values (p_device, p_is_on, 'automation', now() - make_interval(secs => least(greatest(coalesce(p_ago, 0), 0), 86400)));
end $$;

revoke all on function public.esp_schedules(text) from public;
revoke all on function public.esp_event(text, text, boolean, int) from public;
grant execute on function public.esp_schedules(text) to anon, authenticated;
grant execute on function public.esp_event(text, text, boolean, int) to anon, authenticated;

notify pgrst, 'reload schema';
