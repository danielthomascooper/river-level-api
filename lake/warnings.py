"""Official flood messages and the gauges on each area's rivers, as lake tables.

  python -m lake.warnings --messages hfw.parquet --areas areas.json --lake DIR

`hfw.parquet` is the Environment Agency's Historic Flood Warnings; its times are UK clock time.
"""
import argparse
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from .build import write

LINKS = pa.schema([("area_code", pa.string()), ("gauge_id", pa.int64())])
MESSAGES = pa.schema([("sent_uk", pa.timestamp("s")), ("region", pa.string()), ("area_code", pa.string()),
                      ("area_name", pa.string()), ("type", pa.string())])


def messages(src: Path) -> list[dict]:
    names = dict(zip(("DATE", "AREA", "CODE", "WARNING / ALERT AREA NAME", "TYPE"), MESSAGES.names))
    return [{names[k]: v for k, v in r.items()} for r in pq.read_table(src, columns=list(names)).to_pylist()]


def links(src: Path) -> list[dict]:
    d = json.loads(src.read_text())
    return [{"area_code": code, "gauge_id": d["gauges"][i]} for code, at in sorted(d["areas"].items()) for i in at]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("messages", "areas", "lake"):
        ap.add_argument(f"--{name}", required=True, type=Path)
    a = ap.parse_args()
    m, l = messages(a.messages), links(a.areas)
    write(a.lake / "flood_messages.parquet", m, MESSAGES)
    write(a.lake / "gauge_warning_areas.parquet", l, LINKS)
    print(f"lake: {len(m)} flood messages, {len(l)} gauge links")


if __name__ == "__main__":
    main()
