-- Names drift over the years: the newest one is kept.
select
    area_code,
    arg_max(area_name, sent_at) as area_name,
    arg_max(region, sent_at) as region,
    min(sent_at) as first_message_at,
    max(sent_at) as last_message_at,
    count(*) filter (where not is_update)::int as messages
from {{ ref('stg_flood_messages') }}
group by area_code
