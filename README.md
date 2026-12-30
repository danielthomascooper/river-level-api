# River Level API and data warehouse

River level forecasts for 1,957 gauges in England and Wales, up to 72 hours ahead: served by a free public API, and kept as issued in a small data lake and warehouse, so they can be scored against what the rivers did.

[![test](https://github.com/danielthomascooper/river-level-api/actions/workflows/test.yml/badge.svg)](https://github.com/danielthomascooper/river-level-api/actions/workflows/test.yml) · **[api.habrt.com](https://api.habrt.com)** · [tables and lineage](https://danielthomascooper.github.io/river-level-api/) · website: [flood.habrt.com](https://flood.habrt.com)

```bash
curl "https://api.habrt.com/v1/gauges?q=thames+reading"
curl "https://api.habrt.com/v1/gauges/10860863606/forecast"
```

This is a hobby project, not a flood warning service. Official warnings are on [GOV.UK](https://check-for-flooding.service.gov.uk). The forecasting model is separate and not published.

## How it fits together

```mermaid
flowchart LR
  src[River readings and<br>rain forecasts] --> model[Forecast model<br>4 hourly runs and<br>1 daily run a day]
  model --> ingest[rla.ingest]
  ingest --> store[(One read-only SQLite<br>file per run)]
  store --> api[rla.app<br>FastAPI] --> caddy[Caddy<br>HTTPS] --> users[API users]
  ingest --> files[Website files] --> caddy --> site[flood.habrt.com]
  store -- nightly copy --> build[lake.build] --> lake[(Parquet, by date)] --> dbt[dbt on DuckDB<br>tested tables]
  warn[Official flood<br>messages since 2006] --> lake
```

## Design choices

- **One immutable file per run.** Each is written whole and renamed into place, so requests need no locks and never see half a forecast. Dropping old history is deleting a file.
- **The website doesn't depend on the API process.** Caddy serves its files from disk, so a crash or a rate limit can't reach it.
- **Least privilege.** The API runs as a throwaway user with nothing writable, no home folders and no outbound network.
- **Layered limits.** Each address has a minute and a day allowance, bulk requests cost more, and a cap on everyone together leaves room for the forecast jobs on the same two-core server.
- **Files and DuckDB instead of a warehouse server.** A run is about 1 MB of Parquet, so one machine answers any question over it in seconds. Many concurrent analysts, or data too big for one machine, would change that.
- **Reruns are safe.** A finished run is never rewritten, and river levels can gain or correct readings but never lose them. Each load reports missing runs.

## The lake

| Table | One row per | Main columns |
|---|---|---|
| `forecast_hourly` | run, gauge, hour ahead | `issued`, `gauge_id`, `lead_h`, `valid`, `p05` `p25` `p50` `p75` `p95` |
| `issue_hourly` | run, gauge | `held`, `held_reason`, `level_now_m`, `threshold_*_m`, `chance_<band>_<hours>h`, `highest_<hours>h_*` |
| `forecast_daily` | day issued, gauge, day ahead | `lead_days`, `day`, `p05` to `p99`, `chance_<band>` |
| `observed_hourly` | gauge, hour | `time`, `level_m` |
| `gauges` | gauge | `name`, `river`, `lat`, `lon`, `raised_m`, `high_m`, `very_high_m`, `record_m` |

Levels are metres on each gauge's own scale and times are UTC. A day in `forecast_daily` runs 09:00 to 09:00. A null chance means the river was already at that height, or the gauge's chances aren't dependable enough to give.

## The warehouse

`warehouse/` is a [dbt](https://www.getdbt.com) project that turns the lake into tested tables. [Browse the tables and their lineage](https://danielthomascooper.github.io/river-level-api/).

| Table | What it answers |
|---|---|
| `fct_forecast_scored` | What did we say 1 to 72 hours ahead, and what happened? Updated incrementally, because a forecast is only scored as its hours come to pass |
| `fct_high_crossing` | Each time a river reached High: did we say so, and how early? |
| `fct_flood_message` | Official flood messages since 2006, cleaned of the archive's many spellings and its duplicates, in UTC |
| `accuracy_by_lead` | Forecast error by hours ahead and river state |
| `issue_quality` | Was any run late, missing or thin? |
| `dim_gauge`, `dim_warning_area` | Gauges and official warning areas |

```sql
select lead_h, round(100 * avg(error_m), 1) as error_cm, round(100 * avg(in_90_range::int)) as in_range_pct
from fct_forecast_scored
group by lead_h order by lead_h;
```

Checks run on every build: one row per forecast hour, ranges in order, chances that make sense against each other, every key matched, and no missing runs. GitHub runs them all on made-up data at each push.

## On AWS

`aws/` describes a cloud copy of the lake in Terraform: a private S3 bucket, Glue tables that find each new day by its path, an Athena workgroup that stops any query reading over 1 GB, a budget alert created before anything else, and an upload user that can only add lake files. It is deployed in London and validated on each push. Row counts and accuracy figures from Athena match the home copy.

```bash
cd aws && terraform init && terraform apply -var alert_email=you@example.com
./upload.sh LAKE "$(terraform output -raw bucket)"
```

## Known gaps

Hourly runs start on 19 December 2026, and those before 30 December 16:00 were rebuilt from the saved model output. Daily issues from 10 October to 15 November 2026 are missing.

## Run it

Needs Python 3.12 or later. The [website's repository](https://github.com/danielthomascooper/river-level-outlook) holds a day of sample data.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest
.venv/bin/python -m rla.ingest --root data daily ../river-level-outlook/public/data/v1
RLA_DATA=data .venv/bin/python -m uvicorn --factory rla.app:from_env
```

To try the warehouse on made-up data:

```bash
.venv/bin/pip install -r warehouse/requirements.txt
.venv/bin/python -m warehouse.sample sample
cd warehouse && LAKE=../sample DBT_PROFILES_DIR=. ../.venv/bin/dbt build
```

`deploy/install.sh` sets up an Ubuntu 26.04 server once, as root. After that `deploy/push.sh user@host` ships the committed code without root.

## Licence

The code is under the [MIT licence](LICENSE).

The forecasts are under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/): credit River Level Outlook (flood.habrt.com). They are made from open data by the Environment Agency, Natural Resources Wales, the Met Office, NOAA and others, [listed on the website](https://flood.habrt.com/about).

Heights at gauges marked provisional are derived from daily river levels published by [RiverLevels.uk](https://riverlevels.uk), under [CC BY-SA 2.0 UK](https://creativecommons.org/licenses/by-sa/2.0/uk/).
