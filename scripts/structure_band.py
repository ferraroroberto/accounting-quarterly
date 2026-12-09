"""Near-limit band of the structure ratchet: the band's definition and its warning lines.

`scripts/structure_ratchet.py` loads this module for everything that depends on the band, the
files, functions and directories at or above `near_limit_ratio` of their limit and not over it.

- **The ratcheted band** (`BANDS`, `SPLIT_TARGET_RATIO`, `band_low`): the ratchet keeps the count
  of files, of functions and of directories in the band shrink-only, and fails a split that lands in it.
- **The recorded counts** (`read_counts`, `record_missing`): the baseline's `band` object, and the
  rule that a count it does not hold yet takes today's, so a re-vendor never fails an adopter.
- **The warning lines** (`warning_lines`): every file, function and directory in the band, listed on
  every check. They never change the exit code. A file whose functions could not all be measured
  has an unknown function band, and is listed as unknown, never as clear.

Vendor-verbatim (manifest key `structure_band`), stdlib-only, no import of the ratchet.
"""

from __future__ import annotations

import math
from pathlib import PurePosixPath

#: Where a split should land: low enough that both halves start well clear of the near-limit band.
SPLIT_TARGET_RATIO = 0.75
#: Ratcheted band -> (unit counted, failure title, docs/repo-layout.md anchor, advice, unit measured).
BANDS = {
    "files": ("file(s)", "near-limit file", "file-size",
              "split it to about {target:,} lines, moving code into a new module beside it named for what it does",
              "lines"),
    "functions": ("function(s)", "near-limit function", "function-length",
                  "split it into named helpers of about {target:,} lines", "lines"),
    "dirs": ("folder(s)", "near-limit folder", "flat-directory",
             "move modules into a domain subpackage until it holds about {target:,} modules", "modules"),
}
#: A recorded `band` object may lack these: a baseline written when only the other counts existed is valid.
OPTIONAL_COUNTS = frozenset({"dirs"})
#: Warning-only member list, beside the `BANDS` keys: files with unmeasured functions.
WARN_ONLY = ("unknown",)


def band_low(limit: int, ratio: float) -> int:
    """The lowest count inside the band; the rounding keeps 0.9 * 100 at 90, not 91."""
    return math.ceil(round(limit * ratio, 9))


def empty_members() -> dict[str, list[str]]:
    """One empty member list per ratcheted band and per warning-only list."""
    return {key: [] for key in (*BANDS, *WARN_ONLY)}


def read_counts(band: object) -> dict[str, int] | None:
    """A baseline's `band` object, None when it has none; `ValueError` on anything else."""
    if band is None:
        return None
    if not (isinstance(band, dict) and set(BANDS) - OPTIONAL_COUNTS <= set(band) <= set(BANDS) and all(
            isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in band.values())):
        required = " and ".join(b for b in BANDS if b not in OPTIONAL_COUNTS)
        raise ValueError(f"`band` must hold a count of zero or more for {required} "
                         f"(and may hold {', '.join(sorted(OPTIONAL_COUNTS))})")
    return band


def record_missing(recorded: dict[str, int] | None, current: dict[str, int]) -> tuple[dict[str, int], str]:
    """(the counts to compare with, what the baseline does not record yet, or "").

    A count never recorded takes today's value from `current` (keyed `band:<band>`); a recorded one stays.
    """
    counts = dict(recorded or {})
    missing = [b for b in BANDS if b not in counts]
    counts.update((b, current[f"band:{b}"]) for b in missing)
    if recorded is None:
        return counts, "the near-limit band"
    return counts, "the near-limit folder count" if missing else ""


def module_counts(paths: list[str], suffixes: frozenset[str]) -> dict[str, int]:
    """Modules directly in each directory (not counting subfolders), `__init__.py` aside."""
    counts: dict[str, int] = {}
    for path in paths:
        pure = PurePosixPath(path)
        if pure.suffix.lower() in suffixes and pure.name != "__init__.py":
            counts[str(pure.parent)] = counts.get(str(pure.parent), 0) + 1
    return counts


def warning_lines(members: dict[str, list[str]], ratio: float) -> list[str]:
    """The gate's warning output: a summary line, then one line per member. Informational, never a failure."""
    files, functions, dirs, unknown = (sorted(members[key]) for key in ("files", "functions", "dirs", "unknown"))
    head = (f"structure ratchet: warning band ({ratio:.0%} of a limit; reported, never failed): "
            f"{len(files)} file(s), {len(functions)} function(s), {len(dirs)} directory(s)")
    if unknown:
        head += f"; function band UNKNOWN in {len(unknown)} file(s)"
    out = [head]
    out += [f"  [warning] {member}" for member in (*files, *functions, *dirs)]
    out += [f"  [unknown] {member}: the end of a function was not found, so its band is unknown"
            for member in unknown]
    return out
