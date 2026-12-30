select
    issued,
    count(*)::int as gauges,
    count(*) filter (where held)::int as held,
    date_diff('minute', issued, max(made)) as minutes_to_make,
    date_diff('hour', lag(issued) over (order by issued), issued) as hours_since_previous
from {{ ref('stg_hourly_issues') }}
group by issued
