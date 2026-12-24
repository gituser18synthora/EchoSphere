"""Product code never asks the server which day or time it is "locally".

India time is the platform's zone (``shared.ist``). A call that reads the
process's own zone gives a different answer on a server set to UTC, so each
one is either routed through ``shared.ist`` or listed here with its reason.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRODUCT = ("backend", "shared", "voice_runtime")
# Not the product's screens: schema history and operator tools.
SKIPPED = ("backend/alembic/versions/", "backend/alembic_pg/versions/", "backend/scripts/")

SERVER_LOCAL = re.compile(
    r"\bdate\.today\(\)"                      # the server's day
    r"|\bdatetime\.today\(\)"
    r"|\bdatetime\.now\(\s*\)"                # no zone given
    r"|\btime\.localtime\("
    r"|\.astimezone\(\s*\)"                   # "to the server's zone"
    r"|\bfromtimestamp\(\s*[^,()]+\s*\)"      # epoch read on the server's clock
)

ALLOWED = {
    # A diagnostic file for operators; each value carries its numeric offset.
    "voice_runtime/voiced_cues.py": 2,
}


def _code(line: str) -> str:
    return line.split("#", 1)[0]


def test_no_call_reads_the_servers_own_zone():
    found: dict[str, list[str]] = {}
    for top in PRODUCT:
        for path in sorted((ROOT / top).rglob("*.py")):
            relative = path.relative_to(ROOT).as_posix()
            if relative.startswith(SKIPPED) or relative == "shared/ist.py":
                continue
            in_docstring = False
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                stripped = line.strip()
                if stripped.count('"""') % 2 == 1:
                    in_docstring = not in_docstring
                    continue
                if in_docstring or stripped.startswith("#"):
                    continue
                if SERVER_LOCAL.search(_code(line)):
                    found.setdefault(relative, []).append(f"{number}: {stripped[:110]}")
    unexpected = {
        path: lines for path, lines in found.items() if len(lines) != ALLOWED.get(path, 0)
    }
    assert not unexpected, (
        "Use shared.ist (ist_today, ist_now, utc_now, to_ist …) instead of the server's own zone:\n"
        + "\n".join(f"  {path}: {lines}" for path, lines in unexpected.items())
    )
    assert set(found) == set(ALLOWED), "an allowed exception no longer exists: remove it from ALLOWED"


def test_the_pattern_finds_what_it_is_meant_to_find():
    for line in ("today = date.today()", "now = datetime.now()", "x = datetime.today()",
                 "t = time.localtime(now)", "local = value.astimezone()", "d = datetime.fromtimestamp(ts)"):
        assert SERVER_LOCAL.search(line), line
    for line in ("now = datetime.now(timezone.utc)", "d = datetime.fromtimestamp(ts, tz=timezone.utc)",
                 "local = value.astimezone(IST)", "today = ist_today()", "d = datetime.fromtimestamp(ts, UTC)"):
        assert not SERVER_LOCAL.search(line), line
