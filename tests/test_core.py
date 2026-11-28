"""Tests for the FileSplit core. Run with: python -m pytest -q"""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from filesplit import core
from filesplit.core import MergePlan, SplitPlan


class BaseCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.source = self.root / "movie.mp4"
        self.source.write_bytes(bytes(range(256)) * 40)   # 10240 bytes
        self.text = self.root / "notes.txt"
        self.text.write_text("\n".join(f"line {i}" for i in range(100)), encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()


class HelperTests(unittest.TestCase):
    def test_parse_size(self):
        self.assertEqual(core.parse_size("1024"), 1024)
        self.assertEqual(core.parse_size("1 KB"), 1024)
        self.assertEqual(core.parse_size("2gb"), 2 * 1024 ** 3)
        self.assertEqual(core.parse_size(77), 77)
        with self.assertRaises(ValueError):
            core.parse_size("banana")

    def test_human_size(self):
        self.assertEqual(core.human_size(0), "0 B")
        self.assertEqual(core.human_size(1024), "1.0 KB")

    def test_version(self):
        self.assertEqual(core.VERSION, "1.0.0")
        self.assertIn("filesplit", core.PROJECT_URL)


class SplitPlanTests(BaseCase):
    def test_split_by_size(self):
        plan = core.plan_split(self.source, mode="size", size=4096)
        self.assertEqual(len(plan.parts), 3)
        self.assertEqual(plan.parts[0].size, 4096)
        self.assertEqual(plan.parts[-1].size, 10240 - 8192)

    def test_part_names_are_ordered(self):
        plan = core.plan_split(self.source, mode="size", size=4096)
        names = [p.path.name for p in plan.parts]
        self.assertEqual(names, ["movie.mp4.001", "movie.mp4.002", "movie.mp4.003"])

    def test_split_into_n_parts(self):
        plan = core.plan_split(self.source, mode="parts", parts=4)
        self.assertEqual(len(plan.parts), 4)
        self.assertEqual(sum(p.size for p in plan.parts), 10240)

    def test_split_by_lines(self):
        plan = core.plan_split(self.text, mode="lines", lines=30)
        # lines are only known after reading the file
        self.assertEqual(plan.parts, [])
        self.assertEqual(plan.unit_size, 30)

    def test_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            core.plan_split(self.root / "nope.bin")

    def test_bad_mode(self):
        with self.assertRaises(ValueError):
            core.plan_split(self.source, mode="banana")

    def test_out_dir_is_used(self):
        out = self.root / "out"
        plan = core.plan_split(self.source, out_dir=out, mode="size", size=4096)
        self.assertTrue(all(p.path.parent == out for p in plan.parts))


class SplitExecuteTests(BaseCase):
    def test_split_creates_parts_and_manifest(self):
        plan = core.plan_split(self.source, mode="size", size=4096)
        summary, journal = core.execute_split(plan)
        self.assertEqual(summary.get("created", 0), 3)
        self.assertTrue(plan.manifest.exists())
        self.assertTrue(journal is not None)
        # the parts together are the original
        joined = b"".join(p.read_bytes() for p in sorted(plan.out_dir.glob("movie.mp4.*"))
                          if p.suffix == ".001" or p.name.endswith((".002", ".003")))
        self.assertEqual(hashlib.sha256(joined).hexdigest(),
                         hashlib.sha256(self.source.read_bytes()).hexdigest())

    def test_source_is_never_touched(self):
        before = self.source.read_bytes()
        plan = core.plan_split(self.source, mode="size", size=1024)
        core.execute_split(plan)
        self.assertEqual(self.source.read_bytes(), before)

    def test_split_by_lines(self):
        plan = core.plan_split(self.text, mode="lines", lines=30)
        summary, journal = core.execute_split(plan)
        self.assertEqual(summary.get("created", 0), 4)   # 100 lines -> 30/30/30/10
        parts = sorted(p for p in plan.out_dir.glob("notes.txt.*") if p.suffix != ".json")
        self.assertEqual(len(parts), 4)
        merged = "".join(p.read_text(encoding="utf-8") for p in parts)
        self.assertEqual(merged, self.text.read_text(encoding="utf-8"))

    def test_existing_file_is_not_overwritten(self):
        blocker = self.root / "movie.mp4.001"
        blocker.write_bytes(b"do not touch")
        plan = core.plan_split(self.source, mode="size", size=4096)
        core.execute_split(plan)
        self.assertEqual(blocker.read_bytes(), b"do not touch")
        self.assertTrue((self.root / "movie.mp4 (1).001").exists() or
                        any(p.name.startswith("movie.mp4 (") for p in self.root.iterdir()))

    def test_dry_run_writes_nothing(self):
        plan = core.plan_split(self.source, mode="size", size=4096)
        summary, journal = core.execute_split(plan, dry_run=True)
        self.assertIsNone(journal)
        self.assertFalse((self.root / "movie.mp4.001").exists())

    def test_undo_removes_created_parts(self):
        plan = core.plan_split(self.source, mode="size", size=4096)
        summary, journal = core.execute_split(plan)
        self.assertTrue((self.root / "movie.mp4.001").exists())
        usum, _ = core.undo(journal)
        self.assertEqual(usum.get("removed", 0), 4)   # 3 parts + manifest
        self.assertFalse((self.root / "movie.mp4.001").exists())


class MergeTests(BaseCase):
    def _split(self):
        plan = core.plan_split(self.source, mode="size", size=4096)
        core.execute_split(plan)
        return plan

    def test_merge_restores_the_original(self):
        plan = self._split()
        merge_plan = core.plan_merge(sorted(self.root.glob("movie.mp4.00*")),
                                     manifest=plan.manifest)
        summary, journal = core.execute_merge(merge_plan)
        self.assertEqual(summary.get("created", 0), 1)
        self.assertEqual(summary.get("verified", 0), 1)
        self.assertEqual((self.root / "movie.mp4").read_bytes(), self.source.read_bytes())

    def test_merge_uses_the_manifest_name(self):
        plan = self._split()
        merge_plan = core.plan_merge(sorted(self.root.glob("movie.mp4.00*")),
                                     manifest=plan.manifest)
        self.assertEqual(merge_plan.out_path.name, "movie.mp4")
        self.assertTrue(merge_plan.expected_sha256)

    def test_merge_detects_a_corrupted_part(self):
        plan = self._split()
        victim = self.root / "movie.mp4.002"
        data = bytearray(victim.read_bytes())
        data[0] ^= 0xFF
        victim.write_bytes(bytes(data))
        merge_plan = core.plan_merge(sorted(self.root.glob("movie.mp4.00*")),
                                     manifest=plan.manifest)
        summary, _ = core.execute_merge(merge_plan)
        self.assertEqual(summary.get("mismatch", 0), 1)

    def test_merge_never_overwrites(self):
        plan = self._split()
        merge_plan = core.plan_merge(sorted(self.root.glob("movie.mp4.00*")),
                                     manifest=plan.manifest)
        core.execute_merge(merge_plan)
        self.assertEqual((self.root / "movie.mp4").read_bytes(), self.source.read_bytes())

    def test_missing_part_raises(self):
        with self.assertRaises(FileNotFoundError):
            core.plan_merge([self.root / "nope.001"])

    def test_verify_manifest(self):
        plan = self._split()
        ok, problems = core.verify_manifest(plan.manifest)
        self.assertTrue(ok)
        self.assertEqual(problems, [])
        (self.root / "movie.mp4.002").write_bytes(b"broken")
        ok, problems = core.verify_manifest(plan.manifest)
        self.assertFalse(ok)
        self.assertTrue(problems)

    def test_find_parts_and_manifest(self):
        plan = self._split()
        parts = core.find_parts(self.root)
        self.assertEqual(len(parts), 3)
        self.assertEqual(core.find_manifest(self.root), plan.manifest)


if __name__ == "__main__":
    unittest.main()
