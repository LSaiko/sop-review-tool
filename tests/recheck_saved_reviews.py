"""Re-validate saved review JSON files against schemas.Review with the right checklist context.

Usage: python tests/recheck_saved_reviews.py [DIR_OR_FILE ...]   (default: validation/ tests/w1_live/)

The SOP type of each file comes from its stem (the example SOP it reviewed, see CASES in
revalidate.py). Prints PASS/FAIL per file and exits 1 if any file fails. Never rewrites files.
The .md reports in validation/ hold no JSON and are not checked.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pydantic import ValidationError  # noqa: E402

import sop_review  # noqa: E402
from revalidate import CASES  # noqa: E402
from schemas import Review  # noqa: E402

TYPES = {Path(sop).stem: sop_type for sop, sop_type, *_ in CASES}


def check(path: Path) -> str | None:
    """None if valid, else the reason."""
    sop_type = TYPES.get(path.stem)
    if sop_type is None:
        return f"unknown SOP '{path.stem}' (no checklist context)"
    try:
        Review.model_validate(json.loads(path.read_text(encoding="utf-8")),
                              context={"allowed_ids": sop_review.checklist_ids(sop_type)})
    except (ValidationError, ValueError) as exc:
        return str(exc).replace("\n", " | ")
    return None


def main(argv: list[str] | None = None) -> int:
    roots = [Path(a) for a in (argv if argv is not None else sys.argv[1:])] or [
        ROOT / "validation", ROOT / "tests" / "w1_live"]
    files = sorted(f for r in roots for f in ([r] if r.is_file() else r.rglob("*.json")))
    failed = 0
    for f in files:
        reason = check(f)
        failed += reason is not None
        print(f"{'FAIL' if reason else 'PASS'}  {f.relative_to(ROOT) if f.is_relative_to(ROOT) else f}"
              + (f"  {reason}" if reason else ""))
    print(f"{len(files) - failed}/{len(files)} valid, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
