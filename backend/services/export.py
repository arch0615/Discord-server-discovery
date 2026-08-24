"""CSV and JSON exports of discovered communities (use cases UC-34 to UC-37).

Both formats are generated incrementally. An export can be far larger than a
page, and building the whole document in memory before sending a byte would
make the largest exports the ones most likely to fail.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.errors import ConflictError, ValidationError
from backend.models.server import DiscordServer
from backend.repositories.server import ServerRepository
from backend.schemas.export import (
    EXPORT_COLUMNS,
    MAX_SELECTED_IDS,
    ExportFormat,
)
from backend.schemas.server import DiscordServerRead, ServerFilters
from backend.services.server import ServerService

#: Rows fetched per round trip. Large enough that a big export is not dominated
#: by query latency, small enough that one batch is not itself a memory problem.
BATCH_SIZE = 500

#: An export above this is refused rather than truncated. A file that silently
#: stops at a limit looks complete to whoever opens it, and the numbers taken
#: from it would be wrong with nothing to indicate why.
MAX_EXPORT_ROWS = 50_000


def _cell(value: Any) -> str:
    """Render one value for CSV.

    Empty means "not known" throughout. Writing 0 for an absent member count
    would assert something the data does not say (use case UC-31).
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return "; ".join(str(entry) for entry in value)
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    return str(value)


class ExportService:
    """Turns a selection or a filter into a downloadable document."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = ServerRepository(session)
        self.servers = ServerService(session)

    def _statement(
        self, filters: ServerFilters, ids: Sequence[int] | None
    ) -> Select[tuple[DiscordServer]]:
        """The query behind an export.

        A selection and a filter are the same query with a different `where`,
        so both paths share the ordering and the eager loads that the table
        already relies on.
        """
        statement = self.repo.filtered_query(filters)
        if ids is not None:
            statement = statement.where(DiscordServer.id.in_(ids))
        return statement

    async def plan(
        self, filters: ServerFilters, ids: Sequence[int] | None
    ) -> tuple[Select[tuple[DiscordServer]], int]:
        """Validate an export and report how many rows it will contain.

        Counting first costs one query and buys the ability to refuse a
        too-large export with a response the operator can read, instead of
        failing part-way through a download that has already started.
        """
        if ids is not None:
            if not ids:
                raise ValidationError("Select at least one community to export.")
            if len(ids) > MAX_SELECTED_IDS:
                raise ValidationError(
                    f"At most {MAX_SELECTED_IDS} communities can be exported by "
                    "selection. Export by filter instead."
                )

        statement = self._statement(filters, ids)

        # Counted without the eager loads the export itself needs: the count
        # only asks how many, and selectinload would issue its own queries per
        # relationship for an answer that discards the rows.
        counted = self.repo.apply_filters(select(DiscordServer), filters)
        if ids is not None:
            counted = counted.where(DiscordServer.id.in_(ids))
        total = await self.repo.count(counted)

        if total == 0:
            raise ConflictError("Nothing matches this export; nothing was generated.")
        if total > MAX_EXPORT_ROWS:
            raise ConflictError(
                f"This export would contain {total:,} rows, above the "
                f"{MAX_EXPORT_ROWS:,} limit. Narrow the filter and try again — "
                "a truncated export would look complete."
            )

        return statement, total

    async def _rows(
        self, statement: Select[tuple[DiscordServer]]
    ) -> AsyncIterator[DiscordServerRead]:
        async for batch in self.repo.stream(statement, batch_size=BATCH_SIZE):
            for server in batch:
                yield self.servers.summary(server)

    async def csv_bytes(self, statement: Select[tuple[DiscordServer]]) -> AsyncIterator[bytes]:
        """Stream the export as CSV.

        A UTF-8 BOM leads the file because Excel reads a BOM-less UTF-8 CSV as
        the system code page, which mangles every non-ASCII community name — and
        Excel is where most of these files are opened.
        """
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")

        def drain() -> bytes:
            chunk = buffer.getvalue().encode("utf-8")
            buffer.seek(0)
            buffer.truncate(0)
            return chunk

        yield b"\xef\xbb\xbf"
        writer.writerow(EXPORT_COLUMNS)
        yield drain()

        async for row in self._rows(statement):
            payload = row.model_dump(mode="python")
            writer.writerow([_cell(payload.get(column)) for column in EXPORT_COLUMNS])
            yield drain()

    async def json_bytes(
        self, statement: Select[tuple[DiscordServer]], *, total: int
    ) -> AsyncIterator[bytes]:
        """Stream the export as a JSON document.

        The envelope carries the generation time and the row count, so a file
        found later can be dated and checked for completeness without trusting
        its filename.
        """
        header = {
            "generated_at": datetime.now(UTC).isoformat(),
            "count": total,
            "columns": list(EXPORT_COLUMNS),
        }
        yield ('{"export": ' + json.dumps(header) + ', "servers": [').encode()

        first = True
        async for row in self._rows(statement):
            payload = row.model_dump(mode="json")
            body = json.dumps(
                {column: payload.get(column) for column in EXPORT_COLUMNS},
                ensure_ascii=False,
            )
            yield (body if first else "," + body).encode()
            first = False

        yield b"]}"

    @staticmethod
    def filename(fmt: ExportFormat, *, moment: datetime | None = None) -> str:
        """A name that sorts chronologically and survives a download folder."""
        stamp = (moment or datetime.now(UTC)).strftime("%Y%m%d-%H%M%S")
        return f"servers-{stamp}.{fmt.value}"
