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

__all__ = [
    "ExtractedInvite",
    "extract_invites",
    "is_valid_invite_code",
    "normalise_invite_url",
    "parse_invite_code",
]
