# Local expense tracker

## Workspace checkout

This repository is pinned at `apps/vela-expenses` in the [Vela workspace](https://github.com/xcrap/vela). Build and test from the workspace root so the compiler and shared fixtures match.

```sh
git clone --recurse-submodules https://github.com/xcrap/vela.git
cd vela
git -C apps/vela-expenses switch -c my-change
```

For an existing workspace, run `git submodule update --init --recursive` before starting work. Commit changes inside this repository first, then update the workspace pin when the integration tests pass.

Import euro purchases from JSON, keep them in SQLite and review spending in an offline HTML report. The [Vela source](main.vel) uses the JSON, SQLite, UI and HTTP modules.

Run these commands from the repository root. The first build creates a standalone Apple Silicon executable.

```sh
mkdir -p .build
./vela build apps/vela-expenses/main.vel -o .build/expenses
.build/expenses import .build/trip.sqlite apps/vela-expenses/sample.json
.build/expenses summary .build/trip.sqlite
.build/expenses html .build/trip.sqlite > .build/trip.html
.build/expenses serve .build/trip.sqlite
```

Open [the local report](http://127.0.0.1:8081/). Stop the preview with Ctrl+C. The loopback server serves a snapshot to any local client. Restart after importing more purchases. Use the HTML export alone to avoid opening a port. The report contains merchant names and amounts, so keep it private.

## Data

Use a JSON array with one object per purchase, as in the [sample](sample.json).

```json
[
  {"id":"trip-04","date":"2026-07-15","merchant":"Café do Porto","category":"Food","cents":980}
]
```

* Give each purchase a stable, nonempty string ID. Importing the same ID again replaces its values. If an ID occurs more than once in a batch, the last entry wins.
* Use a calendar date in `YYYY-MM-DD` format, a merchant and a category. The ID, merchant and category allow up to 100, 120 and 48 characters respectively after trimming spaces.
* Use a positive integer from 1 to 99,999,999 for euro cents. String amounts, decimals and refunds are rejected. The database uses integers and the report formats the final two digits as cents.
* One SQL statement imports the whole array with a bound parameter. A bad row rolls back the batch, including any updates. A first failed import can leave the empty database and table in place.

When the first import contains at least 64 KiB of JSON, the app requests 16 KiB SQLite pages to reduce the number of pages written during bulk insertion. Smaller imports keep the default. Existing databases retain their original page size, including in WAL mode. Wider pages can leave more free space on disk.

The summary is a JSON array containing one row. The sample has seven purchases in four categories totaling €376.50. The report shows the eight highest spending categories, the twenty most recent purchases and an optional filter for amounts of at least €100. Totals cover all rows. Generate the report after imports finish because the three read queries use separate connections.

Run `python3 apps/vela-expenses/test.py` to check re-imports, rollback, formatting, escaped markup and report limits with temporary databases.

## Comparison

`python3 apps/bench.py --check` builds matching imports in Vela, Blood, Rust, C and PHP. Run the [full benchmark](https://github.com/xcrap/vela/blob/main/apps/README.md#comparing-command-line-apps) to measure them. Only Vela includes the interactive report and server. The import comparison measures the command that reads JSON, creates a new database, stores purchases and prints four totals.

The [fixture and build helper](workload.py) exports the [SQL statements](queries.vel) from Vela into temporary include files for each language before timing builds. Use the runner to build the comparison programs, which depend on these generated constants. All five programs use one connection to the expense database. Vela uses [`sqlite.batch`](https://github.com/xcrap/vela-sqlite/blob/main/README.md) with the same schema, upsert and summary statements and SQLite's default autocommit behavior. Each validates JSON before binding it as text. Vela uses the native Vela parser, Blood uses its standard JSON document API, Rust uses serde_json, C uses json-c and PHP uses json_validate.

Before writing, each program runs the same small query to check whether its SQLite library returns binary objects from `jsonb_each`. Vela uses a separate in-memory connection for that probe. The other programs use their import connection. A failed or empty probe selects `json_each` for text objects. An import error never triggers a retry.

Both statements use the same materialized SQL common table expression. With `jsonb_each`, SQLite can keep the intermediate objects in binary form for the field and type checks, saving a conversion to text and back. The intermediate table lives only for the statement and can use temporary storage for larger imports. Both paths apply rows in array order, including repeated IDs. The stored expense columns and database format stay the same.

Vela issues `PRAGMA main.page_size=16384` before the shared schema, upsert and summary for this bulk input. It leaves locking, journaling and synchronization settings unchanged. On the macOS test host the 2,503-row fixture occupied 14 pages (224 KiB) with this setting and 44 pages (176 KiB) at the default 4 KiB page size. The other implementations retain their default page sizes.

Every process imports into a fresh database. The test data includes escaped text, duplicate receipt IDs, wrong field types and invalid dates. Python calculates the summary independently, verifies each persisted field after successful runs and removes the database between processes. These checks are outside the timed interval.

## License

Vela Expenses is available under the [MIT License](LICENSE).
