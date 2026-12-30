{{ config(materialized='incremental', unique_key=['issued', 'gauge_id', 'lead_h'], incremental_strategy='delete+insert') }}
-- Forecasts are scored as their hours come to pass, so each run revisits the last 72 hours of issues, plus two days for late readings.
select
    f.issued, f.gauge_id, f.lead_h, f.valid_at,
    f.p05, f.p50, f.p95,
    o.level_m,
    abs(f.p50 - o.level_m) as error_m,
    o.level_m between f.p05 and f.p95 as in_90_range,
    case
        when o.level_m >= g.very_high_m then 'very_high'
        when o.level_m >= g.high_m then 'high'
        when o.level_m >= g.raised_m then 'raised'
        else 'normal'
    end as level_band
from {{ ref('stg_hourly_forecasts') }} f
join {{ ref('stg_levels') }} o on o.gauge_id = f.gauge_id and o.observed_at = f.valid_at
join {{ ref('stg_gauges') }} g on g.gauge_id = f.gauge_id
where f.lead_h in ({{ var('leads') | join(', ') }})
{% if is_incremental() %}
  and f.issued >= (select max(issued) - interval 5 day from {{ this }})
{% endif %}
