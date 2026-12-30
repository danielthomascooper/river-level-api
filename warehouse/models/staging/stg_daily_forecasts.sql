select issued as issued_on, gauge_id, lead_days, day, p05, p25, p50, p75, p95, p99, chance_raised, chance_high, chance_very_high
from {{ source('lake', 'forecast_daily') }}
