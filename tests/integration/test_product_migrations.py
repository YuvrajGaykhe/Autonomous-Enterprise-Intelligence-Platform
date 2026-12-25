"""Each approved migration does what its lines say: it adds those tables and changes those."""

from __future__ import annotations

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from test_h3_migrations import _alembic_config, _run, migration_url  # noqa: F401

from scripts import product_facts

pytestmark = pytest.mark.integration


def test_each_migration_adds_and_changes_the_tables_its_lines_name(migration_url):  # noqa: F811
    known = {step.revision for step in
             ScriptDirectory.from_config(_alembic_config(migration_url)).walk_revisions()}
    engine = create_engine(migration_url)
    before: dict[str, str] = {}
    for one in product_facts.MIGRATIONS:
        if one["id"] not in known:
            continue  # tests/unit/test_product_facts.py refuses a line nobody built
        _run(migration_url, command.upgrade, one["id"])
        with Session(engine) as session:
            after = product_facts.table_shapes(session)
        added = sorted(set(after) - set(before))
        changed = sorted(name for name in before if after.get(name) != before[name])
        assert (added, changed) == (sorted(one["adds"]), sorted(one["changes"])), (
            f"migration {one['id']} adds {added} and changes {changed}; "
            f"scripts/product_facts.toml says otherwise")
        before = after
    engine.dispose()
