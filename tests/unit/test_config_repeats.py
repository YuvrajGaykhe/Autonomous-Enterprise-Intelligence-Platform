"""
No committed configuration file states a key twice in one mapping.

yaml.safe_load keeps the last of two equal keys and says nothing. The Layer 2 rules files are
refused for it when they are loaded (tests/unit/test_rules_file.py). Layer 1's loaders do not
check, so its files are checked here, and the rules files with them.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

CONFIG = Path(__file__).resolve().parents[2] / "config"
FILES = sorted(CONFIG.rglob("*.y*ml"))
IDS = [path.relative_to(CONFIG).as_posix() for path in FILES]


def repeats(text: str) -> list[str]:
    """Every key its mapping has already stated, wherever the mapping is."""
    return _within(yaml.compose(text, Loader=yaml.SafeLoader))


def _within(node: yaml.Node | None) -> list[str]:
    if isinstance(node, yaml.MappingNode):
        keys = [key.value for key, _ in node.value if isinstance(key, yaml.ScalarNode)]
        return [key for at, key in enumerate(keys) if key in keys[:at]] + [
            one for _, value in node.value for one in _within(value)]
    if isinstance(node, yaml.SequenceNode):
        return [one for item in node.value for one in _within(item)]
    return []


@pytest.mark.parametrize("path", FILES, ids=IDS)
def test_no_file_repeats_a_key(path):
    assert repeats(path.read_text(encoding="utf-8")) == []


def test_every_configuration_file_is_read():
    """A new file is counted here, so that one the search does not see is noticed."""
    assert len(FILES) == 13
    assert {path.relative_to(CONFIG).parts[0] for path in FILES} == {
        "connectors", "intelligence", "mappings", "validation"}


@pytest.mark.parametrize("path", FILES, ids=IDS)
def test_a_key_repeated_in_a_copy_of_each_file_is_found(path):
    text = path.read_text(encoding="utf-8")
    first = next(iter(yaml.safe_load(text)))

    assert repeats(f"{text}\n{first}: 1\n") == [first]


def test_a_repeat_is_found_at_any_depth_and_however_it_is_quoted():
    assert repeats("a: [{b: 1, 'b': 2}]\na: 1\n") == ["a", "b"]
