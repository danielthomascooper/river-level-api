-- The archive spells types several ways and holds a few exact duplicates; its times are UK clock time.
with cleaned as (
    select distinct
        timezone('Europe/London', sent_uk) as sent_at,
        region, area_code, area_name,
        lower(type) as type
    from {{ source('lake', 'flood_messages') }}
)
select
    sent_at, region, area_code, area_name,
    type like 'update%' as is_update,
    case
        when type like '%severe%' then 'severe_warning'
        when type like '%warning' then 'warning'
        when type like '%alert' or type like '%watch' then 'alert'
    end as severity
from cleaned
