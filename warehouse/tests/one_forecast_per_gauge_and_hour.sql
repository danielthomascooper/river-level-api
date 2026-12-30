select issued, gauge_id, lead_h from {{ ref('stg_hourly_forecasts') }} group by all having count(*) > 1
