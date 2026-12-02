-- ESP32 tự gửi nhiệt độ, độ ẩm lên Supabase. Chạy trong SQL Editor (sau 003_climate.sql).
-- ESP32 chỉ gọi MỘT hàm esp_report bằng khóa công khai (anon) kèm mã thiết bị.
-- Không đưa khóa sb_secret_ vào ESP32.

-- Mã thiết bị: chỉ lưu bản băm, không ai đọc lại được mã gốc.
create table if not exists public.esp_devices (
    name       text primary key,
    token_hash text not null,
    created_at timestamptz not null default now()
);
alter table public.esp_devices enable row level security;
revoke all on public.esp_devices from anon, authenticated;
grant all on public.esp_devices to service_role;

-- Bước 1: ĐỔI mã dưới đây thành chuỗi ngẫu nhiên dài của bạn (ít nhất 24 ký tự), rồi chạy.
-- Cùng chuỗi này sẽ điền vào main.py (DEVICE_TOKEN).
insert into public.esp_devices (name, token_hash)
values ('esp32', encode(sha256(convert_to('DOI-MA-NAY-THANH-CHUOI-NGAU-NHIEN-DAI', 'UTF8')), 'hex'))
on conflict (name) do update set token_hash = excluded.token_hash;

-- ESP32 gọi hàm này mỗi chu kỳ. Hàm: kiểm tra mã, lưu mẫu nếu đang bật thu,
-- báo "còn sống", và trả về cài đặt (bật/tắt, chu kỳ) cho ESP32.
create or replace function public.esp_report(p_token text, p_temperature numeric, p_humidity numeric)
returns jsonb
language plpgsql security definer set search_path = public as $$
declare
    s public.sensor_settings;
    t numeric := case when p_temperature between -40 and 85 then p_temperature end;
    h numeric := case when p_humidity between 0 and 100 then p_humidity end;
begin
    if not exists (select 1 from public.esp_devices
                   where token_hash = encode(sha256(convert_to(coalesce(p_token, ''), 'UTF8')), 'hex')) then
        raise exception 'unauthorized' using errcode = '28000';
    end if;

    select * into s from public.sensor_settings where id = 1;
    if s.enabled and (t is not null or h is not null) then
        insert into public.sensor_readings (temperature, humidity) values (t, h);
    end if;

    update public.sensor_settings
       set last_seen_at = now(),
           last_error = case when s.enabled and t is null and h is null
                             then 'ESP32 không đọc được DHT11' else null end
     where id = 1;

    return jsonb_build_object('enabled', s.enabled, 'interval_minutes', s.interval_minutes);
end $$;

revoke all on function public.esp_report(text, numeric, numeric) from public;
grant execute on function public.esp_report(text, numeric, numeric) to anon, authenticated;

notify pgrst, 'reload schema';
