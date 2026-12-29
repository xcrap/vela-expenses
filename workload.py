"""Generate shared SQL constants, fixtures and an independent import oracle."""
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess

APP = Path(__file__).resolve().parent


def prepare(work):
    # Compile the actual SQL expressions once, outside the app build measurements.
    src = work / "expenses"
    src.mkdir()
    shutil.copyfile(APP / "queries.vel", src / "queries.vel")
    helper = src / "export.vel"
    names = ("schema", "probe", "upsert", "upsert_binary", "totals")
    helper.write_text("import queries\nfn main() {\n    print(queries.schema())\n"
                      "    print(queries.probe())\n    print(queries.upsert(false))\n"
                      "    print(queries.upsert(true))\n    print(queries.totals())\n}\n")
    lines = subprocess.check_output([APP.parents[1] / "vela", "run", helper], text=True).splitlines()
    if len(lines) != len(names):
        raise ValueError(f"expected {len(names)} single-line SQL statements")
    for pattern in ("main.*", "Cargo.*"):
        for path in APP.glob(pattern):
            shutil.copyfile(path, src / path.name)
    shutil.copyfile(APP.parent / "input.php", work / "input.php")
    shutil.copyfile(APP.parent / "input.h", work / "input.h")
    (src / "blood").mkdir()
    for path in (APP / "blood").glob("*.blood"):
        shutil.copyfile(path, src / "blood" / path.name)
    entries = [(name, json.dumps(sql)) for name, sql in zip(names, lines)]
    (src / "queries.h").write_text("".join(
        f"static const char {key.upper()}[] = {value};\n" for key, value in entries))
    (src / "queries.rs").write_text("".join(
        f"const {key.upper()}: &CStr = c{value};\n" for key, value in entries))
    (src / "queries.php").write_text("<?php\n" + "".join(
        f"const {key.upper()} = {value};\n" for key, value in entries))
    (src / "blood" / "queries.blood").write_text("namespace expenses\n" + "".join(
        f"fn {key}() -> std.ffi.CStr {{ c{value} }}\n" for key, value in entries))


def receipt(i):
    return {"id": f"trip-{i}", "merchant": f"Café {i % 53}", "category": f"Group {i % 7}",
            "date": f"2026-07-{i % 31 + 1:02d}", "cents": 1 + (i * 919) % 17_000}


def fixture():
    return json.dumps([receipt(i) for i in range(2_503)], ensure_ascii=False).encode()


def edges():
    sample = receipt(0)
    good = [[], [sample, dict(sample, cents=550)], [dict(sample, merchant="O'Brien & <Co>")],
            [sample, receipt(1), dict(sample, merchant='Café "A"', cents=12)]]
    bad = [{}, [False], [sample, dict(receipt(1), cents=-1)], [dict(sample, cents="5")],
           [dict(sample, date="2026-02-31")], [sample, json.dumps(receipt(1))],
           [sample, dict(sample, cents=True)], [dict(sample, cents=3.0)]]
    return [json.dumps(g).encode() for g in good], [b"[", *(json.dumps(b).encode() for b in bad)]


def rows(data):
    records = {row["id"]: row for row in json.loads(data)}
    return [(key, r["date"], r["merchant"], r["category"], r["cents"])
            for key, r in sorted(records.items())]


def reference(data):
    records = rows(data)
    costs = [r[4] for r in records]
    summary = [{"entries": len(records), "categories": len({r[3] for r in records}),
                "total_cents": sum(costs), "largest_cents": max(costs, default=0)}]
    return (json.dumps(summary, separators=(",", ":")) + "\n").encode()


def verify(path, expected):
    if not path.is_file():
        raise ValueError("successful import did not create its database")
    with sqlite3.connect(path) as con:
        actual = con.execute("SELECT id,day,merchant,category,cents FROM expenses ORDER BY id").fetchall()
    con.close()
    if actual != expected:
        raise ValueError("persisted expense rows differ from the input")
