"""Repository layer.

Repositories own the queries. Route handlers and workers ask a repository for
data rather than composing SELECTs inline, which keeps query construction (and
therefore index usage) in one reviewable place.
"""

from backend.repositories.base import Repository
from backend.repositories.keyword import KeywordRepository
from backend.repositories.occupation import OccupationRepository
from backend.repositories.query import SearchQueryRepository
from backend.repositories.server import ServerRepository
from backend.repositories.user import UserRepository

__all__ = [
    "KeywordRepository",
    "OccupationRepository",
    "Repository",
    "SearchQueryRepository",
    "ServerRepository",
    "UserRepository",
]
