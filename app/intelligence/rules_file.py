"""
How a Layer 2 rules file is read: once, in one way, by all four loaders.

read_rules returns the file's top-level mapping, holding exactly the expected
keys, or raises one exception of the caller's own type. Its message starts
with the path, except for an absent file, whose message ends with it:

    the file is absent, or is a directory
    it is not UTF-8 or not YAML, holds two documents, a date that cannot
    exist or a tag that is not plain data
    one mapping states a key twice. yaml.safe_load would keep the last value
    and say nothing (VS-01 plan section 0.5.12 row 10)
    it is not a mapping, or its keys are not exactly the expected ones

The document is composed first, with the safe loader, and every mapping in it
is checked for a repeated key before any value is constructed. Composing
constructs nothing, so it widens nothing the G2 deserialisation boundary
forbids.

What a value means is the caller's: this module knows no key, no version and
no default, and it keeps nothing between calls. Each loader has its own cache.
Three things still end in an error that is not the caller's, as they did when
each loader read for itself: a file the process may not open, an explicit tag
on a value it cannot hold (`!!bool maybe`), and nesting too deep for the parser.
"""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path

import yaml
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode


def read_rules(path: Path, *, what: str, keys: Collection[str],
               error: type[Exception]) -> dict[str, object]:
    """The file's mapping, holding exactly `keys`, or one `error` naming what is wrong."""
    if not path.is_file():
        raise error(f"{what} file not found: {path}")
    try:
        written = path.read_text(encoding="utf-8")
        repeated = _repeated_key(yaml.compose(written, Loader=yaml.SafeLoader), [])
        data = None if repeated else yaml.safe_load(written)
    except (yaml.YAMLError, ValueError) as exc:
        # ValueError is what a date that cannot exist (2026-02-30) and bytes
        # that are not UTF-8 raise: neither is a yaml.YAMLError.
        raise error(f"{path}: invalid YAML: {exc}") from exc
    if repeated:
        raise error(f"{path}: line {repeated.start_mark.line + 1}: {repeated.value!r} is repeated "
                    f"in one mapping; YAML would silently keep only the last value")
    if not isinstance(data, dict):
        raise error(f"{path}: expected a mapping")
    missing = sorted(set(keys) - set(map(str, data)))
    unknown = sorted(set(map(str, data)) - set(keys))
    if missing or unknown:
        raise error(f"{path}: missing keys {missing}, unknown keys {unknown}")
    return data


def _repeated_key(node: Node | None, walked: list[Node]) -> ScalarNode | None:
    """
    The first key, in the file's order, that its mapping has already stated.

    `walked` holds the nodes met so far. An alias is the node it names, so a
    list that holds itself is walked once and not for ever.
    """
    if node is None or node in walked:
        return None
    walked.append(node)
    seen: list[str] = []
    if isinstance(node, MappingNode):
        for key, value in node.value:
            if isinstance(key, ScalarNode):
                if key.value in seen:
                    return key
                seen.append(key.value)
            if repeated := _repeated_key(value, walked):
                return repeated
    elif isinstance(node, SequenceNode):
        for item in node.value:
            if repeated := _repeated_key(item, walked):
                return repeated
    return None
