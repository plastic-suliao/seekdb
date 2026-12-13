"""Check CLI output safety without opening SeekDB or writing in the repository."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from evaluation import ablation, compare_s21, evaluate, s22


class OutputTests(unittest.TestCase):
    def test_existing_paths_rejected_before_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "snapshot.json"
            target.write_bytes(b"frozen")
            for module in (evaluate, ablation, compare_s21, s22):
                with self.subTest(module=module.__name__), patch(
                    "sys.argv", ["test", "--output", str(target)]
                ), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                    module.main()
                self.assertEqual(error.exception.code, 2)
            self.assertEqual(target.read_bytes(), b"frozen")

    def test_output_created_during_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = evaluate.new_output(Path(tmp) / "late.json")
            target.write_bytes(b"another process")
            with self.assertRaises(FileExistsError):
                evaluate.write_report(target, {})
            self.assertEqual(target.read_bytes(), b"another process")

    def test_default_reruns_preserve_sources(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp)
            folder = root / "results"
            folder.mkdir()
            for name in ("baseline.json", "ablation.json", "s21.json"):
                (folder / name).write_bytes((evaluate.HERE / "results" / name).read_bytes())
            with patch("sys.argv", ["test"]), patch.object(compare_s21, "HERE", root):
                compare_s21.main()
            self.assertEqual(json.loads((folder / "s21-rerun.json").read_bytes()),
                             json.loads((folder / "s21.json").read_bytes()))
            with patch("sys.argv", ["test"]), patch.object(ablation, "HERE", root), \
                    patch.object(ablation, "run", return_value={"checks": {}}), patch.dict("os.environ"):
                ablation.main()
            self.assertTrue((folder / "ablation-rerun.json").exists())
            for name in ("baseline.json", "ablation.json", "s21.json"):
                self.assertEqual((folder / name).read_bytes(),
                                 (evaluate.HERE / "results" / name).read_bytes())
