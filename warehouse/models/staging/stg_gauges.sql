select
    id as gauge_id, name as gauge_name, river, region, lat, lon,
    raised_m, high_m, very_high_m, record_m, try_cast(record_date as date) as record_date,
    steady_below_m, thresholds_provisional, accuracy_grade
from {{ source('lake', 'gauges') }}
