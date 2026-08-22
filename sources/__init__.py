"""Discovery source adapters.

Every source the system can discover communities from is implemented here
behind a common interface. Sources change, break, add rate limits, and
disappear; keeping each one replaceable in isolation is the whole point of the
package (specification section 57).
"""

from sources.base import (
    ProviderHealth,
    SearchProvider,
    SearchResultItem,
    SourceAdapter,
)
from sources.errors import (
    ProviderAuthError,
    ProviderError,
    ProviderQuotaExceeded,
    ProviderRateLimited,
    ProviderUnavailable,
)
from sources.rate_limit import RateLimiter, RateLimitPolicy

__all__ = [
    "ProviderAuthError",
    "ProviderError",
    "ProviderHealth",
    "ProviderQuotaExceeded",
    "ProviderRateLimited",
    "ProviderUnavailable",
    "RateLimitPolicy",
    "RateLimiter",
    "SearchProvider",
    "SearchResultItem",
    "SourceAdapter",
]
