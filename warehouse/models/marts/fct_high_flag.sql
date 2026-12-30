with flags as (
    select
        i.gauge_id, i.issued, i.chance_high_24h,
        coalesce(i.issued - lag(i.issued) over (partition by i.gauge_id order by i.issued) > interval 24 hour, true) as is_new
    from {{ ref('stg_hourly_issues') }} i
    join {{ ref('stg_gauges') }} g using (gauge_id)
    where i.chance_high_24h >= {{ var('flag_chance') }} and g.steady_below_m is null
),
numbered as (
    select *, sum(is_new::int) over (partition by gauge_id order by issued) as spell
    from flags
),
spells as (
    select gauge_id, spell, min(issued) as first_issued, max(issued) as last_issued, max(chance_high_24h) as highest_chance
    from numbered
    group by gauge_id, spell
)
select
    s.gauge_id, s.first_issued, s.last_issued, s.highest_chance,
    max(l.level_m) >= any_value(g.high_m) as came_true
from spells s
join {{ ref('stg_gauges') }} g using (gauge_id)
join {{ ref('stg_levels') }} l
    on l.gauge_id = s.gauge_id and l.observed_at > s.first_issued and l.observed_at <= s.last_issued + interval 24 hour
where s.last_issued + interval 24 hour <= (select max(observed_at) from {{ ref('stg_levels') }})
group by all
having count(*) >= 20
