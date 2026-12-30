---
pretty_name: River level forecasts and outcomes, England and Wales
license: cc-by-sa-4.0
language: [en]
task_categories: [time-series-forecasting]
tags: [hydrology, rivers, flood, probabilistic-forecasting, forecast-verification, united-kingdom]
size_categories: ["{{SIZE}}"]
configs:
  - {config_name: forecast_hourly, data_files: data/forecast_hourly/*.parquet, default: true}
  - {config_name: issue_hourly, data_files: data/issue_hourly/*.parquet}
  - {config_name: forecast_daily, data_files: data/forecast_daily/*.parquet}
  - {config_name: observed_hourly, data_files: data/observed_hourly/*.parquet}
  - {config_name: gauges, data_files: data/gauges/*.parquet}
  - {config_name: provisional_heights, data_files: data/provisional_heights/*.parquet}
---

# River level forecasts and outcomes, England and Wales

Probability forecasts of river level at 1,957 gauges, kept as they were issued, with the levels that followed. Archives of river levels are common; archives of what was forecast beforehand are not, and they are what you need to score a forecast, correct its errors or compare another model with it.

The forecasts come from [River Level Outlook](https://flood.habrt.com), a hobby project. It is not a flood warning service. The newest forecasts are on its [free API](https://api.habrt.com), and the code that builds this dataset is [on GitHub](https://github.com/danielthomascooper/river-level-api). The forecasting model itself is not published.

## Tables

| Table | One row per | Rows |
|---|---|---|
| `forecast_hourly` | run, gauge and hour ahead (1 to 72) | {{N_forecast_hourly}} |
| `issue_hourly` | run and gauge: whether a forecast was given, and chances of reaching each height | {{N_issue_hourly}} |
| `forecast_daily` | day, gauge and day ahead (1 to 3): the day's highest level | {{N_forecast_daily}} |
| `observed_hourly` | gauge and hour: the level measured | {{N_observed_hourly}} |
| `gauges` | gauge: name, river, position, heights, record | {{N_gauges}} |
| `provisional_heights` | gauge whose heights derive from RiverLevels.uk | {{N_provisional_heights}} |

Hourly forecasts: {{RUNS}} runs, {{HOURLY}}, four a day. Daily forecasts: {{DAYS}} days, {{DAILY}}, with none from 10 October to 15 November 2026.

## Columns

- `issued`: the hour, or day, the forecast was made for. `made` is when it was finished, usually about 50 minutes later.
- `p05` to `p99`: the level the river should stay below with that probability, so `p05` to `p95` is a 90% range.
- `level_m` and every height: metres on the gauge's own scale. Levels at two gauges can't be compared directly.
- `day` in `forecast_daily`: runs from 09:00 to 09:00.
- `raised_m`, `high_m`, `very_high_m`: heights the day's highest level passes on about 36, 18 and 4 days a year.
- `chance_high_24h` and similar: chance of reaching that height within that many hours. Null means the river was already there, or the gauge's chances aren't dependable enough to give.
- `held`, `held_reason`: no forecast was given, and why. Held gauges have no rows in `forecast_hourly`.
- `steady_below_m`: set where the level barely moves, so the three heights sit close together and say little.
- `as_published`: false for runs before 30 December 2026 16:00, which were rebuilt from the saved model output with later publishing rules.

Times are UTC.

## Example

```python
import duckdb

duckdb.sql("""
    select f.lead_h, avg(abs(f.p50 - o.level_m)) as error_m
    from 'data/forecast_hourly/*.parquet' f
    join 'data/observed_hourly/*.parquet' o on o.gauge_id = f.gauge_id and o.observed_at = f.valid_at
    group by f.lead_h order by f.lead_h
""")
```

| Hours ahead | Mean error | Median error | Inside the 90% range | Forecasts scored |
|---|---|---|---|---|
{{ACCURACY}}

## Before you use it

- **Most rows are quiet rivers.** Averages over everything flatter any forecast. Score rises and high levels separately.
- **Ranges are too narrow when rivers are high.** At hours when a river turned out to be High or above, the 90% range has held noticeably less often than 90% of the time.
- **Neighbouring rows aren't independent.** One storm covers many gauges and many runs, so there are far fewer separate events than rows. Split by time, not at random.
- **Observed levels are not quality controlled.** They are the live feed, faults included: some gauges show impossible spikes. Hours and whole gauges can be missing.
- **The set of gauges grew.** The first hourly runs cover 313 gauges and the first daily ones 194.
- **The model and its rules change over time.** This is a record of a live system, not one fixed model.

## Licence and credits

The forecasts and this compilation are under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Credit "River Level Outlook (flood.habrt.com)".

`provisional_heights` is under [CC BY-SA 2.0 UK: England & Wales](https://creativecommons.org/licenses/by-sa/2.0/uk/). It is derived from historical daily river levels published by [RiverLevels.uk](https://riverlevels.uk), with spikes and implausible values removed.

- Contains Environment Agency information © Environment Agency and database right, under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). This uses Environment Agency flood and river level data from the real-time data API (Beta).
- Contains Natural Resources Wales information © Natural Resources Wales and Database Right. All rights reserved. Open Government Licence v3.0.
- Rainfall forecasts used by the model: Met Office UK 2 km model, British Crown copyright, the Met Office, CC BY-SA 4.0; NOAA Global Ensemble Forecast System.
- Model training and gauge names: CAMELS-GB (UK Centre for Ecology & Hydrology) and HadUK-Grid (Met Office), Open Government Licence.
