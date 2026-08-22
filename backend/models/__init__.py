"""SQLAlchemy models.

Importing this package registers every model on ``Base.metadata``, which is what
Alembic autogenerate and the test schema builder rely on.
"""

from backend.models.base import Base
from backend.models.classification import ClassificationResult
from backend.models.discovery import DiscoveryJob, SearchQuery, SearchResult
from backend.models.logs import CrawlerLog
from backend.models.occupation import Keyword, Occupation
from backend.models.server import (
    BlockedServer,
    DiscordInvite,
    DiscordServer,
    DuplicateCandidate,
    ServerOccupation,
    ServerReview,
    ServerSource,
)
from backend.models.user import User, UserRole

__all__ = [
    "Base",
    "BlockedServer",
    "ClassificationResult",
    "CrawlerLog",
    "DiscordInvite",
    "DiscordServer",
    "DiscoveryJob",
    "DuplicateCandidate",
    "Keyword",
    "Occupation",
    "SearchQuery",
    "SearchResult",
    "ServerOccupation",
    "ServerReview",
    "ServerSource",
    "User",
    "UserRole",
]
