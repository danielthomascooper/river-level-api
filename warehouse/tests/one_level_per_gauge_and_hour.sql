select gauge_id, observed_at from {{ ref('stg_levels') }} group by all having count(*) > 1
