"""Write tables.json, the lake's columns as Athena types:  python -m aws.tables LAKE > aws/tables.json"""
import json
import sys
from pathlib import Path

import pyarrow.parquet as pq

TYPES = {"int64": "bigint", "int16": "smallint", "float": "float", "double": "double", "bool": "boolean", "string": "string", "date32[day]": "date"}


def tables(lake: Path) -> dict:
    out = {}
    for p in sorted(lake.iterdir()):
        dated = p.is_dir()
        files = sorted(p.glob("date=*/*.parquet")) if dated else [p] if p.suffix == ".parquet" else []
        if files:
            cols = [{"name": f.name, "type": "timestamp" if str(f.type).startswith("timestamp") else TYPES[str(f.type)]} for f in pq.read_schema(files[-1])]
            out[p.stem] = {"dated": dated, "columns": cols}
    return out


if __name__ == "__main__":
    print(json.dumps(tables(Path(sys.argv[1])), indent=1))
