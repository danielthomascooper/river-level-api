select * from {{ source('lake', 'issue_hourly') }}
