select
    lead_h, level_band,
    count(*) as forecasts,
    count(distinct gauge_id) as gauges,
    avg(error_m) as mean_error_m,
    median(error_m) as median_error_m,
    avg(in_90_range::int) as in_90_range
from {{ ref('fct_forecast_scored') }}
group by lead_h, level_band
