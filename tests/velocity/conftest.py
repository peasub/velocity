import importlib
import sys
import tomllib
from pathlib import Path
from typing import Callable

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the repo root, for `import velocity`

REGISTRY = Path(__file__).resolve().parents[2] / "config" / "knobs.toml"


@pytest.fixture()
def knob_constant(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Set the code constant a knob's ``code`` reference names, as the one commit that changes a knob changes both.
    Every start refuses a registry value that differs from its constant (ADR-002 rule 6, change of 2026-12-10;
    S14-P01 K1), so a test that edits a ``code`` knob in a scratch registry patches the constant with this; none turns
    the check off. The reference is read from ``registry`` (the committed one unless given); ``new=True`` creates an
    attribute that does not exist yet (a made-up knob). The patch ends with the test."""
    def patch(name: str, value: object, *, registry: Path = REGISTRY, new: bool = False) -> None:
        ref = tomllib.loads(registry.read_text(encoding="utf-8"))["knobs"][name]["code"]
        module, _, attr = ref.partition(":")
        *path, last = attr.split(".")
        owner: object = importlib.import_module(module)
        for part in path:
            owner = getattr(owner, part)
        monkeypatch.setattr(owner, last, value, raising=not new)
    return patch
