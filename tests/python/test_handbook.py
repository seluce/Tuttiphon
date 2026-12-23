"""Lists in the handbook (docs/) that repeat what the code says: steps, environment variables, state files, packages."""
from tests.python import env  # noqa: F401  (before app.*)

import json
import re
import unittest
from pathlib import Path

from app import tasks

ROOT = Path(__file__).resolve().parents[2]


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def section(chapter, heading):
    """The text below a heading, up to the next one."""
    return re.split(r"^#+ ", read(f"docs/{chapter}").split(f"# {heading}\n", 1)[1], maxsplit=1, flags=re.M)[0]


CODE = "\n".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "app").glob("*.py")))


class Handbook(unittest.TestCase):
    def test_steps_of_a_run(self):
        """Every list of all steps names them in the order of a run."""
        steps = ", ".join(f"`{s}`" for s in tasks.PIPELINE)
        for name in ("docs/README.md", "docs/01-architecture.md", "docs/05-maintenance.md"):
            self.assertIn(steps, read(name), name)
        self.assertIn(" → ".join(tasks.PIPELINE), read("docs/05-maintenance.md"))

    def test_every_step_in_the_dry_run(self):
        rows = re.findall(r"^\| `(\w+)` \|", section("05-maintenance.md", "Dry run"), re.M)
        self.assertEqual(rows, tasks.PIPELINE)

    def test_environment_variables(self):
        """Chapter 1 promises all of them."""
        names = {f"TUTTIPHON_{n}" for n in re.findall(r'env_var\("([A-Z_]+)"', CODE)}
        names |= set(re.findall(r'environ(?:\.get\(|\[)"([A-Z_]+)"', CODE))
        self.assertGreater(len(names), 10)
        text = read("docs/01-architecture.md")
        self.assertEqual([n for n in sorted(names) if f"`{n}`" not in text], [])

    def test_state_files(self):
        """The data model describes every file in state/, the chapter on operations says whether it has to be backed up."""
        names = set(re.findall(r'STATE_DIR / "([\w.-]+)"', CODE))
        self.assertGreater(len(names), 30)
        model, backup = read("docs/02-data-model.md"), section("08-operations.md", "What belongs in the data folder")
        self.assertEqual([n for n in sorted(names) if n not in model], [])
        self.assertEqual([n for n in sorted(names - {"push.lock"}) if n not in backup], [])   # an empty lock file

    def test_packages_of_the_image(self):
        text = read("docs/08-operations.md")
        packages = re.findall(r'"([\w-]+==[\w.]+)"', read("Dockerfile"))
        self.assertGreater(len(packages), 3)
        self.assertEqual([p for p in packages if f"`{p}`" not in text], [])
        notices = [line.lower() for line in read("THIRD-PARTY-NOTICES.md").splitlines() if line.startswith("| ")]
        self.assertEqual([p for p in packages if not any(all(x in line for x in p.lower().split("==")) for line in notices)], [])

    def test_packages_of_the_interface(self):
        """The license overview names what the build put into web/ – Tailwind has its own section there."""
        built = ROOT / "web" / "third-party-licenses.md"
        if not built.is_file() or built.stat().st_mtime < (ROOT / "package-lock.json").stat().st_mtime:
            self.skipTest("the interface is not built, or before the packages changed")
        table = read("THIRD-PARTY-NOTICES.md").split("## In the interface\n", 1)[1].split("\n## ", 1)[0]
        rows = [r for r in re.findall(r"^\| (.+?) \|", table, re.M) if r != "Component" and "tailwindcss" not in r]
        named = [(re.findall(r"`(.+?)`", r) or [r])[0] for r in rows]
        self.assertEqual(sorted(named), sorted(re.findall(r"^## (\S+) - ", built.read_text(encoding="utf-8"), re.M)))

    def test_number_of_scenes(self):
        self.assertIn(f"typical bands for {len(json.loads(read('app/scenes.json')))} kinds of music", read("docs/04-playlists.md"))


if __name__ == "__main__":
    unittest.main()
