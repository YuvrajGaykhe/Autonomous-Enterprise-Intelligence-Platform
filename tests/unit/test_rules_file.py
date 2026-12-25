"""
The one reader of the Layer 2 rules files (VS-01 plan §0.5.12 row 10, amended on 2026-12-25).

First read_rules by itself: the file's mapping, or one error of the caller's own type. Then each
of the four loaders over a copy of its own committed file, because the reader is only worth
having if every loader reads through it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.decisions.policy import (
    DecisionConfigError,
    default_action_catalogue,
    load_action_catalogue,
    load_conflict_policy,
)
from app.fx.errors import FxConfigError
from app.fx.rates import load_rate_set
from app.intelligence.config import load_risk_rules
from app.intelligence.errors import IntelligenceConfigError
from app.intelligence.rules_file import read_rules
from app.pipeline.config import load_pipeline_rules
from app.pipeline.errors import PipelineConfigError

pytestmark = pytest.mark.unit

CONFIG = Path(__file__).resolve().parents[2] / "config" / "intelligence"


class Refused(Exception):
    pass


def refusal(path: Path) -> str:
    with pytest.raises(Refused) as raised:
        read_rules(path, what="Some rules", keys={"a", "b"}, error=Refused)
    return str(raised.value).replace(str(path), "FILE")


def written(tmp_path: Path, content: bytes) -> Path:
    path = tmp_path / "x.yaml"
    path.write_bytes(content)
    return path


def test_the_mapping_is_returned_as_written(tmp_path):
    path = written(tmp_path, b"a: 1\nb: {c: [2]}\n")

    assert read_rules(path, what="Some rules", keys={"a", "b"}, error=Refused) == {
        "a": 1, "b": {"c": [2]}}


@pytest.mark.parametrize(("content", "message"), [
    (b"a: 1\nb: 2\na: 3\n", "FILE: line 3: 'a' is repeated in one mapping; YAML would silently "
                            "keep only the last value"),
    (b"a: 1\nb:\n  - {c: 1, 'c': 2}\n", "FILE: line 3: 'c' is repeated in one mapping"),
    (b"a: 1\nb: 2026-02-30\n", "FILE: invalid YAML: day is out of range"),
    (b"a: 1\nb: \xff\n", "FILE: invalid YAML: 'utf-8' codec can't decode"),
    (b"a: [1\n", "FILE: invalid YAML: while parsing a flow sequence"),
    (b"a: 1\nb: 1\n---\na: 1\n", "FILE: invalid YAML: expected a single document"),
    (b"a: !!python/name:os.getcwd\nb: 1\n",
     "FILE: invalid YAML: could not determine a constructor"),
    (b"", "FILE: expected a mapping"),
    (b"- a\n- b\n", "FILE: expected a mapping"),
    (b"a: 1\n", "FILE: missing keys ['b'], unknown keys []"),
    (b"a: 1\nb: 1\nc: 1\n", "FILE: missing keys [], unknown keys ['c']"),
    (b"a: 1\nc: 1\n7: 1\n", "FILE: missing keys ['b'], unknown keys ['7', 'c']"),
])
def test_every_other_outcome_is_the_callers_error(tmp_path, content, message):
    assert refusal(written(tmp_path, content)).startswith(message)


@pytest.mark.parametrize(("content", "message"), [
    # the policy loader named the first repeat of the file, and a nested one comes before
    # a later one at the top
    (b"a:\n  - {c: 1, c: 2}\nb: 1\na: 1\n", "FILE: line 2: 'c' is repeated"),
    (b"a: 1\na: 1\nb: {c: 1, c: 2}\n", "FILE: line 2: 'a' is repeated"),
    # and before anything was constructed, so before a date that cannot exist
    (b"a: 2026-02-30\nb: 1\nb: 1\n", "FILE: line 3: 'b' is repeated"),
])
def test_the_first_repeated_key_of_the_file_is_the_one_named(tmp_path, content, message):
    assert refusal(written(tmp_path, content)).startswith(message)


@pytest.mark.parametrize("content", [
    b"a: &again [*again]\nb: 1\n", b"a: &again {c: *again}\nb: 1\n"])
def test_a_document_that_holds_itself_is_walked_once(tmp_path, content):
    found = read_rules(written(tmp_path, content), what="Some rules", keys={"a", "b"},
                       error=Refused)

    assert set(found) == {"a", "b"}


def test_a_repeat_beside_an_alias_is_still_found(tmp_path):
    """Walking a node once must not end the walk: what comes after the alias is read too."""
    path = written(tmp_path, b"a: &one {c: 1}\nb: [*one, *one, {d: 1, d: 2}]\n")

    assert refusal(path).startswith("FILE: line 2: 'd' is repeated")


def test_an_absent_file_and_a_directory_are_named(tmp_path):
    assert refusal(tmp_path / "x.yaml") == "Some rules file not found: FILE"
    assert refusal(tmp_path) == "Some rules file not found: FILE"


# ---------------------------------------------------------------------------
# The four loaders, each over a copy of its own committed file
# ---------------------------------------------------------------------------


def _load_policy(path):
    return load_conflict_policy(path, catalogue=default_action_catalogue())


#: file, loader, its error, and one line inside a nested mapping of the file.
LOADED = [
    ("risk_rules.yaml", load_risk_rules, IntelligenceConfigError, "  window_days: "),
    ("action_catalogue.yaml", load_action_catalogue, DecisionConfigError, "    stance: ADVANCE"),
    ("conflict_policy.yaml", _load_policy, DecisionConfigError,
     "      support_band_at_least: ELEVATED"),
    ("fx_rates.yaml", load_rate_set, FxConfigError, '  USD: "85"'),
    ("pipeline_rules.yaml", load_pipeline_rules, PipelineConfigError, None),
]
IDS = [name for name, *_ in LOADED]


def refused_by(load, error, path) -> str:
    with pytest.raises(error) as raised:
        load(path)
    assert type(raised.value) is error
    return str(raised.value).replace(str(path), "FILE")


@pytest.mark.parametrize(("name", "load", "error", "nested"), LOADED, ids=IDS)
def test_every_loader_refuses_a_setting_written_twice(tmp_path, name, load, error, nested):
    """The same value twice: nothing but the repetition is wrong with the file."""
    committed = (CONFIG / name).read_text(encoding="utf-8")
    load(written(tmp_path, committed.encode()))

    again = written(tmp_path, f"{committed}\nversion: 1\n".encode())
    line = again.read_text(encoding="utf-8").count("\n")
    assert refused_by(load, error, again).startswith(
        f"FILE: line {line}: 'version' is repeated in one mapping")
    if nested is not None:
        found = re.search(rf"^{re.escape(nested)}.*\n", committed, flags=re.MULTILINE)
        assert found, f"{name} no longer holds {nested!r}"
        inside = committed.replace(found.group(), found.group() * 2, 1)
        key = nested.strip().split(":")[0]
        assert re.match(rf"FILE: line \d+: '{key}' is repeated in one mapping", refused_by(
            load, error, written(tmp_path, inside.encode())))


@pytest.mark.parametrize(("name", "load", "error", "nested"), LOADED, ids=IDS)
def test_every_loader_refuses_a_file_it_cannot_read_in_its_own_words(
        tmp_path, name, load, error, nested):
    """A date that cannot exist and bytes that are not UTF-8 are no yaml.YAMLError: three of the
    loaders let the first through as a ValueError and the second as a UnicodeDecodeError."""
    committed = (CONFIG / name).read_bytes()

    assert refused_by(load, error, written(tmp_path, committed + b"\nx: 2026-02-30\n")) == (
        "FILE: invalid YAML: day is out of range for month")
    assert refused_by(load, error, written(tmp_path, committed + b"# \xff\n")).startswith(
        "FILE: invalid YAML: 'utf-8' codec can't decode byte 0xff")


@pytest.mark.parametrize(("name", "load", "error", "nested"), LOADED, ids=IDS)
def test_every_loader_refuses_a_list_that_holds_itself(tmp_path, name, load, error, nested):
    """The catalogue's and the policy's walk followed it until Python's stack ran out."""
    committed = (CONFIG / name).read_text(encoding="utf-8")
    broken = re.sub(r"^version: 1.*$", "version: &again [*again]", committed, flags=re.MULTILINE)

    assert refused_by(load, error, written(tmp_path, broken.encode())) == (
        "FILE: unsupported version [[...]]")
