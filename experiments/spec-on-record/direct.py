"""Step 2: build each record case directly, and tabulate per key whether it was served off the record.

    uv run python experiments/spec-on-record/direct.py OUT.md [--lean] [case ...]

Writes a markdown table per reason, and the counts per case, to OUT.md.
`--lean` builds inside `direct(expand=False)`, path C2.
"""

from __future__ import annotations

import logging
import sys
import tempfile
import warnings
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "repos/PyPSA/test"))
warnings.simplefilter("ignore")
logging.disable(logging.WARNING)

from test_optimization_spec_record import RECORD_CASES, built

DIRECT = "direct"


def main(out: Path, cases: list[str], expand: bool) -> None:
    status: dict[str, set[str]] = defaultdict(set)
    both: set[str] = set()
    counts = {}
    for case in cases:
        logs = built(case, Path(tempfile.mkdtemp()), expand)
        per = Counter()
        for log in logs:
            for key in log.direct:
                status[key].add(DIRECT)
            for key, reason in log.pandas.items():
                status[key].add(reason)
            both |= log.both
            per.update({DIRECT: len(log.direct)} | Counter(log.pandas.values()))
        counts[case] = per
        print(f"{case}: equal | {dict(per)}", file=sys.stderr, flush=True)

    by_reason: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for key, reasons in status.items():
        reason = " / ".join(sorted(reasons))
        head, _, tail = key.partition("_")
        attr = tail if tail and head[:1].isupper() else key
        by_reason[reason][attr].append(head if attr != key else "")
    lines = []
    for reason, attrs in sorted(
        by_reason.items(), key=lambda r: -sum(map(len, r[1].values()))
    ):
        total = sum(map(len, attrs.values()))
        lines.append(
            f"\n#### {reason} ({total})\n\n| key pattern | direct? | read by pandas too |\n| --- | --- | --- |"
        )
        for attr, heads in sorted(attrs.items()):
            keys = [f"{h}_{attr}" if h else attr for h in heads]
            heads = sorted(heads)
            pattern = (
                attr
                if not any(heads)
                else f"{heads[0]}_{attr}"
                if len(heads) == 1
                else f"{{{','.join(heads)}}}_{attr}"
            )
            yes = "yes" if reason == DIRECT else "by case" if DIRECT in reason else "no"
            lines.append(
                f"| `{pattern}` | {yes} | {', '.join(sorted(k for k in keys if k in both))} |"
            )
    reasons = sorted({r for c in counts.values() for r in c})
    lines.append(
        "\n| case | " + " | ".join(reasons) + " |\n|" + " --- |" * (len(reasons) + 1)
    )
    for case, per in counts.items():
        lines.append(
            f"| {case} | " + " | ".join(str(per.get(r, 0)) for r in reasons) + " |"
        )
    out.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    lean = "--lean" in sys.argv
    cases = [a for a in sys.argv[2:] if a != "--lean"]
    main(Path(sys.argv[1]), cases or RECORD_CASES, expand=not lean)
