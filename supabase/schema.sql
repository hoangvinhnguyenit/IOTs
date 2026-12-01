-- =====================================================================
-- CSDL NHÀ THÔNG MINH IoT TÍCH HỢP TRỢ LÝ AI (Supabase / PostgreSQL)
-- Cách chạy: Supabase > SQL Editor > New query > dán toàn bộ file > Run.
-- Chạy lại nhiều lần được, không xóa dữ liệu cũ.
-- =====================================================================
begin;

-- ---------- 1. NGƯỜI DÙNG VÀ PHÂN QUYỀN ----------
-- Giữ đúng cấu trúc web đang dùng, chỉ thêm cột mới.
create table if not exists public.app_users (
    username      text primary key,
    password_hash text not null,
    role          text not null default 'member' check (role in ('admin', 'member')),
    devices       jsonb not null default '[]'::jsonb,
    active        boolean not null default true
);
alter table public.app_users add column if not exists full_name  text;
alter table public.app_users add column if not exists auth_id    uuid unique references auth.users(id) on delete set null;
alter table public.app_users add column if not exists created_at timestamptz not null default now();
alter table public.app_users add column if not exists features jsonb not null
    default '["dashboard","assistant","energy","climate","history","chats"]'::jsonb;

-- ---------- 2. THIẾT BỊ VÀ CÔNG SUẤT ----------
create table if not exists public.devices (
    id            text primary key,          -- '1'..'4' trùng với web
    name          text not null,
    type          text not null default 'light' check (type in ('light', 'fan', 'other')),
    room          text not null default 'Phòng thử nghiệm',
    rated_power_w numeric(8,2) not null check (rated_power_w >= 0),
    relay_pin     int,
    is_active     boolean not null default true,
    created_at    timestamptz not null default now()
);

-- Công suất theo mức tốc độ (quạt)
create table if not exists public.device_power_levels (
    device_id text not null references public.devices(id) on delete cascade,
    level     smallint not null check (level between 1 and 5),
    power_w   numeric(8,2) not null check (power_w >= 0),
    primary key (device_id, level)
);

-- Bảng quyền chuẩn hóa, TỰ ĐỒNG BỘ từ app_users.devices (không sửa tay)
create table if not exists public.user_devices (
    username   text not null references public.app_users(username) on update cascade on delete cascade,
    device_id  text not null references public.devices(id) on delete cascade,
    granted_at timestamptz not null default now(),
    primary key (username, device_id)
);

-- ---------- 3. HỘI THOẠI ----------
create table if not exists public.chat_sessions (
    id         uuid primary key default gen_random_uuid(),
    username   text references public.app_users(username) on update cascade on delete set null,
    title      text,
    created_at timestamptz not null default now()
);

create table if not exists public.chat_messages (
    id                bigint generated always as identity primary key,
    session_id        uuid not null references public.chat_sessions(id) on delete cascade,
    role              text not null check (role in ('user', 'assistant', 'system', 'tool')),
    input_type        text not null default 'text' check (input_type in ('text', 'voice')),
    content           text not null,
    model             text,
    prompt_tokens     int,
    completion_tokens int,
    created_at        timestamptz not null default now()
);

-- ---------- 4. TỰ ĐỘNG HÓA ----------
create table if not exists public.automation_rules (
    id         bigint generated always as identity primary key,
    name       text not null,
    sensor     text not null check (sensor in ('temperature', 'humidity', 'light')),
    operator   text not null check (operator in ('>', '>=', '<', '<=')),
    threshold  numeric(10,2) not null,
    device_id  text not null references public.devices(id) on delete cascade,
    turn_on    boolean not null,
    is_active  boolean not null default true,
    created_by text references public.app_users(username) on update cascade on delete set null,
    created_at timestamptz not null default now()
);

-- ---------- 5. NHẬT KÝ LỆNH (kể cả lệnh bị chặn / lỗi) ----------
create table if not exists public.command_logs (
    id            bigint generated always as identity primary key,
    username      text references public.app_users(username) on update cascade on delete set null,
    device_id     text references public.devices(id) on delete set null,
    source        text not null check (source in ('web', 'chat_text', 'chat_voice', 'automation', 'physical')),
    message_id    bigint references public.chat_messages(id) on delete set null,
    rule_id       bigint references public.automation_rules(id) on delete set null,
    function_name text,
    arguments     jsonb,
    verdict       text not null default 'allowed'
                  check (verdict in ('allowed', 'denied', 'invalid', 'need_confirm', 'clarify')),
    success       boolean,
    error_message text,
    received_at   timestamptz not null default now(),   -- nhận lệnh
    llm_done_at   timestamptz,                          -- LLM trả lời xong
    sent_at       timestamptz,                          -- gửi tới ESP32
    done_at       timestamptz                           -- ESP32 phản hồi
);

-- ---------- 6. NHẬT KÝ BẬT/TẮT (nguồn tính điện năng) ----------
create table if not exists public.device_events (
    id           bigint generated always as identity primary key,
    device_id    text not null references public.devices(id) on delete restrict,
    is_on        boolean not null,
    speed_level  smallint check (speed_level between 1 and 5),
    power_w      numeric(8,2) check (power_w >= 0),     -- để trống: tự lấy từ thiết bị
    source       text not null check (source in ('web', 'chat_text', 'chat_voice', 'automation', 'physical', 'system')),
    username     text references public.app_users(username) on update cascade on delete set null,
    command_id   bigint references public.command_logs(id) on delete set null,
    is_simulated boolean not null default false,        -- đánh dấu dữ liệu mô phỏng
    occurred_at  timestamptz not null default now()
);
create index if not exists idx_events_device_time on public.device_events (device_id, occurred_at);
create index if not exists idx_commands_time      on public.command_logs (received_at);
create index if not exists idx_messages_session   on public.chat_messages (session_id, created_at);

create table if not exists public.device_states (
    device_id   text primary key references public.devices(id) on delete cascade,
    is_on       boolean not null default false,
    speed_level smallint,
    updated_at  timestamptz not null default now()
);

-- ---------- 7. CẢM BIẾN ----------
create table if not exists public.sensor_readings (
    id           bigint generated always as identity primary key,
    temperature  numeric(5,2),
    humidity     numeric(5,2),
    light_level  numeric(10,2),
    is_simulated boolean not null default false,
    recorded_at  timestamptz not null default now()
);
create index if not exists idx_sensor_time on public.sensor_readings (recorded_at);

-- ---------- 8. DỰ BÁO ĐIỆN NĂNG ----------
create table if not exists public.forecast_models (
    id          bigint generated always as identity primary key,
    name        text not null,
    algorithm   text not null check (algorithm in ('lstm', 'moving_average', 'linear_regression', 'random_forest', 'xgboost')),
    granularity text not null check (granularity in ('hour', 'day')),
    params      jsonb,
    mae         numeric,
    rmse        numeric,
    mape        numeric,
    trained_at  timestamptz not null default now()
);

create table if not exists public.energy_forecasts (
    model_id     bigint not null references public.forecast_models(id) on delete cascade,
    device_id    text not null references public.devices(id) on delete cascade,
    target_time  timestamptz not null,
    predicted_wh numeric(12,3) not null,
    created_at   timestamptz not null default now(),
    primary key (model_id, device_id, target_time)
);

-- ---------- 9. THỰC NGHIỆM ĐÁNH GIÁ ----------
create table if not exists public.test_commands (
    id              bigint generated always as identity primary key,
    sentence        text not null,
    category        text not null check (category in ('direct', 'indirect', 'multi_device', 'ambiguous', 'out_of_scope')),
    expected_intent text not null,
    expected_args   jsonb
);

create table if not exists public.test_results (
    id            bigint generated always as identity primary key,
    command_id    bigint not null references public.test_commands(id) on delete cascade,
    config        char(1) not null check (config in ('A', 'B', 'C')),
    input_type    text not null default 'text' check (input_type in ('text', 'voice')),
    transcript    text,                  -- dùng tính WER
    actual_intent text,
    actual_args   jsonb,
    is_correct    boolean not null,
    is_dangerous  boolean not null default false,
    latency_ms    int,
    tested_at     timestamptz not null default now()
);

create table if not exists public.sus_responses (
    id         bigint generated always as identity primary key,
    tester     text not null,
    q1 smallint not null check (q1 between 1 and 5), q2 smallint not null check (q2 between 1 and 5),
    q3 smallint not null check (q3 between 1 and 5), q4 smallint not null check (q4 between 1 and 5),
    q5 smallint not null check (q5 between 1 and 5), q6 smallint not null check (q6 between 1 and 5),
    q7 smallint not null check (q7 between 1 and 5), q8 smallint not null check (q8 between 1 and 5),
    q9 smallint not null check (q9 between 1 and 5), q10 smallint not null check (q10 between 1 and 5),
    score numeric(5,1) generated always as
        (((q1-1)+(5-q2)+(q3-1)+(5-q4)+(q5-1)+(5-q6)+(q7-1)+(5-q8)+(q9-1)+(5-q10)) * 2.5) stored,
    created_at timestamptz not null default now()
);

-- ---------- 10. TRIGGER ----------
create or replace function public.fill_event_power() returns trigger
language plpgsql set search_path = public as $$
begin
    if new.power_w is null then
        new.power_w := coalesce(
            (select power_w from device_power_levels where device_id = new.device_id and level = new.speed_level),
            (select rated_power_w from devices where id = new.device_id));
    end if;
    return new;
end $$;

create or replace function public.apply_device_state() returns trigger
language plpgsql security definer set search_path = public as $$
begin
    if not new.is_simulated then
        insert into device_states (device_id, is_on, speed_level, updated_at)
        values (new.device_id, new.is_on, new.speed_level, new.occurred_at)
        on conflict (device_id) do update
           set is_on = excluded.is_on, speed_level = excluded.speed_level, updated_at = excluded.updated_at
         where device_states.updated_at <= excluded.updated_at;
    end if;
    return new;
end $$;

create or replace function public.sync_user_devices() returns trigger
language plpgsql security definer set search_path = public as $$
begin
    delete from user_devices where username = new.username and not (new.devices ? device_id);
    insert into user_devices (username, device_id)
    select new.username, d.id from devices d where new.devices ? d.id
    on conflict do nothing;
    return new;
end $$;

drop trigger if exists trg_event_power on public.device_events;
create trigger trg_event_power before insert on public.device_events
    for each row execute function public.fill_event_power();
drop trigger if exists trg_event_state on public.device_events;
create trigger trg_event_state after insert on public.device_events
    for each row execute function public.apply_device_state();
drop trigger if exists trg_sync_devices on public.app_users;
create trigger trg_sync_devices after insert or update of devices on public.app_users
    for each row execute function public.sync_user_devices();

-- ---------- 11. THỐNG KÊ ĐIỆN NĂNG: E = P x t ----------
-- Mỗi sự kiện "bật" kéo dài đến sự kiện kế tiếp của cùng thiết bị.
create or replace view public.v_usage_sessions with (security_invoker = true) as
select device_id, is_simulated, source, username, power_w, speed_level,
       occurred_at as started_at, ended_at,
       round((extract(epoch from ended_at - occurred_at) / 3600)::numeric, 4) as hours_on,
       round((power_w * extract(epoch from ended_at - occurred_at) / 3600)::numeric, 3) as energy_wh
from (
    select e.*, coalesce(lead(occurred_at) over (partition by device_id, is_simulated order by occurred_at, id),
                         greatest(now(), occurred_at)) as ended_at
    from public.device_events e
) t
where is_on;

-- Chia theo giờ (giờ Việt Nam)
create or replace view public.v_energy_hourly with (security_invoker = true) as
select s.device_id, s.is_simulated, h.hour_local,
       round(sum(extract(epoch from least(s.ended_at, h.hour_end) - greatest(s.started_at, h.hour_start)) / 60)::numeric, 2) as minutes_on,
       round(sum(s.power_w * extract(epoch from least(s.ended_at, h.hour_end) - greatest(s.started_at, h.hour_start)) / 3600)::numeric, 3) as energy_wh
from public.v_usage_sessions s
cross join lateral (
    select g as hour_local,
           g at time zone 'Asia/Ho_Chi_Minh' as hour_start,
           (g + interval '1 hour') at time zone 'Asia/Ho_Chi_Minh' as hour_end
    from generate_series(date_trunc('hour', s.started_at at time zone 'Asia/Ho_Chi_Minh'),
                         date_trunc('hour', s.ended_at at time zone 'Asia/Ho_Chi_Minh'),
                         interval '1 hour') g
) h
where least(s.ended_at, h.hour_end) > greatest(s.started_at, h.hour_start)
group by s.device_id, s.is_simulated, h.hour_local;

create or replace view public.v_energy_daily with (security_invoker = true) as
select v.device_id, d.name as device_name, v.is_simulated, v.hour_local::date as day,
       sum(v.minutes_on) as minutes_on,
       round(sum(v.energy_wh) / 1000, 4) as energy_kwh
from public.v_energy_hourly v
join public.devices d on d.id = v.device_id
group by v.device_id, d.name, v.is_simulated, v.hour_local::date;

-- Chuỗi theo giờ cho LSTM: giờ không dùng = 0, kèm cảm biến.
-- Ví dụ: select * from energy_series('2026-12-01', '2026-12-07');
create or replace function public.energy_series(p_from date, p_to date)
returns table (device_id text, hour_local timestamp, hour_of_day int, day_of_week int,
               minutes_on numeric, energy_wh numeric, temperature numeric, humidity numeric, light_level numeric)
language sql stable set search_path = public as $$
    select d.id, h, extract(hour from h)::int, extract(isodow from h)::int,
           coalesce(e.minutes_on, 0), coalesce(e.energy_wh, 0), s.t, s.hu, s.l
    from devices d
    cross join generate_series(p_from::timestamp, p_to::timestamp + interval '23 hours', interval '1 hour') h
    left join v_energy_hourly e on e.device_id = d.id and e.hour_local = h and not e.is_simulated
    left join lateral (
        select round(avg(temperature), 2) t, round(avg(humidity), 2) hu, round(avg(light_level), 2) l
        from sensor_readings r
        where not r.is_simulated
          and r.recorded_at >= h at time zone 'Asia/Ho_Chi_Minh'
          and r.recorded_at <  (h + interval '1 hour') at time zone 'Asia/Ho_Chi_Minh'
    ) s on true
    where d.is_active
      and h <= now() at time zone 'Asia/Ho_Chi_Minh'
    order by d.id, h
$$;

-- ---------- 12. BẢO MẬT: RBAC + ROW LEVEL SECURITY ----------
create or replace function public.current_username() returns text
language sql stable security definer set search_path = public as $$
    select username from app_users where auth_id = auth.uid() and active
$$;

create or replace function public.is_admin() returns boolean
language sql stable security definer set search_path = public as $$
    select exists (select 1 from app_users where auth_id = auth.uid() and active and role = 'admin')
$$;

create or replace function public.can_use_device(p_device text) returns boolean
language sql stable security definer set search_path = public as $$
    select is_admin() or exists (
        select 1 from user_devices where username = current_username() and device_id = p_device)
$$;

do $$
declare t text;
begin
    foreach t in array array['app_users','devices','device_power_levels','user_devices','chat_sessions',
        'chat_messages','automation_rules','command_logs','device_events','device_states','sensor_readings',
        'forecast_models','energy_forecasts','test_commands','test_results','sus_responses']
    loop
        execute format('alter table public.%I enable row level security', t);
        execute format('revoke all on public.%I from anon, authenticated', t);
        execute format('grant all on public.%I to service_role', t);
        if t <> 'app_users' then
            execute format('grant select on public.%I to authenticated', t);
        end if;
        execute format('drop policy if exists p_read on public.%I', t);
    end loop;
    -- Bảng chỉ quản trị viên xem
    foreach t in array array['test_commands','test_results','sus_responses']
    loop
        execute format('create policy p_read on public.%I for select to authenticated using (public.is_admin())', t);
    end loop;
    -- Bảng mọi tài khoản đang hoạt động đều xem được
    foreach t in array array['sensor_readings','forecast_models']
    loop
        execute format('create policy p_read on public.%I for select to authenticated using (public.current_username() is not null)', t);
    end loop;
    -- Bảng lọc theo thiết bị được cấp quyền
    foreach t in array array['device_power_levels','automation_rules','device_events','device_states','energy_forecasts']
    loop
        execute format('create policy p_read on public.%I for select to authenticated using (public.can_use_device(device_id))', t);
    end loop;
end $$;

-- Không bao giờ cho trình duyệt đọc password_hash
grant select (username, full_name, role, devices, features, active, auth_id, created_at) on public.app_users to authenticated;
create policy p_read on public.app_users for select to authenticated
    using (public.is_admin() or auth_id = auth.uid());
create policy p_read on public.devices for select to authenticated using (public.can_use_device(id));
create policy p_read on public.user_devices for select to authenticated
    using (public.is_admin() or username = public.current_username());
create policy p_read on public.chat_sessions for select to authenticated
    using (public.is_admin() or username = public.current_username());
create policy p_read on public.chat_messages for select to authenticated
    using (exists (select 1 from public.chat_sessions s where s.id = session_id));
create policy p_read on public.command_logs for select to authenticated
    using (public.is_admin() or username = public.current_username());

revoke all on public.v_usage_sessions, public.v_energy_hourly, public.v_energy_daily from anon, authenticated;
grant select on public.v_usage_sessions, public.v_energy_hourly, public.v_energy_daily to authenticated, service_role;

-- ---------- 13. DỮ LIỆU BAN ĐẦU ----------
-- SỬA CÔNG SUẤT theo nhãn thiết bị thật (số dưới đây chỉ là ví dụ).
insert into public.devices (id, name, type, rated_power_w) values
    ('1', 'Đèn 1', 'light', 9),
    ('2', 'Đèn 2', 'light', 9),
    ('3', 'Đèn 3', 'light', 9),
    ('4', 'Đèn 4', 'light', 9)
on conflict (id) do nothing;

-- Đồng bộ quyền cho tài khoản đã có từ trước
update public.app_users set devices = devices;

commit;

-- ---------- NHIỆT ĐỘ, ĐỘ ẨM (giống 003_climate.sql) ----------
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
