select * from {{ ref('stg_hourly_issues') }}
where chance_high_6h > chance_high_24h or chance_high_24h > chance_raised_24h or chance_very_high_24h > chance_high_24h
   or chance_high_24h not between 0 and 1
