import importlib
import sys
import tomllib
from pathlib import Path
from typing import Callable, Iterator

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the repo root, for `import velocity`

REGISTRY = Path(__file__).resolve().parents[2] / "config" / "knobs.toml"


class KnobConstant:
    """One constant set by ``knob_constant``. Used as ``with knob_constant(...):``, it is restored when the block ends;
    called alone, at the end of the test."""

    def __init__(self, patch: pytest.MonkeyPatch) -> None:
        self._patch = patch

    def __enter__(self) -> None:
        return None

    def __exit__(self, *exc: object) -> None:
        self._patch.undo()


@pytest.fixture()
def knob_constant() -> Iterator[Callable[..., KnobConstant]]:
    """Set the code constant a knob's ``code`` reference names, as the one commit that changes a knob changes both.
    Every start refuses a registry value that differs from its constant (ADR-002 rule 6, change of 2026-12-10;
    S14-P01 K1), so a test that edits a ``code`` knob in a scratch registry patches the constant with this; none turns
    the check off. The reference is read from ``registry`` (the committed one unless given); ``new=True`` creates an
    attribute that does not exist yet (a made-up knob).

    A test of what reads the settings (``Risk.from_settings``, ``Schedule.from_settings``) sets the constant only
    around ``load()`` (``with knob_constant(...): load(...)``), so the committed value is back before it builds them:
    a reader of the constant then fails it (Juno's S14-P01 K1 review, F2)."""
    patches: list[pytest.MonkeyPatch] = []

    def patch(name: str, value: object, *, registry: Path = REGISTRY, new: bool = False) -> KnobConstant:
        ref = tomllib.loads(registry.read_text(encoding="utf-8"))["knobs"][name]["code"]
        module, _, attr = ref.partition(":")
        *path, last = attr.split(".")
        owner: object = importlib.import_module(module)
        for part in path:
            owner = getattr(owner, part)
        one = pytest.MonkeyPatch()
        patches.append(one)
        one.setattr(owner, last, value, raising=not new)
        return KnobConstant(one)

    yield patch
    for one in reversed(patches):
        one.undo()  # a no-op for a patch its block already restored
