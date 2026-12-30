-- Run from the lake folder:  duckdb -init views.sql
create or replace view gauges as select * from 'gauges.parquet';
create or replace view forecast_hourly as select * from read_parquet('forecast_hourly/*/*.parquet', hive_partitioning = false);
create or replace view issue_hourly as select * from read_parquet('issue_hourly/*/*.parquet', hive_partitioning = false);
create or replace view forecast_daily as select * from read_parquet('forecast_daily/*/*.parquet', hive_partitioning = false);
create or replace view observed_hourly as select * from read_parquet('observed_hourly/*/*.parquet', hive_partitioning = false);

-- Every hourly forecast beside what the river then did.
create or replace view hourly_scored as
select f.*, o.level_m, abs(f.p50 - o.level_m) as error_m, o.level_m between f.p05 and f.p95 as in_90
from forecast_hourly f join observed_hourly o on o.gauge_id = f.gauge_id and o.time = f.valid;
