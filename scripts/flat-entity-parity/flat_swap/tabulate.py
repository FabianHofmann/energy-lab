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
    (r"store_charges_with_its_net_power", "left out: split Store (refused)"),
    (r"entity_is_active", "left out: `active` (refused)"),
    (r"capital_cost_is_stored", "left out: annuity of overnight_cost (refused)"),
    (r"piecewise option for .* is not supported", "left out: piecewise option (refused)"),
    (r"record holds rows of", "record refuses a solved network (stored result)"),
    (r"Regex pattern did not match", "refused with another message"),
    (r"DID NOT RAISE|DID NOT WARN", "v2 refusal or warning not reproduced"),
    (r"references undeclared dimension|SchemaError|no label of `country`", "override in v2's words"),
    (r"in linopy\.model\.(Variables|Constraints)|^KeyError: '[A-Za-z]+-|CVaR|not in variables", "reads v2 model names"),
    (r"Generator-com-ext|in constraint_names|any\(", "reads v2 model names"),
]


def junit(path: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    for case in ET.parse(path).getroot().iter("testcase"):
        parts = case.get("classname", "").split(".")
        module = next(i for i, p in enumerate(parts) if p.startswith("test_"))
        test = "test/" + parts[module] + ".py::" + "::".join([*parts[module + 1 :], case.get("name", "")])
        state = "passed"
        for child in case:
            state = {"failure": "failed", "error": "failed", "skipped": "skipped"}.get(child.tag, state)
        found[test] = state
    return found


def swapped(paths: list[Path]) -> tuple[dict[str, dict], dict[str, dict]]:
    runs: dict[str, dict] = {}
    errors: dict[str, dict] = {}
    for path in paths:
        for line in path.read_text().splitlines():
            row = json.loads(line)
            if "error" in row:
                errors.setdefault(row["test"], row)
            else:
                runs[row["test"]] = row
    for test, row in runs.items():
        row.setdefault("outcome", "failed" if test in errors else "passed")
    return runs, errors


def classify(error: dict | None, manual: dict[str, str], test: str) -> str:
    if test in manual:
        return manual[test]
    if error is None:
        return "unclassified"
    text = f"{error['error']}: {error['message']}"
    return next((cause for pattern, cause in RULES if re.search(pattern, text)), "unclassified")


def main(without: str, manual: str, out: str, *logs: str) -> None:
    before = junit(Path(without))
    runs, errors = swapped([Path(p) for p in logs])
    hand = json.loads(Path(manual).read_text())
    rows = []
    for test, run in sorted(runs.items()):
        added = run["outcome"] == "failed" and before.get(test) == "passed"
        rows.append(
            {
                "test": test,
                "without": before.get(test, "absent"),
                "with": run["outcome"],
                "dated": run["dated"],
                "calls": run["calls"],
                "class": classify(errors.get(test), hand, test) if added else "",
            }
        )
    Path(out).write_text("".join(json.dumps(r) + "\n" for r in rows))
    print(len(rows), Counter((r["without"], r["with"], r["dated"]) for r in rows))
    for cause, count in Counter(r["class"] for r in rows if r["class"]).most_common():
        example = next(r["test"] for r in rows if r["class"] == cause)
        print(f"{count:4d}  {cause}  |  {example}")


if __name__ == "__main__":
    main(*sys.argv[1:])
