"""Integration tests for the compiled expense tracker, using disposable databases."""
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest

APP = Path(__file__).resolve().parent
ROOT = APP.parents[1]
ITEM = {"id": "test", "date": "2024-02-29", "merchant": "Café", "category": "Food", "cents": 10}


class Expenses(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.out.cleanup)
        cls.exe = Path(cls.out.name) / "expenses"
        subprocess.run([ROOT / "vela", "build", APP / "main.vel", "-o", cls.exe], check=True)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "my receipts.sqlite"
        self.path = Path(temp.name) / "incoming.json"

    def invoke(self, action, *args, valid=True):
        result = subprocess.run([self.exe, action, self.db, *args], capture_output=True,
                                text=True, timeout=15)
        if valid:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertEqual(result.returncode, 1, result)
            self.assertTrue(result.stderr)
            self.assertEqual(result.stdout, "")
        return result.stdout

    def load(self, entries, valid=True):
        self.path.write_text(json.dumps(entries), encoding="utf-8")
        return self.invoke("import", self.path, valid=valid)

    def test_import_summary_and_repeat(self):
        expected = [{"entries": 7, "categories": 4, "total_cents": 37650, "largest_cents": 19400}]
        for _ in range(2):
            self.assertEqual(json.loads(self.invoke("import", APP / "sample.json")), expected)
        self.assertEqual(json.loads(self.invoke("summary")), expected)
        report = self.invoke("html")
        for text in ("€376.50", "€194.00", "€71.00", "Café do Porto", "class='flag'"):
            self.assertIn(text, report)
        self.assertLess(report.index("Airport transfer"), report.index("Ponta Delgada market"))

    def test_bulk_import_boundary(self):
        def layout(size):
            self.db = self.db.parent / f"boundary-{size}.sqlite"
            self.path.write_bytes(json.dumps([ITEM]).encode().ljust(size))
            self.invoke("import", self.path)
            with sqlite3.connect(self.db) as con:
                pages = con.execute("PRAGMA page_size").fetchone()[0]
            con.close()
            return pages

        self.assertEqual(layout(65535), layout(128))
        self.assertEqual(layout(65536), 16384)

    def test_bulk_import_layout_and_rollback(self):
        rows = [dict(ITEM, id=str(i), cents=i+1) for i in range(1200)]
        before = self.load(rows)
        with sqlite3.connect(self.db) as con:
            self.assertEqual(con.execute("PRAGMA page_size").fetchone(), (16384,))
            self.assertEqual(con.execute("PRAGMA integrity_check").fetchone(), ("ok",))
        con.close()

        # Include updates and a new row before failing on the final constraint.
        rows[0]["cents"] = 200
        self.load(rows + [ITEM, dict(ITEM, cents=0)], valid=False)
        self.assertEqual(self.invoke("summary"), before)

    def test_staged_import_preserves_order_and_rejects_nonobjects(self):
        # Repeat an ID around many unrelated purchases. A valid JSON string
        # containing an object must never be treated as an object itself.
        first = dict(ITEM, id="a", cents=500)
        rows = [dict(ITEM, id=str(i)) for i in range(1500)]
        last = dict(first, cents=750, merchant="Last café")
        expected = self.load([first, *rows, last])
        with sqlite3.connect(self.db) as con:
            row = con.execute("SELECT cents, merchant FROM expenses WHERE id='a'").fetchone()
        con.close()
        self.assertEqual(row, (750, "Last café"))
        self.load([first, *rows, json.dumps(last)], valid=False)
        self.assertEqual(self.invoke("summary"), expected)

    def test_missing_jsonb_function_uses_text(self):
        # A missing table-valued function fails at prepare time on old SQLite.
        # Simulate that on current versions without changing the app or database.
        src = self.db.parent
        queries = (APP / "queries.vel").read_text()
        self.assertIn("jsonb_each", queries)
        (src / "queries.vel").write_text(queries.replace("jsonb_each", "unavailable_jsonb_each"))
        (src / "main.vel").write_bytes((APP / "main.vel").read_bytes())
        self.exe = src / "expenses"
        subprocess.run([ROOT / "vela", "build", src / "main.vel", "-o", self.exe], check=True)
        before = self.load([ITEM, dict(ITEM, cents=17)])
        self.assertEqual(json.loads(before)[0]["total_cents"], 17)
        self.load([ITEM, dict(ITEM, cents=True)], valid=False)
        self.assertEqual(self.invoke("summary"), before)

    def test_bulk_import_preserves_existing_database(self):
        rows = [dict(ITEM, id=str(i)) for i in range(1200)]
        # Keep a second connection open to ensure the import respects the WAL.
        with sqlite3.connect(self.db) as reader:
            reader.execute("PRAGMA page_size=8192")
            reader.execute("CREATE TABLE unrelated(n)")
            reader.execute("INSERT INTO unrelated VALUES (42)")
            reader.commit()
            self.assertEqual(reader.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
            self.assertEqual(json.loads(self.load(rows))[0]["entries"], len(rows))
            self.assertEqual(reader.execute("PRAGMA page_size").fetchone(), (8192,))
            self.assertEqual(reader.execute("PRAGMA journal_mode").fetchone(), ("wal",))
            self.assertEqual(reader.execute("SELECT n FROM unrelated").fetchone(), (42,))
            self.assertEqual(reader.execute("SELECT count(*) FROM expenses").fetchone(), (len(rows),))
        reader.close()

    def test_bad_batch_is_atomic(self):
        before = self.load([ITEM])
        self.path.write_text("[", encoding="utf-8")
        self.invoke("import", self.path, valid=False)
        for obj in ({}, None, [1], ["text"], [{"cents": 12}]):
            self.load(obj, valid=False)
        for bad in ({"cents": -1}, {"cents": 0}, {"cents": True}, {"cents": "42"},
                    {"cents": 12.5}, {"cents": 100_000_000}, {"id": "  "},
                    {"date": "2025-02-29"}, {"category": 9}, {"merchant": "a\0b"}):
            with self.subTest(bad=bad):
                self.load([dict(ITEM, cents=100), dict(ITEM, id="added"), dict(ITEM, **bad)],
                          valid=False)
                self.assertEqual(self.invoke("summary"), before)

    def test_bound_text_and_html_escaping(self):
        merchant = """O'Brien'); DROP TABLE expenses; -- <script>alert("x")</script>"""
        category = '<img src="bad"> & Co.'
        self.load([dict(ITEM, merchant=merchant, category=category, cents=1)])
        report = self.invoke("html")
        self.assertNotIn("<script>", report)
        self.assertNotIn("<img ", report)
        for text in ("&lt;script&gt;", "&lt;img ", "&amp; Co.", "€0.01"):
            self.assertIn(text, report)
        with sqlite3.connect(self.db) as con:
            row = con.execute("SELECT merchant, category FROM expenses").fetchone()
        con.close()
        self.assertEqual(row, (merchant, category))

    def test_empty_and_updated(self):
        self.invoke("summary", valid=False)
        self.assertFalse(self.db.exists())
        self.load([])
        self.assertIn("€0.00", self.invoke("html"))
        self.load([ITEM])
        self.assertIn("€0.10", self.invoke("html"))
        revised = json.loads(self.load([dict(ITEM, cents=999)]))
        self.assertEqual(revised, [{"entries": 1, "categories": 1,
                                    "total_cents": 999, "largest_cents": 999}])

    def test_report_limits(self):
        self.load([dict(ITEM, id=str(i), category=f"group {i}") for i in range(25)])
        report = self.invoke("html")
        self.assertEqual(report.count("<th scope='row'>"), 8 + 20)
        self.assertIn("€2.50", report)


if __name__ == "__main__":
    unittest.main()
