select issued, gauge_id, lead_h, valid as valid_at, p05, p25, p50, p75, p95
from {{ source('lake', 'forecast_hourly') }}
