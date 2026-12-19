"""Who an Assistant's messages are for: its expected users, in users.csv in the config folder.

One row per person, each cell a name they go by ("Ron,Dad"). "tell Dad ..." on any Assistant goes
to every Assistant that has Dad among its users; the Assistant's own name works as well. A new
setup has the row "everyone,everywhere", so "tell everyone ..." reaches every Assistant that keeps it.
Other Assistants learn the list from /api/hello and from the messages this one sends.

Its locations ("Lara's room, Kids' rooms") are one comma-separated field in its settings
("locations"), and messages find it by them the same way."""
import csv
import io
import os

from . import config_dir

DEFAULT = [["everyone", "everywhere"]]
MAX_NAMES = 40


def path():
    return os.path.join(config_dir(), "users.csv")


def parse(text):
    """Rows of names from CSV text: blanks, repeats and over-long names left out."""
    rows, seen = [], set()
    for row in csv.reader(io.StringIO(text or "")):
        names = []
        for cell in row:
            n = " ".join(cell.split())[:40]
            if n and n.lower() not in seen:
                seen.add(n.lower())
                names.append(n)
        if names:
            rows.append(names)
    return rows[:MAX_NAMES]


def load():
    """This Assistant's users: [[name, ...], ...]. With no file yet, the default."""
    try:
        with open(path(), encoding="utf-8") as f:
            return parse(f.read())
    except OSError:
        return [list(r) for r in DEFAULT]


def to_text(rows):
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    return out.getvalue()


def save(rows):
    os.makedirs(config_dir(), exist_ok=True)
    tmp = path() + ".new"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(to_text(rows))
    os.replace(tmp, path())


def names(rows=None):
    """Every name in the list, flat."""
    return [n for row in (load() if rows is None else rows) for n in row]


def ensure():
    """Write the default file on first start, so it's there to edit."""
    if not os.path.exists(path()):
        save(DEFAULT)


def parse_places(text):
    """"Lara's room, Kids' rooms" -> ["Lara's room", "Kids' rooms"]."""
    rows = parse(text)
    return [n for row in rows for n in row][:MAX_NAMES]


def places(settings):
    return [p for p in (settings.get("locations") or []) if isinstance(p, str) and p.strip()]
