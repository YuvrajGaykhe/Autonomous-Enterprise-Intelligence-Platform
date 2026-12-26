"""
What a request may state: the texts and dates a caller names, each spelled once.

    SourceSystem   the one source system a scope covers: at least one visible character
    SourceId       a source system's own id: the same rule, longer
    AsOf           the date a scope is stated for, not before FIRST_AS_OF
    StoredText     any other text that reaches PostgreSQL: anything but NUL

A value outside its type is 422 INVALID_REQUEST before a session is opened, a
file is loaded or a scope is resolved. Every value SourceSystem and AsOf admit,
app.intelligence.scope.Scope admits too: tests/unit/test_stated.py proves it, so
this module needs no Layer 2 import. A type carries no description and no
default, because those are each route's own words.

A route parameter is written `x: Annotated[AsOf, Query(...)]`. With the FastAPI
installed here `x: AsOf = Query(...)` drops the rule and says nothing, although
`x: StoredText | None = Query(...)` and a body's `x: StoredText = Field(...)`
keep it. So every route that takes one of these is tested over HTTP.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from pydantic import Field

#: VS-01's signals look back from as_of, which fails near the calendar's first day.
FIRST_AS_OF = date(1900, 1, 1)
#: At least one visible character, because a scope refuses a blank name, and no NUL, because
#: PostgreSQL text cannot hold one.
_NAMED = r"^[^\x00]*[^\x00-\x20\s][^\x00]*$"
_NO_NUL = r"^[^\x00]*$"

SourceSystem = Annotated[str, Field(min_length=1, max_length=100, pattern=_NAMED)]
SourceId = Annotated[str, Field(max_length=255, pattern=_NAMED)]
AsOf = Annotated[date, Field(ge=FIRST_AS_OF)]
StoredText = Annotated[str, Field(pattern=_NO_NUL)]
