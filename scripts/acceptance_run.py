"""
The run of an acceptance command, for VS-04 and later (VS-04 plan §7, M3).

A command states its checks, in a subclass of Scenario, and its figures. run() does the rest: it
reads the settings, recreates and migrates <configured database>_<slice>, serves the application on
a loopback port, prints each check when it ends and gives the exit status:

    0  no executed check failed (SKIPPED does not fail)
    1  at least one check failed
    2  the scenario could not run, for a reason given in one line that repeats no password

The configured database is never opened. The slice's own is left in place for inspection, and the
next run replaces it.

**Only this module knows VS-02's file.** The machinery is scripts/vs02_acceptance.py's, which is
frozen, so no later slice can change it under a finished one. A command takes what it uses from
here. No figure is expected here, except by VS-02's own checks, clean_dataset and regression.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Importing it loads the application, which builds its default engine from the settings. Settings
# that no engine can be built from end a command here, in one line that repeats no part of them.
# Anybody else who imports this module gets the error itself.
try:
    from scripts import vs02_acceptance as vs02
except Exception as exc:
    if not sys.argv[0].endswith("_acceptance.py"):
        raise
    print(f"{Path(sys.argv[0]).stem}: the application could not be loaded "
          f"({type(exc).__name__}); check DATABASE_URL or POSTGRES_*", file=sys.stderr)
    sys.exit(2)

from scripts.vs02_acceptance import (  # noqa: E402
    API,
    ASSESSMENT_TABLES,
    ASSESSMENTS,
    PYTEST,
    SOURCE_SYSTEM,
    Check,
    CheckFailed,
    EnvironmentRefused,
    Report,
    Scenario,
    canonical_json,
    require,
)

__all__ = ["API", "ASSESSMENTS", "ASSESSMENT_TABLES", "PYTEST", "SOURCE_SYSTEM", "Check",
           "CheckFailed", "Command", "Report", "Scenario", "canonical_json", "ingest",
           "pytest_passed", "require", "run"]

#: The longest wait in seconds. The clocks underneath accept neither infinity nor "not a number".
LONGEST_TIMEOUT = 3600
_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")

#: The number passed in a pytest run, which must have passed whole and be the expected number.
pytest_passed = vs02._pytest_summary


@dataclass(frozen=True)
class Command:
    """One slice's command: "vs04", its checks, and what --with-tests adds to them."""

    slice: str
    scenario: type[Scenario]
    with_tests: str

    def line(self, printed: Check | str) -> str:
        """A check or a summary as VS-02 prints it, under this command's name. It is ASCII and
        holds no generated id, also when a failed check quotes what was served."""
        said = _ID.sub("<id>", str(printed).removeprefix("verify-vs02: "))
        return f"verify-{self.slice}: {said.encode('ascii', 'backslashreplace').decode()}"


def run(command: Command, argv: Sequence[str] | None = None) -> int:
    """Run the command's scenario once and return the exit status."""
    parser = argparse.ArgumentParser(description=(
        f"Run the VS-{command.slice[2:]} acceptance scenario on its own recreated database."))
    parser.add_argument("--with-tests", action="store_true", help=command.with_tests)
    parser.add_argument("--timeout", type=float, default=vs02.DEFAULT_TIMEOUT,
                        help="per-request and server-start timeout in seconds "
                             "(default: %(default)s)")
    args = parser.parse_args(argv)
    try:
        report = _report(command, args.with_tests, args.timeout)
    except EnvironmentRefused as refused:
        print(f"{command.slice}_acceptance: {refused}", file=sys.stderr)
        return 2
    print(command.line(report.summary()))
    return report.exit_code


def ingest(sessions: Any, directory: Path, entity: str) -> Any:
    """Ingest one entity's file of another csv_demo directory, in process. Gives the counts."""
    return vs02.run_ingestion(vs02.build_connector(SOURCE_SYSTEM, data_directory=directory),
                              sessions, vs02.IngestionRequest(entities=[entity])).counts


def _report(command: Command, with_tests: bool, timeout: float) -> Report:
    """Every check's outcome. An environment it cannot start in raises EnvironmentRefused."""
    if not 0 < timeout <= LONGEST_TIMEOUT:
        raise EnvironmentRefused("--timeout must be greater than zero and at most "
                                 f"{LONGEST_TIMEOUT} seconds")
    problem = vs02.database_settings_problem()
    if problem is not None:
        raise EnvironmentRefused(problem)
    settings = vs02.get_settings()
    try:
        vs02.resolve_level(settings.app_log_level)
        vs02.resolve_format(settings.log_format)
    except ValueError as exc:
        raise EnvironmentRefused(f"invalid logging settings: {exc}") from None
    vs02.check_environment(with_tests)
    url = _acceptance_url(command.slice, settings.effective_database_url)
    vs02.recreate_database(url)
    vs02.migrate_to_head(url)
    engine = vs02.create_engine(url, hide_parameters=True, pool_pre_ping=True)
    sessions = vs02.sessionmaker(bind=engine, expire_on_commit=False)
    checks = []
    try:
        with (vs02.configured_logging(settings.app_log_level, settings.log_format),
              vs02.serving(vs02.build_app(sessions), timeout) as base_url,
              vs02.loopback_client(base_url, timeout) as client):
            for check in command.scenario(client, sessions, with_tests=with_tests).checks():
                print(command.line(check), flush=True)
                checks.append(check)
    finally:
        engine.dispose()
    return Report(tuple(checks))


def _acceptance_url(slice_name: str, configured_url: str) -> Any:
    """
    <configured database>_<slice> on the configured server.

    Two things could make that the configured database itself. PostgreSQL cuts a name at 63 bytes
    without an error, and a dbname in the URL's query wins over the name in its path. The refusal
    does not repeat the name, because a mistyped URL can put its password there.
    """
    url = vs02.make_url(configured_url)
    name = f"{url.database}_{slice_name}"
    pattern = rf"[a-z][a-z0-9_]{{0,57}}_{slice_name}"
    if (url.database is None or {"dbname", "database"} & set(url.query)
            or not re.fullmatch(pattern, name)):
        raise EnvironmentRefused(f"refusing acceptance database: its name must match {pattern} "
                                 "and stand in the URL's path")
    return url.set(database=name)
