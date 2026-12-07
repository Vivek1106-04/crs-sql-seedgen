"""LLM seed generation for SQL engine harnesses, steered by coverage feedback.

Each round picks a SQLite feature area, asks the model for standalone SQL
scripts that exercise it, and keeps only the scripts that libFuzzer's merge
reports as adding new coverage. Areas that keep paying off get picked more.
"""
import argparse
import json
import os
import random
import re
import signal
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

FEATURE_AREAS = [
    "window functions with frames, EXCLUDE clauses and FILTER",
    "recursive and materialized common table expressions",
    "JSON functions: json_each, json_tree, json_patch, -> and ->> operators",
    "UPSERT, RETURNING, and conflict resolution clauses",
    "triggers (BEFORE, AFTER, INSTEAD OF) that modify other tables",
    "generated columns, CHECK constraints and STRICT tables",
    "ALTER TABLE rename and drop column with dependent views and triggers",
    "expression indexes, partial indexes and the query planner",
    "foreign keys with ON DELETE/ON UPDATE actions and deferred constraints",
    "date and time functions with modifiers and unusual inputs",
    "printf/format, string functions, collations and unicode edge cases",
    "aggregate functions, GROUP BY, HAVING and DISTINCT on mixed types",
    "compound SELECT (UNION, INTERSECT, EXCEPT) with ORDER BY and LIMIT",
    "type affinity, CAST, integer overflow and floating point edge values",
    "views, subqueries in every clause, correlated subqueries and EXISTS",
    "savepoints, nested transactions and rollback inside triggers",
]

PROMPT = """You write SQL test scripts for SQLite {version_hint}.
Write {count} different scripts that exercise: {area}.

Rules:
- Each script is self-contained: create its own tables and data first.
- 5 to 40 statements each, SQLite dialect only.
- Prefer unusual but valid combinations and edge values: NULLs, empty strings,
  very large or negative integers, mixed types, duplicate keys.
- The database is in memory. No ATTACH of files, no VACUUM INTO, no loops that
  could run longer than a second.
- Do not use debugging pragmas.

Reply with only a JSON object: {{"scripts": ["...", "..."]}}"""

MERGE_RE = re.compile(r"MERGE-OUTER: (\d+) new files with (\d+) new features")
EXPLORE = 0.2
MERGE_TIMEOUT = 600


def parse_scripts(text):
    """Return the list of SQL scripts in a model reply, tolerating code fences."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0]
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    scripts = data.get("scripts") if isinstance(data, dict) else None
    if not isinstance(scripts, list):
        return []
    return [s for s in scripts if isinstance(s, str) and s.strip()]


def parse_merge(output):
    """Return (new_files, new_features) from libFuzzer merge output."""
    match = MERGE_RE.search(output)
    if match is None:
        return 0, 0
    return int(match.group(1)), int(match.group(2))


def pick_area(stats, rng):
    """Pick an area, favouring ones whose scripts added the most new features."""
    if rng.random() < EXPLORE:
        return rng.choice(FEATURE_AREAS)
    weights = []
    for area in FEATURE_AREAS:
        tried, features = stats.get(area, (0, 0))
        # Untried areas get the same optimistic weight as a good area.
        weights.append(1.0 + (features / tried if tried else 10.0))
    return rng.choices(FEATURE_AREAS, weights=weights)[0]


def with_selector(script, rng):
    """Half the time prefix the harness's selector byte, which toggles foreign
    keys and the output row limit in SQLite's ossfuzz.c."""
    # Model output can carry lone surrogates (e.g. "\ud800" in JSON); keep them as raw bytes.
    body = script.encode("utf-8", "surrogatepass")
    if rng.random() < 0.5:
        return bytes([rng.randrange(256)]) + b"\n" + body
    return body


def ask_model(url, key, model, area, count):
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": PROMPT.format(version_hint="3.x", count=count, area=area)}],
        "response_format": {"type": "json_object"},
        "temperature": 1.0,
    }).encode()
    request = urllib.request.Request(url.rstrip("/") + "/chat/completions", data=body, headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(request, timeout=300) as response:
        reply = json.load(response)
    return parse_scripts(reply["choices"][0]["message"]["content"]), reply.get("usage", {})


def merge(harness, corpus, staging):
    """Return (new_files, new_features); a merge that times out counts as no gain."""
    command = [harness, "-merge=1", "-timeout=10", "-rss_limit_mb=2048", "-close_fd_mask=3", str(corpus), str(staging)]
    # The outer merge process runs the inner one as a child, so kill the whole group on timeout.
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          errors="replace", start_new_session=True) as process:
        try:
            output, _ = process.communicate(timeout=MERGE_TIMEOUT)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            return 0, 0
    return parse_merge(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--harness", required=True)
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--log-dir", required=True)
    args = parser.parse_args()

    url = os.environ["OSS_CRS_LLM_API_URL"]
    key = Path(os.environ["OSS_CRS_LLM_API_KEY_FILE"]).read_text().strip()
    model = os.environ.get("SEEDGEN_MODEL", "gemini-flash")
    batch = int(os.environ.get("SEEDGEN_BATCH", "8"))
    corpus = Path(args.corpus)
    log_path = Path(args.log_dir) / "seedgen.jsonl"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    rng = random.Random()
    stats = {}
    backoff = 15

    while True:
        area = pick_area(stats, rng)
        started = time.time()
        try:
            scripts, usage = ask_model(url, key, model, area, batch)
        except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as error:
            # Budget exhaustion and provider outages both land here; keep the
            # process alive so the rest of the ensemble is unaffected.
            with log_path.open("a") as log:
                log.write(json.dumps({"time": started, "area": area, "error": str(error)}) + "\n")
            time.sleep(backoff)
            backoff = min(backoff * 2, 300)
            continue
        backoff = 15

        with tempfile.TemporaryDirectory() as staging:
            for index, script in enumerate(scripts):
                (Path(staging) / f"seed-{index}").write_bytes(with_selector(script, rng))
            new_files, new_features = merge(args.harness, corpus, staging) if scripts else (0, 0)

        tried, features = stats.get(area, (0, 0))
        stats[area] = (tried + len(scripts), features + new_features)
        with log_path.open("a") as log:
            log.write(json.dumps({"time": started, "area": area, "generated": len(scripts), "kept": new_files,
                                  "new_features": new_features, "seconds": round(time.time() - started, 1),
                                  "usage": usage}) + "\n")


if __name__ == "__main__":
    main()
