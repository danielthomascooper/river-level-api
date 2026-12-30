select * from {{ ref('stg_hourly_forecasts') }} where not (p05 <= p25 and p25 <= p50 and p50 <= p75 and p75 <= p95)
