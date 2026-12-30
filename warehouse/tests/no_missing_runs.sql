{{ config(severity='warn') }}
select * from {{ ref('issue_quality') }} where hours_since_previous > 6
