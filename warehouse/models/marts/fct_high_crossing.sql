-- Each time a river first reached High after 24 hours below it, and how early our 24-hour chance had said so.
with levels as (
    select
        l.gauge_id, l.observed_at, l.level_m, g.high_m,
        max(l.level_m) over day_before as highest_before,
        count(*) over day_before as hours_before
    from {{ ref('stg_levels') }} l
    join {{ ref('stg_gauges') }} g using (gauge_id)
    where g.steady_below_m is null
    window day_before as (partition by l.gauge_id order by l.observed_at range between interval 24 hour preceding and interval 1 hour preceding)
),
crossings as (
    select gauge_id, observed_at as crossed_at, level_m
    from levels
    where level_m >= high_m and highest_before < high_m and hours_before >= 20
),
said as (
    -- Counted from when a forecast was ready, not from the hour it was made for.
    select
        c.gauge_id, c.crossed_at,
        count(i.issued) as issues_before,
        max(i.chance_high_24h) as highest_chance,
        min(i.made) filter (where i.chance_high_24h >= {{ var('flag_chance') }}) as first_flagged_at
    from crossings c
    left join {{ ref('stg_hourly_issues') }} i
        on i.gauge_id = c.gauge_id and i.made < c.crossed_at and i.issued >= c.crossed_at - interval 24 hour
    group by all
)
select
    c.gauge_id, c.crossed_at, c.level_m, s.issues_before::int as issues_before, s.highest_chance, s.first_flagged_at,
    s.first_flagged_at is not null as was_flagged,
    date_diff('minute', s.first_flagged_at, c.crossed_at) / 60 as hours_ahead
from crossings c
join said s using (gauge_id, crossed_at)
