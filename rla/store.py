"""Forecast issues on disk. Each issue is one immutable SQLite file, renamed into place, so readers need no locks.

  current.json              the newest issue of each kind
  hourly/20261230T16.sqlite
  daily/2026-12-29.sqlite
  catalogue.json            gauges and accuracy, from the daily issue
  site/<release>/v1/hourly  the website's own files; site/current links to the newest
"""
import json
import os
import re
import shutil
import sqlite3
import time
import zlib
from functools import lru_cache
from pathlib import Path

ISSUE = {"hourly": re.compile(r"\d{8}T\d{2}"), "daily": re.compile(r"\d{4}-\d{2}-\d{2}")}


def pack(value) -> bytes:
    return zlib.compress(json.dumps(value, separators=(",", ":")).encode(), 9)


def unpack(blob: bytes):
    return json.loads(zlib.decompress(blob))


def replace_text(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


class Store:
    def __init__(self, root):
        self.root = Path(root)

    def path(self, kind: str, issue: str) -> Path:
        if not ISSUE[kind].fullmatch(issue):
            raise ValueError(f"not a {kind} issue: {issue!r}")
        return self.root / kind / f"{issue}.sqlite"

    def write_issue(self, kind: str, issue: str, gauges: dict, summary: dict) -> None:
        final = self.path(kind, issue)
        final.parent.mkdir(parents=True, exist_ok=True)
        tmp = final.with_suffix(".tmp")
        tmp.unlink(missing_ok=True)
        db = sqlite3.connect(tmp)
        try:
            db.execute("create table gauge (id integer primary key, body blob not null)")
            db.execute("create table summary (body blob not null)")
            db.executemany("insert into gauge values (?, ?)", ((int(i), pack(g)) for i, g in gauges.items()))
            db.execute("insert into summary values (?)", (pack(summary),))
            db.commit()
        finally:
            db.close()
        os.replace(tmp, final)
        self._point(kind)

    def _point(self, kind: str) -> None:
        current = self.current()
        issues = self.issues(kind)
        if issues and current.get(kind) != issues[0]:
            replace_text(self.root / "current.json", json.dumps({**current, kind: issues[0]}))

    def current(self) -> dict:
        try:
            return json.loads((self.root / "current.json").read_text())
        except FileNotFoundError:
            return {}

    def issues(self, kind: str) -> list[str]:
        """Newest first."""
        names = (p.stem for p in (self.root / kind).glob("*.sqlite"))
        return sorted((n for n in names if ISSUE[kind].fullmatch(n)), reverse=True)

    def _one(self, kind: str, issue: str, sql: str, args=()):
        path = self.path(kind, issue)
        if not path.exists():
            return None
        db = sqlite3.connect(f"file:{path}?immutable=1", uri=True)
        try:
            row = db.execute(sql, args).fetchone()
        finally:
            db.close()
        return unpack(row[0]) if row else None

    def gauge(self, kind: str, issue: str, gauge_id: int):
        return self._one(kind, issue, "select body from gauge where id = ?", (gauge_id,))

    def summary(self, kind: str, issue: str):
        path = self.path(kind, issue)
        return self._summary(kind, issue, path.stat().st_mtime_ns) if path.exists() else None

    @lru_cache(maxsize=4)
    def _summary(self, kind: str, issue: str, _mtime: int):
        return self._one(kind, issue, "select body from summary")

    def write_catalogue(self, catalogue: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        replace_text(self.root / "catalogue.json", json.dumps(catalogue, separators=(",", ":")))

    def catalogue(self) -> dict:
        return json.loads((self.root / "catalogue.json").read_text())

    def write_site(self, release: str, hourly_dir: Path) -> None:
        site = self.root / "site"
        final = site / release
        tmp = site / f".{release}.tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(hourly_dir, tmp / "v1" / "hourly")
        # Files for the website that no forecast run makes, such as the nightly accuracy record.
        if (self.root / "extra").is_dir():
            shutil.copytree(self.root / "extra", tmp / "v1", dirs_exist_ok=True)
        link = site / ".current.tmp"
        link.unlink(missing_ok=True)
        old = os.readlink(site / "current") if (site / "current").is_symlink() else None
        if final.exists():
            # A rerun of the served release: serve the fresh copy under a new name instead of emptying the live one.
            final = site / f"{release}-{time.time_ns()}"
        os.rename(tmp, final)
        link.symlink_to(final.name)
        os.replace(link, site / "current")
        for d in site.iterdir():
            if d.is_dir() and not d.is_symlink() and d.name not in (final.name, old):
                shutil.rmtree(d)

    def prune(self, kind: str, keep: int) -> int:
        gone = self.issues(kind)[keep:]
        for issue in gone:
            self.path(kind, issue).unlink()
        return len(gone)
