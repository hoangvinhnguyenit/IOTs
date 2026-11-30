-- DỮ LIỆU CHẠY THỬ tháng 11/2026 (is_simulated = true), không phải số đo thật.
-- Chạy lại sẽ thay dữ liệu thử của tháng 11; dữ liệu thật không bị đụng tới.
begin;
delete from public.device_events where is_simulated
  and occurred_at >= '2026-11-01 00:00+07' and occurred_at < '2026-12-01 00:00+07';
delete from public.sensor_readings where is_simulated
  and recorded_at >= '2026-11-01 00:00+07' and recorded_at < '2026-12-01 00:00+07';

with slots(start_at, rand_start, min_dur, rand_dur, weekend_only) as (
    values (time '05:30', 60, 20, 60, false),    -- sáng
           (time '11:30', 60, 30, 90, true),     -- trưa cuối tuần
           (time '18:00', 90, 90, 180, false)    -- tối
),
plan as materialized (
    select d.id as device_id,
           ((day::date + s.start_at) + random() * s.rand_start * interval '1 minute')
               at time zone 'Asia/Ho_Chi_Minh' as on_at,
           (s.min_dur + random() * s.rand_dur) * interval '1 minute' as duration
    from generate_series(date '2026-11-01', date '2026-11-30', interval '1 day') day
    cross join public.devices d
    cross join slots s
    where d.is_active
      and (not s.weekend_only or extract(isodow from day) >= 6)
      and random() > 0.15
)
insert into public.device_events (device_id, is_on, source, is_simulated, occurred_at)
select p.device_id, e.is_on, 'system', true, e.at
from plan p
cross join lateral (values (true, p.on_at), (false, p.on_at + p.duration)) e(is_on, at)
where p.on_at + p.duration < now();

-- Nhiệt độ, độ ẩm mỗi giờ
insert into public.sensor_readings (temperature, humidity, is_simulated, recorded_at)
select round((28 + 4 * sin((extract(hour from h) - 8) * pi() / 12) + random() - 0.5)::numeric, 2),
       round((70 - 12 * sin((extract(hour from h) - 8) * pi() / 12) + random() * 4 - 2)::numeric, 2),
       true, h at time zone 'Asia/Ho_Chi_Minh'
from generate_series(timestamp '2026-11-01 00:00', timestamp '2026-11-30 23:00', interval '1 hour') h
where h at time zone 'Asia/Ho_Chi_Minh' <= now();
commit;

select count(distinct day) as so_ngay, round(sum(energy_kwh), 3) as tong_kwh
from public.v_energy_daily
where is_simulated and day between '2026-11-01' and '2026-11-30';
