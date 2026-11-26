"""Generate each profile twice and record each file's actual CSV count and SHA-256."""
from hashlib import file_digest
import csv
import json
from pathlib import Path
import platform
from tempfile import TemporaryDirectory

from planner.generate import PROFILES, SEED, generate


def snapshot(folder):
    result = {}
    for path in sorted(folder.glob("*.csv")):
        with path.open("rb") as source:
            checksum = file_digest(source, "sha256").hexdigest()
        with path.open(newline="", encoding="utf-8") as source:
            rows = sum(1 for _ in csv.reader(source)) - 1
        result[path.name] = {"rows": rows, "sha256": checksum}
    return result


def main():
    report = {"seed": SEED, "python": platform.python_version(), "profiles": {}}
    with TemporaryDirectory(prefix="oryva-repro-") as temp:
        for profile in PROFILES:
            counts = []
            for run in ("run1", "run2"):
                target = Path(temp) / profile / run
                generate(target, profile, SEED)
                counts.append(snapshot(target))
            checked = snapshot(Path("data") / profile)
            report["profiles"][profile] = {
                "match": checked == counts[0] == counts[1],
                "run1": counts[0], "run2": counts[1], "exported_profile": checked,
            }
    report["passed"] = all(record["match"] for record in report["profiles"].values())
    Path("reports/reproducibility.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print({profile: result["match"] for profile, result in report["profiles"].items()})
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
