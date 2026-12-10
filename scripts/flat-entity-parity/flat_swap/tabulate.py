import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

RULES: list[tuple[str, str]] = [
    (r"flat: multi_investment_periods", "left out: investment periods"),
    (r"flat: transmission_losses", "left out: transmission losses"),
    (r"flat: branch_outages", "left out: security (BODF)"),
    (r"flat: a subset of snapshots", "left out: a subset of snapshots"),
    (r"flat: extra_functionality", "left out: extra_functionality"),
    (r"flat: stored overrides", "left out: stored overrides"),
]


def outcomes(path: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    for case in ET.parse(path).getroot().iter("testcase"):
        file = case.get("file") or case.get("classname", "").replace(".", "/") + ".py"
        name = case.get("name", "")
        classname = case.get("classname", "")
        parts = classname.split(".")
        module = next((i for i, p in enumerate(parts) if p.startswith("test_")), len(parts) - 1)
        test_id = "/".join(parts[: module + 1]) + ".py::" + "::".join([*parts[module + 1 :], name])
        state = "passed"
        for child in case:
            if child.tag in ("failure", "error"):
                state = "failed"
            elif child.tag == "skipped":
                state = "skipped"
        found[test_id.split("test/", 1)[-1]] = state
        _ = file
    return found


def errors(path: Path) -> dict[str, dict]:
    found: dict[str, dict] = {}
    if not path.exists():
        return found
    for line in path.read_text().splitlines():
        row = json.loads(line)
        if "error" in row:
            found.setdefault(row["test"].split("test/", 1)[-1], row)
    return found


def classify(row: dict | None, manual: dict[str, str], test: str) -> str:
    if test in manual:
        return manual[test]
    if row is None:
        return "unclassified"
    text = f"{row['error']}: {row['message']}"
    for pattern, cause in RULES:
        if re.search(pattern, text):
            return cause
    return "unclassified"


def main(without: str, with_: str, log: str, manual: str, out: str) -> None:
    before, after = outcomes(Path(without)), outcomes(Path(with_))
    errs = errors(Path(log))
    hand = json.loads(Path(manual).read_text()) if Path(manual).exists() else {}
    rows = []
    for test in sorted(after):
        added = after[test] == "failed" and before.get(test) == "passed"
        cause = classify(errs.get(test), hand, test) if added else ""
        rows.append({"test": test, "without": before.get(test, "absent"), "with": after[test], "class": cause})
    Path(out).write_text("".join(json.dumps(r) + "\n" for r in rows))
    print(Counter((r["without"], r["with"]) for r in rows))
    print(Counter(r["class"] for r in rows if r["class"]))


if __name__ == "__main__":
    main(*sys.argv[1:])
