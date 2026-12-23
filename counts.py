"""Make the traffic counts files and attach them to this repository's release.

The counts are the Highway Performance Monitoring System's (HPMS): the yearly
traffic counts every state reports to the Federal Highway Administration,
which the U.S. Department of Transportation serves from a query service.
This asks that service for every road section that has a count and writes
one file a state, and an index of them:

    <the service's address>/states/<state's two-digit number>.parquet
    <the service's address>/states/index.json

named, like every file here, by that address with each `/` written `__`. A
state's file holds one row a counted section: where it is (a line, in
longitude and latitude), the state's route and mileposts, the kind of road,
and the daily counts (all vehicles, single-unit trucks, combination trucks)
with the date of the count. The index gives each state's rows and extent, so
that a reader can tell which states' files a place needs.

The service is asked in stretches of its own row numbers, a few at a time.
That is the one way it answers quickly and for every state: asked state by
state, it fails for the largest ones.

The workflow "Publish the copy" runs this after publish.py. Where the release
already holds the counts, nothing is done unless --again is given. On a
computer:

    python counts.py --no-upload                 make the files only
    python counts.py --no-upload --rows 1-200000 a first stretch, to try it

Needs Python 3.9 or later and pyarrow.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import struct
import sys
import time
import urllib.parse
import urllib.request
from array import array
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

from publish import AGENT, BROKEN, GitHub, publish, say, sha256

HERE = Path(__file__).resolve().parent
SERVICE = "https://services.arcgis.com/xOi1kZaI0eWDREZv/arcgis/rest/services/HPMS_National_Current/FeatureServer/0"
COUNTED = "AADT>0"                  # the sections kept: those with a daily count
LIST = "MANIFEST.counts.csv"
MADE_HERE = "made from the query service at that address"
STRETCH = 2000                      # row numbers asked for at once: never more rows than the service gives in one answer
TRIES = 8
GROUP = 50_000                      # rows written to a file at a time

# What is kept of a section, under the service's own names (written in small
# letters in the files), and how each is stored.
WHOLE, SMALL, DECIMAL, TEXT = "int32", "int16", "float64", "string"
KEPT = {
    "DATA_YEAR": SMALL, "STATE_ID": SMALL, "COUNTY_ID": SMALL, "ROUTE_ID": TEXT, "BEGIN_POINT": DECIMAL,
    "END_POINT": DECIMAL, "F_SYSTEM": SMALL, "FACILITY_TYPE": SMALL, "NHS": SMALL, "URBAN_ID": WHOLE,
    "RouteNumber": WHOLE, "RouteName": TEXT, "RouteSigning": SMALL, "RouteQualifier": SMALL, "THROUGH_LANES": SMALL,
    "SPEED_LIMIT": SMALL, "ACCESS_CONTROL": SMALL, "AADT": WHOLE, "AADT_VD": TEXT, "AADT_SINGLE_UNIT": WHOLE,
    "AADT_COMBINATION": WHOLE, "K_FACTOR": SMALL, "DIR_FACTOR": SMALL,
}


def name_here(address: str) -> str:
    """An address as the one file name this repository keeps it under."""
    return address.split("://", 1)[-1].split("?", 1)[0].strip("/").replace("/", "__")


def state_file(state: int) -> str:
    return name_here(f"{SERVICE}/states/{state:02d}.parquet")


INDEX = name_here(f"{SERVICE}/states/index.json")


def ask(path: str = "", **question) -> dict:
    """One question to the service, asked again where it fails. The service
    says its failures inside an ordinary answer, so those are read too."""
    url = f"{SERVICE}{path}?{urllib.parse.urlencode({**question, 'f': question.get('f', 'json')})}"
    problem = ""
    for attempt in range(1, TRIES + 1):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": AGENT})
            with urllib.request.urlopen(request, timeout=120) as answer:
                said = json.loads(answer.read())
            if "error" not in said:
                return said
            problem = json.dumps(said["error"])[:200]
        except (*BROKEN, ValueError) as e:
            problem = f"{type(e).__name__} {e}"
        if attempt < TRIES:
            time.sleep(min(5 * 2 ** (attempt - 1), 90))
    raise RuntimeError(f"the count service kept failing on {urllib.parse.unquote(url)[:300]}: {problem}")


def stretch(rows: tuple[int, int]) -> list[dict]:
    """The counted sections whose row numbers are `rows` (first, last)."""
    said = ask("/query", where=f"OBJECTID>={rows[0]} AND OBJECTID<={rows[1]} AND {COUNTED}",
               outFields=",".join(KEPT), outSR=4326, geometryPrecision=6, f="geojson")
    if said.get("exceededTransferLimit") or said.get("properties", {}).get("exceededTransferLimit"):
        raise RuntimeError(f"the service cut its answer for rows {rows} short: it gives fewer rows at once than expected")
    return said.get("features", [])


def as_bytes(shape: dict | None, extent: list[float]) -> bytes | None:
    """A line (or several) as the well-known binary a geographic file keeps,
    widening `extent` (west, south, east, north) to hold it."""
    if not shape or not shape.get("coordinates"):
        return None
    if shape["type"] not in ("LineString", "MultiLineString"):
        raise ValueError(f"a section came as a {shape['type']}, not a line")
    lines = [shape["coordinates"]] if shape["type"] == "LineString" else shape["coordinates"]
    parts = []
    for line in lines:
        flat = array("d", [number for point in line for number in point[:2]])
        extent[0], extent[2] = min(extent[0], *flat[0::2]), max(extent[2], *flat[0::2])
        extent[1], extent[3] = min(extent[1], *flat[1::2]), max(extent[3], *flat[1::2])
        if sys.byteorder == "big":
            flat.byteswap()
        parts.append(struct.pack("<BII", 1, 2, len(line)) + flat.tobytes())
    return parts[0] if shape["type"] == "LineString" else struct.pack("<BII", 1, 5, len(parts)) + b"".join(parts)


class StateFile:
    """One state's file as it is written, some rows at a time."""

    def __init__(self, folder: Path, state: int):
        import pyarrow as pa
        import pyarrow.parquet as pq

        self.path = folder / state_file(state)
        self.rows, self.years, self.extent = 0, set(), [180.0, 90.0, -180.0, -90.0]
        kinds = {WHOLE: pa.int32(), SMALL: pa.int16(), DECIMAL: pa.float64(), TEXT: pa.string()}
        # (a geographic file says which column holds the shapes and how; with no
        # more said, the shapes are in longitude and latitude)
        about = {"version": "1.0.0", "primary_column": "geometry",
                 "columns": {"geometry": {"encoding": "WKB", "geometry_types": []}}}
        self.schema = pa.schema([*((name.lower(), kinds[kind]) for name, kind in KEPT.items()), ("geometry", pa.binary())],
                                metadata={"geo": json.dumps(about)})
        self.writer = pq.ParquetWriter(self.path, self.schema, compression="zstd", compression_level=9)
        self.waiting: dict[str, list] = {name: [] for name in self.schema.names}

    def take(self, section: dict) -> None:
        said = section["properties"]
        for name, kind in KEPT.items():
            value = said.get(name)
            if value is not None and kind in (WHOLE, SMALL):
                value = int(value)
            self.waiting[name.lower()].append(value)
        self.waiting["geometry"].append(as_bytes(section.get("geometry"), self.extent))
        self.years.add(said.get("DATA_YEAR"))
        self.rows += 1
        if len(self.waiting["geometry"]) >= GROUP:
            self.write()

    def write(self) -> None:
        import pyarrow as pa

        if self.waiting["geometry"]:
            self.writer.write_table(pa.table(self.waiting, schema=self.schema))
            self.waiting = {name: [] for name in self.schema.names}

    def close(self) -> dict:
        self.write()
        self.writer.close()
        return {"file": self.path.name, "rows": self.rows, "extent": [round(edge, 5) for edge in self.extent],
                "data_years": sorted(year for year in self.years if year is not None)}


def make(folder: Path, rows: tuple[int, int] | None, workers: int) -> tuple[dict, dict[str, Path]]:
    """Ask the service for every counted section (of the row numbers `rows`,
    where given) and write the states' files into `folder`. Returns the index
    and the files made, by name."""
    folder.mkdir(parents=True, exist_ok=True)
    layer = ask()
    if layer.get("maxRecordCount", 0) < STRETCH:
        raise RuntimeError(f"the service now gives {layer.get('maxRecordCount')} rows at once; STRETCH has to come down to that")
    last = ask("/query", where="1=1", outFields="OBJECTID", orderByFields="OBJECTID DESC", resultRecordCount=1,
               returnGeometry="false")["features"][0]["attributes"]["OBJECTID"]
    first, last = (max(rows[0], 1), min(rows[1], last)) if rows else (1, last)
    stretches = [(a, min(a + STRETCH - 1, last)) for a in range(first, last + 1, STRETCH)]
    say(f"[counts] {layer.get('name')}: row numbers {first:,} to {last:,}, asked in {len(stretches):,} stretches, {workers} at a time")

    states: dict[int, StateFile] = {}
    started, kept = time.time(), 0
    with ThreadPoolExecutor(workers) as pool:
        for at in range(0, len(stretches), 250):
            for sections in pool.map(stretch, stretches[at:at + 250]):       # in the order of the row numbers
                for section in sections:
                    state = int(section["properties"].get("STATE_ID") or 0)      # (00: a section the service gives no state for)
                    if state not in states:
                        states[state] = StateFile(folder, state)
                    states[state].take(section)
                kept += len(sections)
            done = min(at + 250, len(stretches))
            say(f"[counts] {done:,} of {len(stretches):,} stretches, {kept:,} counted sections, {len(states)} states, "
                f"{time.time() - started:.0f} s")

    changed = (layer.get("editingInfo") or {}).get("dataLastEditDate")
    index = {"made": date.today().isoformat(), "source": SERVICE, "layer": layer.get("name"),
             "source_last_changed": changed and datetime.fromtimestamp(changed / 1000, timezone.utc).strftime("%Y-%m-%d"),
             "sections_kept": COUNTED, "columns": [*(name.lower() for name in KEPT), "geometry"],
             "rows": kept, "states": {f"{state:02d}": states[state].close() for state in sorted(states)}}
    if rows is None:        # the whole service was asked: its own count of counted sections should be what was written
        try:
            index["rows_the_service_counts"] = said = ask("/query", where=COUNTED, returnCountOnly="true")["count"]
        except RuntimeError as e:
            said = kept
            say(f"[counts] the service would not say how many counted sections it has ({e}); not compared")
        if abs(said - kept) > 0.001 * max(said, 1):
            raise RuntimeError(f"{kept:,} counted sections were written, and the service says it has {said:,}: run it again")
        if said != kept:    # (a few apart: the service's data was touched while it was read)
            say(f"[counts] WARNING: {kept:,} counted sections were written, and the service says it has {said:,}")
    files = {entry["file"]: folder / entry["file"] for entry in index["states"].values()}
    for entry in index["states"].values():
        entry["bytes"], entry["sha256"] = files[entry["file"]].stat().st_size, sha256(files[entry["file"]])
    (folder / INDEX).write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8")
    files[INDEX] = folder / INDEX
    with open(folder / LIST, "w", newline="", encoding="utf-8") as f:
        listed = csv.DictWriter(f, fieldnames=["file", "bytes", "sha256", "published_at", "how", "listed"])
        listed.writeheader()
        listed.writerows({"file": name, "bytes": file.stat().st_size, "sha256": sha256(file), "published_at": SERVICE,
                          "how": MADE_HERE, "listed": index["made"]} for name, file in sorted(files.items()))
    files[LIST] = folder / LIST
    say(f"[counts] {kept:,} counted sections of {len(states)} states in {time.time() - started:.0f} s, "
        f"{sum(file.stat().st_size for file in files.values()) / 1e9:.2f} GB in {len(files)} files")
    return index, files


def main() -> None:
    parser = argparse.ArgumentParser(description="Make the traffic counts files and attach them to the release.")
    parser.add_argument("--tag", default="acs2022", help="the release the files are attached to")
    parser.add_argument("--folder", type=Path, default=HERE / "counts", help="where the files are made")
    parser.add_argument("--no-upload", action="store_true", help="make the files only")
    parser.add_argument("--again", action="store_true", help="make them even if the release already holds them")
    parser.add_argument("--rows", help="only these row numbers of the service, as first-last (to try it)")
    parser.add_argument("--workers", type=int, default=4, help="stretches asked for at a time")
    asked = parser.parse_args()
    rows = tuple(int(n) for n in asked.rows.split("-")) if asked.rows else None

    hub = None
    if not asked.no_upload:
        if rows:
            sys.exit("A part of the counts is not attached: give --no-upload with --rows.")
        repo, token = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if not repo or not token:
            sys.exit("To attach the files, set GITHUB_REPOSITORY (owner/name) and GH_TOKEN (a token that may write to it).")
        hub = GitHub(repo, token)
        if not asked.again and INDEX in hub.files(hub.release(asked.tag)):
            say(f"[counts] the release {asked.tag} already holds the traffic counts; nothing done (--again makes them anew)")
            return
    _, files = make(asked.folder, rows, asked.workers)
    if hub is not None:
        want = {name: (file, file.stat().st_size, sha256(file)) for name, file in files.items()}
        address = publish(hub, asked.tag, want, others=True)
        say(f"[counts] the traffic counts are on the release {asked.tag}, served from {address}/<file name>")


if __name__ == "__main__":
    main()
