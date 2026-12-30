select distinct area_code, gauge_id
from {{ source('lake', 'gauge_warning_areas') }}
