"""Discord invite handling.

Strictly limited to publicly advertised invites and the metadata Discord itself
exposes for them. Nothing here joins a server, reads a channel, or touches
member data (docs/CONVENTIONS.md, operating principles 1-4).
"""

from sources.discord.invites import (
    ExtractedInvite,
    extract_invites,
    is_valid_invite_code,
    normalise_invite_url,
    parse_invite_code,
)
from sources.discord.validator import (
    DiscordInviteValidator,
    InviteMetadata,
    ValidationResult,
    estimate_daily_requests,
    next_check_at,
    parse_invite_payload,
)

__all__ = [
    "DiscordInviteValidator",
    "ExtractedInvite",
    "InviteMetadata",
    "ValidationResult",
    "estimate_daily_requests",
    "extract_invites",
    "is_valid_invite_code",
    "next_check_at",
    "normalise_invite_url",
    "parse_invite_code",
    "parse_invite_payload",
]
