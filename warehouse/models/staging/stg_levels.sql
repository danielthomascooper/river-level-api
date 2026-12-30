select gauge_id, time as observed_at, level_m
from {{ source('lake', 'observed_hourly') }}
