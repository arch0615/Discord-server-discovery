"""Finding and normalising Discord invites in public text.

An invite appears in the wild in many shapes — bare, with or without a scheme,
on any of several Discord hosts, wrapped in tracking parameters, or inside an
href. All of them point at the same community, so all of them have to collapse
to one canonical form. Without that, the same server is discovered repeatedly
and counted as several (use case UC-16).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: Hosts Discord serves invites from, including the legacy domain and the
#: staging/beta subdomains that appear in real links.
#:
#: discord.me is deliberately absent. It looks like one and is not: it is a
#: third-party listing site, and its paths are its own page slugs. Treating
#: discord.me/cna as an invite rewrites it to discord.gg/cna, which either
#: resolves to an unrelated community that happens to hold that vanity code or
#: to nothing at all. One crawl of a single discord.me page produced thirteen
#: invented servers this way — tos, bot, bots, dm, random, answers,
#: nsfw-guidelines and the rest of that site's own navigation.
INVITE_HOSTS = (
    "discord.gg",
    "discord.com",
    "discordapp.com",
    "ptb.discord.com",
    "canary.discord.com",
)

#: Path segments on discord.com that precede an invite code.
INVITE_PATHS = ("invite",)

#: Invite codes are alphanumeric with hyphens and underscores. Discord's
#: generated codes are short; vanity codes are longer but still bounded.
INVITE_CODE = r"[A-Za-z0-9](?:[A-Za-z0-9_-]{0,48}[A-Za-z0-9])?"

#: Words that look like invite codes but are Discord's own routes. Treating one
#: as a community is how a discovery run ends up full of links to Discord
#: itself.
RESERVED_CODES = frozenset(
    {
        "invite",
        "invites",
        "login",
        "register",
        "channels",
        "developers",
        "terms",
        "tos",
        "privacy",
        "guidelines",
        "download",
        "app",
        "api",
        "store",
        "nitro",
        "billing",
        "library",
        "discovery",
        "servers",
        "template",
        "templates",
        "gift",
        "gifts",
        "blog",
        "support",
        "safety",
        "jobs",
        "branding",
        "company",
        "newsroom",
        "moderation",
        "acknowledgements",
        "licenses",
        "streamkit",
        "verification",
    }
)

# discord.gg/CODE, discord.com/invite/CODE, and the host variants, with or
# without a scheme and with or without www.
_INVITE_PATTERN = re.compile(
    r"""
    (?<![A-Za-z0-9.\-])                  # host boundary: without it, a domain
                                         # like notdiscord.gg or
                                         # evil.discord.gg matches the tail of
                                         # a legitimate host and yields a
                                         # bogus invite
    (?:https?://)?                       # optional scheme
    (?:www\.)?                           # optional www
    (?P<host>
        discord\.gg
      | discord(?:app)?\.com
      | (?:ptb|canary)\.discord\.com
    )
    /
    (?:(?P<path>invite)/)?               # discord.com requires /invite/
    (?P<code>"""
    + INVITE_CODE
    + r""")
    """,
    re.IGNORECASE | re.VERBOSE,
)


@dataclass(frozen=True, slots=True)
class ExtractedInvite:
    """One invite found in a page, with where it was found."""

    code: str
    #: Canonical https://discord.gg/CODE form.
    url: str
    #: Exactly as it appeared, kept for debugging a bad extraction.
    raw: str
    #: Surrounding text or anchor label, used as classification context.
    context: str | None = None


def is_valid_invite_code(code: str) -> bool:
    """Whether a string can be a Discord invite code.

    Rejects Discord's own route names: a link to discord.com/login is not a
    community, and treating it as one fills a discovery run with links to
    Discord itself.
    """
    if not code or len(code) > 50:
        return False
    if code.lower() in RESERVED_CODES:
        return False
    # A code of only digits is almost always a channel or user id caught by a
    # loose match, not an invite.
    if code.isdigit():
        return False
    return bool(re.fullmatch(INVITE_CODE, code))


def parse_invite_code(value: str) -> str | None:
    """Pull the invite code out of a URL or bare reference.

    Returns None when the value is not an invite, including when it points at
    a Discord page that is not one.
    """
    match = _INVITE_PATTERN.search(value.strip())
    if match is None:
        return None

    host = match.group("host").lower()
    path = match.group("path")
    code = match.group("code")

    # discord.com and discordapp.com only serve invites under /invite/.
    # Without this, discord.com/login yields "login" as a code.
    if host != "discord.gg" and path is None:
        return None

    return code if is_valid_invite_code(code) else None


def normalise_invite_url(value: str) -> str | None:
    """Reduce any invite reference to one canonical URL.

    Every form — bare, http, discord.com/invite, tracking parameters, trailing
    punctuation — collapses to ``https://discord.gg/CODE``. That canonical form
    is what makes deduplication possible (use case UC-16).
    """
    code = parse_invite_code(value)
    return f"https://discord.gg/{code}" if code else None


def extract_invites(
    *,
    text: str = "",
    links: list[str] | None = None,
    link_text: dict[str, str] | None = None,
    context_window: int = 300,
) -> list[ExtractedInvite]:
    """Find every distinct invite in a page.

    Searches both the readable text and the href of every link, because an
    invite is as often a button as it is a written-out URL. Results are unique
    by code, keeping the first occurrence — earlier mentions tend to carry
    better context than a footer repeat.
    """
    found: dict[str, ExtractedInvite] = {}

    for match in _INVITE_PATTERN.finditer(text or ""):
        raw = match.group(0)
        code = parse_invite_code(raw)
        if code is None or code in found:
            continue

        start = max(0, match.start() - context_window // 2)
        end = min(len(text), match.end() + context_window // 2)
        found[code] = ExtractedInvite(
            code=code,
            url=f"https://discord.gg/{code}",
            raw=raw,
            context=text[start:end].strip() or None,
        )

    for href in links or []:
        code = parse_invite_code(href)
        if code is None or code in found:
            continue

        # A link's own label is the most direct statement of what it is for.
        label = (link_text or {}).get(href)
        found[code] = ExtractedInvite(
            code=code,
            url=f"https://discord.gg/{code}",
            raw=href,
            context=label,
        )

    return list(found.values())
