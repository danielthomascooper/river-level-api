# River Level API

A free, read-only API for the river level forecasts on [flood.habrt.com](https://flood.habrt.com): 1,957 gauges in England and Wales, up to 72 hours ahead.

```bash
curl "https://api.habrt.com/v1/gauges?q=thames+reading"
curl "https://api.habrt.com/v1/gauges/10860863606/forecast"
```

The front page of the running API documents every endpoint and lets you try them.

These are a hobby project's forecasts, not a flood warning service. Official warnings are on [GOV.UK](https://check-for-flooding.service.gov.uk).

## How it works

- The forecast job writes JSON files; `rla.ingest` loads each run into its own SQLite file and renames it into place. Files never change after that, so requests need no locks and never see half a forecast.
- `rla.app` (FastAPI) answers from those files. It runs with no write access, no home folders and no outbound network.
- Caddy handles HTTPS. It also serves the website's own files under `/site` straight from disk, so the website doesn't depend on the API process.
- Each address gets 60 requests a minute and 5,000 a day, bulk requests count as 5, and there is a cap on everyone together.

## Run it

Needs Python 3.12 or later. The website's repository holds a day of sample data.

```bash
python3 -m venv .venv && .venv/bin/pip install "fastapi" "uvicorn" httpx pytest
.venv/bin/python -m pytest
.venv/bin/python -m rla.ingest --root data daily ../river-level-outlook/public/data/v1
RLA_DATA=data .venv/bin/python -m uvicorn --factory rla.app:from_env
```

## Deploy

`deploy/install.sh` sets up an Ubuntu 26.04 server once, as root. After that `deploy/push.sh user@host` ships the committed code without root.
