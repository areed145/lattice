"""The three example use cases, run end to end through onboarding, discovery and review in one Lattice.

Each is scored against its truth (see examples/usecases/harness.py): every record in the right entity, every
relation linking the right things, every outside reference naming the right thing, and nothing crossing between
namespaces. About 20 seconds; python examples/usecases/harness.py -v shows each stage.
"""
import os
import sys

HERE = os.path.join(os.path.dirname(__file__), "..", "examples", "usecases")
sys.path.insert(0, HERE)
import harness  # noqa: E402


def test_all_use_cases_in_one_lattice(tmp_path, capsys):
    assert harness.main(["--report", str(tmp_path / "report.md")]) == 0, capsys.readouterr().out
    report = (tmp_path / "report.md").read_text()
    assert report.count("**Result: passed.**") == len(harness.USE_CASES) and "**Isolation: passed.**" in report
