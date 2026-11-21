"""S00-P29: the project map is current, and has no runtime data or secrets."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import project_map  # noqa: E402


def test_map_is_current():
    r = subprocess.run([sys.executable, str(ROOT / "scripts/project_map.py"), "--check"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout


def test_map_shape_and_links_resolve():
    data = json.loads((ROOT / "docs/PROJECT_MAP.json").read_text())
    mods = data["modules"]
    assert data["module_count"] == len(mods) > 10
    for m, info in mods.items():
        assert m.startswith("velocity")
        for dep in info["imports"]:
            assert dep in mods and dep != m
            assert m in mods[dep]["imported_by"]


def test_relative_and_absolute_imports_resolve(tmp_path, monkeypatch):
    pkg = tmp_path / "velocity" / "x"
    pkg.mkdir(parents=True)
    (tmp_path / "velocity" / "__init__.py").write_text("")
    (pkg / "__init__.py").write_text("")
    (pkg / "a.py").write_text("X = 1\n")
    (pkg / "b.py").write_text("from . import a\nfrom velocity.x.a import X\nimport os\n")
    monkeypatch.setattr(project_map, "ROOT", tmp_path)
    known = {"velocity", "velocity.x", "velocity.x.a", "velocity.x.b"}
    assert project_map.imports_of(pkg / "b.py", known) == ["velocity.x.a"]


def test_test_imports_ignore_strings_and_see_submodule_imports():
    known = {"velocity.a", "velocity.b", "velocity.c"}
    src = 'from velocity import a\nfrom velocity.b import X\nS = "from velocity.c import Y"\n'
    assert project_map.test_imports(src, known) == {"velocity.a", "velocity.b"}


def test_outputs_have_no_machine_paths():
    text = (ROOT / "docs/PROJECT_MAP.json").read_text() + (ROOT / "docs/PROJECT_MAP.md").read_text()
    assert "/home/" not in text and "/Users/" not in text
