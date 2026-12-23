"""Fetch every file listed in MANIFEST.csv, check it, and attach it to this
repository's release.

A file listed "as published" is fetched from the address it was published at.
A table made from the Census Data API is taken from the tables/ folder here.
Every file is checked against its listed size and SHA-256 checksum, and nothing
is attached unless all of them pass. A file the release already holds as listed
is neither fetched nor attached again, so a run that stopped can simply be run
again, and a run after a few files were added to the list is short.

The "Publish the copy" workflow runs this (Actions tab, Run workflow). To run
it on a computer instead:

    python publish.py --no-upload       fetch and check only; needs no token

    GITHUB_REPOSITORY=<owner>/<name> GH_TOKEN=<a token that may write to it> python publish.py

Needs Python 3.9 or later and nothing else.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import http.client
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "MANIFEST.csv"
TABLES = HERE / "tables"
AS_PUBLISHED = "as published"       # how MANIFEST.csv marks a publisher's own file
AGENT = "tdm-data-publish"
BROKEN = (OSError, http.client.HTTPException)      # what the web raises: refusals, time-outs, answers cut short
TRIES = 5
LONGEST_WAIT = 20 * 60              # the longest a rate limit is waited out, in seconds
NOTES = ("Copies of U.S. Census Bureau files for building travel-model regions. The README says what they are "
         "and how they are named. MANIFEST.csv lists each with its size and SHA-256 checksum.")


def say(text: str) -> None:
    print(text, flush=True)


def sha256(file: Path) -> str:
    seen = hashlib.sha256()
    with open(file, "rb") as f:
        for piece in iter(lambda: f.read(1 << 20), b""):
            seen.update(piece)
    return seen.hexdigest()


def as_listed(file: Path, row: dict) -> bool:
    return file.exists() and file.stat().st_size == int(row["bytes"]) and sha256(file) == row["sha256"]


def download(url: str, dest: Path) -> None:
    part = dest.with_name(dest.name + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(request, timeout=300) as answer, open(part, "wb") as f:
        shutil.copyfileobj(answer, f, 1 << 20)
    part.replace(dest)


def gather(rows: list[dict], folder: Path) -> list[str]:
    """Every listed file into `folder`. Returns the names of those that could
    not be had, or are not as listed."""
    folder.mkdir(parents=True, exist_ok=True)
    wrong: list[str] = []
    for n, row in enumerate(rows, start=1):
        dest = folder / row["file"]
        if not as_listed(dest, row):
            if row["how"] == AS_PUBLISHED:
                for attempt in range(1, TRIES + 1):
                    try:
                        download(row["published_at"], dest)
                        break
                    except BROKEN as e:
                        say(f"  attempt {attempt} of {TRIES} failed for {row['published_at']}: {type(e).__name__} {e}")
                        time.sleep(10 * attempt)
            elif (TABLES / row["file"]).exists():
                shutil.copyfile(TABLES / row["file"], dest)
            if not as_listed(dest, row):
                wrong.append(row["file"])
                say(f"  NOT AS LISTED: {row['file']}")
        if n % 25 == 0 or n == len(rows):
            say(f"[fetch] {n} of {len(rows)} files")
    return wrong


class GitHub:
    """The few calls to GitHub this needs, with waits where GitHub asks for one."""

    def __init__(self, repo: str, token: str):
        self.repo = repo
        self.api = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
        self.headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": AGENT}

    def call(self, method: str, url: str, body: dict | None = None, file: Path | None = None, tries: int = TRIES):
        """One call. Returns (status, the answer read as JSON or None). A 404
        or 422 is the caller's to read; a rate limit is waited out; any other
        refusal is raised at once; a server's error or a broken connection is
        tried again, then raised."""
        problem: Exception | None = None
        for attempt in range(1, tries + 1):
            headers = dict(self.headers)
            data = None
            if body is not None:
                data = json.dumps(body).encode()
                headers["Content-Type"] = "application/json"
            opened = None
            if file is not None:
                opened = data = open(file, "rb")
                headers["Content-Type"] = "application/octet-stream"
                headers["Content-Length"] = str(file.stat().st_size)
            try:
                request = urllib.request.Request(url, data=data, method=method, headers=headers)
                with urllib.request.urlopen(request, timeout=600) as answer:
                    text = answer.read()
                    return answer.status, (json.loads(text) if text else None)
            except urllib.error.HTTPError as e:
                text = e.read()
                if e.code in (404, 422):
                    return e.code, (json.loads(text) if text else None)
                wait = _asked_wait(e) if e.code in (403, 429) else None
                if e.code < 500 and wait is None:       # a plain refusal: trying again would not change it
                    raise RuntimeError(f"GitHub refused {method} {url.split('?')[0]}: {e.code} {text[:300]!r}") from None
                problem = e
                pause = wait if wait is not None else 15 * attempt
                say(f"  GitHub answered {e.code} to {method} {url.split('?')[0]}; waiting {pause:.0f} s")
            except BROKEN as e:
                problem, pause = e, 15 * attempt
                say(f"  {type(e).__name__} on {method} {url.split('?')[0]}: {e}; waiting {pause} s")
            finally:
                if opened is not None:
                    opened.close()
            time.sleep(pause)
            if file is not None:
                raise _Unfinished(str(problem))     # an upload that failed may have left a part: the caller looks
        raise RuntimeError(f"{method} {url} kept failing: {problem}")

    def release(self, tag: str) -> dict:
        status, found = self.call("GET", f"{self.api}/repos/{self.repo}/releases/tags/{urllib.parse.quote(tag)}")
        if status == 200:
            return found
        body = {"tag_name": tag, "name": f"Census files ({tag})", "body": NOTES}
        if os.environ.get("GITHUB_SHA"):
            body["target_commitish"] = os.environ["GITHUB_SHA"]
        status, made = self.call("POST", f"{self.api}/repos/{self.repo}/releases", body=body)
        if status != 201:
            raise RuntimeError(f"the release {tag} could not be made: {status} {made}")
        say(f"[release] made the release {tag}")
        return made

    def files(self, release: dict) -> dict[str, dict]:
        """The files the release holds, by name."""
        held: dict[str, dict] = {}
        page = 1
        while True:
            status, some = self.call("GET", f"{self.api}/repos/{self.repo}/releases/{release['id']}/assets?per_page=100&page={page}")
            if status != 200:
                raise RuntimeError(f"the release's files could not be listed: {status} {some}")
            held.update({one["name"]: one for one in some})
            if len(some) < 100:
                return held
            page += 1

    def remove(self, held: dict) -> None:
        self.call("DELETE", f"{self.api}/repos/{self.repo}/releases/assets/{held['id']}")

    def attach(self, release: dict, file: Path) -> None:
        url = f"{release['upload_url'].split('{')[0]}?name={urllib.parse.quote(file.name)}"
        status, made = self.call("POST", url, file=file)
        if status != 201:
            raise _Unfinished(f"{status} {made}")


class _Unfinished(Exception):
    """An upload did not finish."""


def _asked_wait(e: urllib.error.HTTPError) -> float | None:
    """How long GitHub asks to wait, where a 403 or 429 is a rate limit.
    None where it is a plain refusal, or the wait is too long to sit out."""
    if e.headers.get("Retry-After", "").isdigit():
        wait = float(e.headers["Retry-After"])
    elif e.headers.get("X-RateLimit-Remaining") == "0" and e.headers.get("X-RateLimit-Reset", "").isdigit():
        wait = float(e.headers["X-RateLimit-Reset"]) - time.time() + 5
    else:
        return None
    return max(wait, 1.0) if wait <= LONGEST_WAIT else None


def held_as_listed(held: dict | None, size: int, checksum: str) -> bool:
    return bool(held) and held.get("state") == "uploaded" and held.get("size") == size \
        and held.get("digest") in (None, f"sha256:{checksum}")


def publish(hub: GitHub, tag: str, want: dict[str, tuple[Path, int, str]], pause: float = 1.0, others: bool = False) -> str:
    """Attach to the release `tag` every file of `want` (name -> file, size,
    checksum) that it does not already hold as listed. Files of the release
    that are not in `want` are left alone, and said to be there unless
    `others` says they are expected. Returns the address the files are then
    served from."""
    release = hub.release(tag)
    held = hub.files(release)
    todo = [name for name in sorted(want) if not held_as_listed(held.get(name), *want[name][1:])]
    say(f"[release] {tag} holds {len(want) - len(todo)} of {len(want)} files as listed; {len(todo)} to attach")
    for n, name in enumerate(todo, start=1):
        file, size, checksum = want[name]
        for attempt in range(1, TRIES + 1):
            there = held.get(name) if attempt == 1 else hub.files(release).get(name)
            if held_as_listed(there, size, checksum):
                break                                   # an attempt that seemed to fail had finished
            if there:
                hub.remove(there)                       # an unfinished upload, or another version of the file
            try:
                hub.attach(release, file)
                break
            except _Unfinished as e:
                say(f"  attempt {attempt} of {TRIES} to attach {name} did not finish: {e}")
                time.sleep(20 * attempt)
        else:
            raise RuntimeError(f"{name} could not be attached")
        say(f"[attach] {n} of {len(todo)}: {name} ({size / 1e6:.1f} MB)")
        time.sleep(pause)                               # GitHub asks that files are not attached in a burst
    held = hub.files(release)
    short = [name for name in sorted(want) if not held_as_listed(held.get(name), *want[name][1:])]
    if short:
        raise RuntimeError(f"{len(short)} file(s) are not on the release as listed: {', '.join(short[:10])}")
    other = sorted(set(held) - set(want))
    if other and not others:
        say(f"[release] also there, and not in this list (left alone): {len(other)} files, such as {other[0]}")
    return release["html_url"].replace("/releases/tag/", "/releases/download/")


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch, check and attach the files listed in MANIFEST.csv.")
    parser.add_argument("--tag", default="acs2022", help="the release the files are attached to")
    parser.add_argument("--folder", type=Path, default=HERE / "copy", help="where the files are fetched to")
    parser.add_argument("--no-upload", action="store_true", help="fetch and check only")
    asked = parser.parse_args()

    with open(MANIFEST, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    hub, fetched = None, rows
    if not asked.no_upload:
        repo, token = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if not repo or not token:
            sys.exit("To attach the files, set GITHUB_REPOSITORY (owner/name) and GH_TOKEN (a token that may write to it).")
        hub = GitHub(repo, token)
        # what the release already holds as listed was checked when it was attached: only the rest is fetched
        held = hub.files(hub.release(asked.tag))
        fetched = [row for row in rows if not held_as_listed(held.get(row["file"]), int(row["bytes"]), row["sha256"])]
        say(f"[release] {asked.tag} holds {len(rows) - len(fetched)} of the {len(rows)} listed files as listed; "
            f"{len(fetched)} to fetch and check")
    wrong = gather(fetched, asked.folder) if fetched else []
    if wrong:
        sys.exit(f"{len(wrong)} of {len(fetched)} files could not be had or are not as listed, so nothing was attached: "
                 f"{', '.join(wrong[:10])}")
    say(f"[fetch] all {len(fetched)} files fetched are as listed ({sum(int(row['bytes']) for row in fetched) / 1e9:.2f} GB)")
    if hub is None:
        return

    want = {row["file"]: (asked.folder / row["file"], int(row["bytes"]), row["sha256"]) for row in rows}
    want[MANIFEST.name] = (MANIFEST, MANIFEST.stat().st_size, sha256(MANIFEST))
    address = publish(hub, asked.tag, want)
    say(f"[release] {asked.tag} holds all {len(want)} files as listed. They are served from {address}/<file name>")


if __name__ == "__main__":
    main()
