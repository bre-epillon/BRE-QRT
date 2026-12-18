"""End to end on the made-up period: inputs -> run folder -> reconciliation -> scenarios -> verify."""

import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import pandas as pd

from qrt import CONTRACT_VERSION, config, inputs as I, synthetic
from qrt.cli import main
from qrt.engine import compute
from qrt.run import run, verify
from qrt.scenario import apply

ROOT = Path(__file__).resolve().parent.parent


class TestPipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="qrt-test-"))
        cls.per = config.period("2026Q4", cls.tmp)
        synthetic.write_period(cls.per.root)
        cls.res = run("2026Q4", data=cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_run_writes_everything(self):
        d = Path(self.res["dir"])
        for f in ("manifest.json", "results.json", "results.csv", "s2501.csv", "reconciliation.csv", "results.xlsx",
                  "dashboard.html", "details/mkt_interest.csv", "details/def_type1.csv", "details/nl_prem_res.csv"):
            self.assertTrue((d / f).is_file(), f)
        self.assertTrue((self.per.latest / "dashboard.html").is_file())
        man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(man["contract_version"], CONTRACT_VERSION)
        self.assertEqual({f["file"] for f in man["inputs"]} >= {"period.json", "assets.csv", "second_floor.csv"}, True)
        self.assertEqual(len(man["params"]["sha256"]), 64)

    def test_status_and_reconciliation(self):
        self.assertTrue(self.res["ok"])
        self.assertEqual(self.res["status"], "warn")              # parameters unverified + second floor differs on purpose
        rec = pd.read_csv(Path(self.res["dir"]) / "reconciliation.csv")
        diff = set(rec.loc[rec["status"] == "differs", "node"])
        self.assertEqual(diff, {"mkt.currency", "def.type1"})
        self.assertTrue((rec.loc[rec["node"] == "scr", "status"] == "match").all())

    def test_scr_identity_in_outputs(self):
        s = pd.read_csv(Path(self.res["dir"]) / "s2501.csv").set_index("row")["C0110_value_eur"]
        self.assertAlmostEqual(s["R0100"], s[["R0010", "R0020", "R0030", "R0040", "R0050", "R0060", "R0070"]].sum(), places=4)
        self.assertAlmostEqual(s["R0220"], s[["R0100", "R0130", "R0140", "R0150", "R0210"]].sum(), places=4)

    def test_verify_detects_a_change(self):
        tmp = Path(tempfile.mkdtemp(prefix="qrt-verify-"))
        try:
            per = config.period("2026Q4", tmp)
            synthetic.write_period(per.root, with_second_floor=False)
            r = run("2026Q4", data=tmp)
            self.assertTrue(all(v["ok"] for v in verify("2026Q4", tmp)))
            (Path(r["dir"]) / "results.csv").write_text("tampered", encoding="utf-8")
            self.assertFalse(verify("2026Q4", tmp)[0]["ok"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_failed_inputs_stop_the_run(self):
        tmp = Path(tempfile.mkdtemp(prefix="qrt-fail-"))
        try:
            per = config.period("2026Q4", tmp)
            synthetic.write_period(per.root, with_second_floor=False)
            a = pd.read_csv(per.inputs / "assets.csv")
            pd.concat([a, a.head(1)]).to_csv(per.inputs / "assets.csv", index=False)   # duplicated key
            r = run("2026Q4", data=tmp)
            self.assertFalse(r["ok"])
            self.assertIn("I06_keys_unique", {c["id"] for c in r["checks"]})
            self.assertFalse((Path(r["dir"]) / "results.json").exists())
            self.assertFalse(per.latest.exists())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_scenario_changes_only_memory(self):
        before = (self.per.inputs / "assets.csv").read_bytes()
        base = I.load(self.per.inputs)
        scen, applied = apply(base, [{"op": "remove_rows", "table": "assets", "where": {"asset_id": "DE0001"}},
                                     {"op": "set_scalar", "key": "equity_symmetric_adjustment", "value": 0.05}])
        warned = {c["id"] for c in scen.checks if c["status"] != "pass"}
        self.assertEqual(warned, {"I13_control_totals"})             # the investments control total no longer adds up
        self.assertEqual(len(scen.table("assets")), len(base.table("assets")) - 1)
        self.assertEqual(scen.scalar("equity_symmetric_adjustment"), 0.05)
        self.assertEqual((self.per.inputs / "assets.csv").read_bytes(), before)
        b, s = compute(base), compute(scen)
        self.assertGreater(s.node("mkt.equity")["net"], b.node("mkt.equity")["net"])

    def test_scenario_round_trip_is_exact(self):
        base = I.load(self.per.inputs)
        same, _ = apply(base, [])
        self.assertEqual(compute(base).value("scr"), compute(same).value("scr"))

    def test_cli_json_and_exit_codes(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["show", "2026Q4", "--data", str(self.tmp), "--json"])
        self.assertEqual(rc, 0)
        self.assertTrue(json.loads(buf.getvalue())["ok"])
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["reconcile", "2026Q4", "--data", str(self.tmp), "--json"])
        self.assertEqual(rc, 2)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["run", "1999Q9", "--data", str(self.tmp), "--json"])
        self.assertEqual(rc, 1)
        self.assertFalse(json.loads(buf.getvalue())["ok"])


class TestSchema(unittest.TestCase):
    def test_schema_and_templates_match_the_code(self):
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "make_schema.py"), "--check"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
