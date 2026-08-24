"""Recognising when a site does not want to be read by a program.

Two different signals, both of which this project treats as binding.

**Anti-abuse challenges.** A CAPTCHA or an interstitial is a site saying "prove
you are a person". Working around one is out of scope for this project, in every
form: no solving, no fingerprint spoofing, no retry with a browser-shaped
User-Agent, no headless render pushed past the challenge. A source that
challenges us is a source we do not read, and the reason is recorded so an
operator can see why a directory produces nothing.

**Content signals.** A newer robots.txt extension by which a site states what
its content may be used for. It is not yet enforceable everywhere, which is
exactly why honouring it is a choice worth making — the whole premise of this
project is reading what people published for others to find.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

import httpx

from backend.core.logging import get_logger

logger = get_logger(__name__)


class Protection(StrEnum):
    """What kind of gate a response turned out to be."""

    NONE = "none"
    #: An interactive challenge: Cloudflare's "Just a moment", hCaptcha, etc.
    CHALLENGE = "challenge"
    #: A plain refusal with no challenge — a block list, or a WAF rule.
    FORBIDDEN = "forbidden"


#: Markers that identify a challenge interstitial rather than real content.
#: Matched case-insensitively against the start of the body, where every one of
#: these appears; scanning a whole page would match articles *about* CAPTCHAs.
_CHALLENGE_MARKERS: tuple[re.Pattern[str], ...] = (
    re.compile(r"just a moment", re.I),
    re.compile(r"cf[-_]chl[-_]opt", re.I),
    re.compile(r"/cdn-cgi/challenge-platform/[^\"']*orchestrate", re.I),
    re.compile(r"challenges\.cloudflare\.com", re.I),
    re.compile(r"hcaptcha\.com/captcha", re.I),
    re.compile(r"g-recaptcha", re.I),
    re.compile(r"checking your browser", re.I),
    re.compile(r"enable javascript and cookies to continue", re.I),
    re.compile(r"ddos-guard", re.I),
    re.compile(r"__cf_chl_", re.I),
)

#: Only the head of the body is scanned. A challenge page is small and says so
#: immediately; a real page that happens to mention Cloudflare says it further
#: down, in a footer or an article.
_SCAN_BYTES = 4096


@dataclass(frozen=True, slots=True)
class ProtectionVerdict:
    """What a response turned out to be, and why."""

    protection: Protection
    detail: str | None = None

    @property
    def blocked(self) -> bool:
        return self.protection is not Protection.NONE


def inspect(response: httpx.Response, body: str | None = None) -> ProtectionVerdict:
    """Decide whether a response is real content or a gate.

    A challenge is detected by its body, not only by its status: some serve 200
    and some serve 403, and a 403 alone could equally be an ordinary refusal.
    """
    text = body if body is not None else _safe_text(response)
    head = text[:_SCAN_BYTES]

    for marker in _CHALLENGE_MARKERS:
        if marker.search(head):
            return ProtectionVerdict(
                Protection.CHALLENGE,
                f"An anti-bot challenge was served ({marker.pattern!r} matched). "
                "This project does not work around challenges.",
            )

    if response.status_code in {401, 403}:
        return ProtectionVerdict(
            Protection.FORBIDDEN,
            f"The site refused the request ({response.status_code}).",
        )

    return ProtectionVerdict(Protection.NONE)


def _safe_text(response: httpx.Response) -> str:
    """The body as text, tolerating a binary or undecodable response."""
    try:
        return response.text
    except (UnicodeDecodeError, ValueError):
        return ""


# ---------------------------------------------------------------------------
# Content signals
# ---------------------------------------------------------------------------

_SIGNAL_LINE = re.compile(r"^\s*content-signal\s*:\s*(.+)$", re.I | re.M)


@dataclass(frozen=True, slots=True)
class ContentSignals:
    """What a site says its content may be used for.

    Every value is a tri-state. A signal the site did not mention is None,
    which the specification defines as neither granting nor restricting — so it
    must not be read as either a yes or a no.
    """

    search: bool | None = None
    ai_input: bool | None = None
    ai_train: bool | None = None

    @property
    def permits_indexing(self) -> bool:
        """Whether the site permits being catalogued.

        Absent means unstated, and this project's use — recording that a public
        community exists, so a person can find it — is the search case. Only an
        explicit no stops it.
        """
        return self.search is not False

    @property
    def permits_ai_input(self) -> bool:
        """Whether this content may be shown to a model.

        An explicit no means the classifier must not see it. That is not fatal:
        keyword scoring is deterministic and runs regardless, so the community
        is still discovered and ranked — just without the AI pass.
        """
        return self.ai_input is not False


def parse_content_signals(robots_body: str) -> ContentSignals:
    """Read Content-Signal directives out of a robots.txt body.

    Takes the first declaration found. The specification scopes signals to a
    user-agent group, but sites in practice publish one line for `*`, and
    reading the most restrictive interpretation of an ambiguous file is the
    right way round for this project.
    """
    match = _SIGNAL_LINE.search(robots_body)
    if not match:
        return ContentSignals()

    values: dict[str, bool] = {}
    for part in match.group(1).split(","):
        name, _, value = part.partition("=")
        name = name.strip().lower().replace("-", "_")
        value = value.strip().lower()
        if value in {"yes", "no"}:
            values[name] = value == "yes"

    return ContentSignals(
        search=values.get("search"),
        ai_input=values.get("ai_input"),
        ai_train=values.get("ai_train"),
    )
