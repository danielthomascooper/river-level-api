select
    g.*,
    g.steady_below_m is not null as is_steady,
    count(a.area_code)::int as warning_areas
from {{ ref('stg_gauges') }} g
left join {{ ref('stg_gauge_warning_areas') }} a using (gauge_id)
group by all
