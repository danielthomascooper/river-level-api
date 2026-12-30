select distinct gauge_id from {{ ref('stg_hourly_issues') }} where gauge_id not in (select gauge_id from {{ ref('dim_gauge') }})
