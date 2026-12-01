-- DỮ LIỆU ẢO tháng 11/2026 để thử giá bậc 4 (is_simulated = true).
-- Tổng 540 kWh: mỗi thiết bị bật 07:00-17:00 hằng ngày với công suất GIẢ.
-- Không sửa công suất trong bảng devices, không đụng dữ liệu thật.
begin;
delete from public.device_events where is_simulated
  and occurred_at >= '2026-11-01 00:00+07' and occurred_at < '2026-12-01 00:00+07';

insert into public.device_events (device_id, is_on, power_w, source, is_simulated, occurred_at)
select d.id, e.is_on,
       540000.0 / (count(*) over () / 2 * 10),   -- W = tổng Wh / (số lần bật x 10 giờ)
       'system', true,
       (day::date + e.at) at time zone 'Asia/Ho_Chi_Minh'
from generate_series(date '2026-11-01', date '2026-11-30', interval '1 day') day
cross join public.devices d
cross join (values (true, time '07:00'), (false, time '17:00')) e(is_on, at)
where d.is_active;
commit;

-- Kiểm tra kết quả
with t as (
    select sum(energy_kwh) as kwh from public.v_energy_daily
    where is_simulated and day between '2026-11-01' and '2026-11-30'
),
b as (
    select * from (values (1, 0, 100, 1901), (2, 100, 200, 2289), (3, 200, 400, 2894),
                          (4, 400, 700, 3456), (5, 700, 1000000, 3844)) v(bac, tu, den, gia)
),
ct as (
    select b.bac, greatest(least(t.kwh, b.den) - b.tu, 0) as kwh, b.gia from b cross join t
)
select 'Bậc ' || bac as muc, round(kwh, 3) as kwh, gia as don_gia, round(kwh * gia) as thanh_tien from ct where kwh > 0
union all select 'Chưa VAT', round(sum(kwh), 3), null, round(sum(kwh * gia)) from ct
union all select 'Gồm VAT 10%', null, null, round(round(sum(kwh * gia)) * 1.1) from ct;
