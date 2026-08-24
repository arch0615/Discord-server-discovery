# Discovery sources

What this project reads, what it does not, and why. Every entry below was
checked against the live site before a decision was made, not assumed.

The rules this applies come from `docs/CONVENTIONS.md` §9 and from the
specification's operating constraints:

* Public sources only. Never join a server, never read a private channel,
  never collect member or message data.
* Honour `robots.txt`. Prefer an official API to scraping a page.
* **Never work around an anti-abuse measure.** Not by solving a CAPTCHA, not by
  disguising the client, not by rendering past a challenge, not by retrying
  until something gets through. A site that challenges us has answered.
* Identify honestly, with a reachable contact, in every request.

A source that declines is recorded as declining. It is not retried with a
different User-Agent and it is not quietly dropped — an operator who wonders
why a directory produces nothing should find the answer here and in the
Sources page, not in a stack trace.

---

## In use

### Brave Search — `search_engine`

Official API, key required. Paid and quota-limited, which is why the daily
budget in `SEARCH_DAILY_REQUEST_LIMIT` exists and why a job's query budget is
finite.

### Reddit — `reddit`

Official API over OAuth2 client credentials (`REDDIT_CLIENT_ID` /
`REDDIT_CLIENT_SECRET`). Reads public post listings only.

Reddit also serves an unauthenticated `.json` endpoint. Using it
programmatically is outside what Reddit supports, so the adapter reports itself
disabled without credentials rather than falling back to it.

The `site:` query templates are dropped for this source: `site:reddit.com "x"`
asks Reddit's own search for posts containing that literal string.

> **Both directories enumerate communities but do not publish their invites.**
> Verified by running the pipeline against them on 2026-08-24. Each community's
> page carries only the directory's *own* Discord invite in its chrome; the
> community's actual invite sits behind a redirect on the directory's own site
> (`/servers/<id>/join` on Discords.com). Rendering the page does not help —
> the code is not in the DOM at all.
>
> So these adapters currently produce community pages that the extraction stage
> finds nothing in. That is a limitation of the sources, not of the adapters:
> they browse, respect robots.txt, and return exactly the pages a visitor sees.
>
> Following the join redirect would resolve the invite, and it is not
> disallowed by either site's robots.txt. It is deliberately **not** done here:
> the endpoint exists to record a click, and following it at crawl scale would
> inflate someone else's metric for our benefit. That is a decision for whoever
> operates this, not one to make silently in a crawler.

### Discordservers.com — `directory`

*Checked 2026-08-24.*

`robots.txt` permits `*`, disallowing account, billing and admin paths plus
`/server/*/bump` and `/server/*/premium`. Category listings and community pages
are not among them.

Publishes `Content-Signal: search=yes,ai-train=no,use=reference`. Both are
honoured: this catalogues, and nothing here trains a model on anything.

No challenge. The page does carry Cloudflare's passive script, but more than a
megabyte in — far past where a challenge announces itself — so it is correctly
read as content rather than as a gate.

The category listing URLs come from the site's own sitemap rather than being
guessed. Its search box returns the same 30 results for any query without a
session, so the adapter browses categories rather than pretending to search.
Listings are client-rendered: **requires `CRAWLER_BROWSER_ENABLED=true`**.

A community's page is keyed by its Discord guild id, so the URL alone
identifies the server.

### Discords.com — `directory`

*Checked 2026-08-24.*

`robots.txt` permits `*`, disallowing only `/api/`, `/api-v2/`, `/rpc`,
`/auth`, `/cgi-bin` and `/_next/image`. Tag listings are not among them — and
the internal API is, so this reads the pages a visitor sees and leaves the API
alone even though it would be far more convenient. No `Content-Signal` is
published.

Listing pages return 200 to an honestly identified client with no challenge of
any kind. They are client-rendered, so the links are not in the initial HTML;
that is a rendering problem rather than a permission one, and the project's
existing renderer reads them. **Requires `CRAWLER_BROWSER_ENABLED=true`.**

The site's own search returns nothing without a session, so the adapter browses
tags rather than pretending to search.

---

## Evaluated and not used

### Disboard — declined

*Checked 2026-08-24.*

`robots.txt` is permissive for `*` and publishes
`Content-Signal: search=yes,ai-train=no,use=reference` — so the site's stated
position is that cataloguing it is fine.

The listing pages themselves are behind a Cloudflare managed challenge: an
honestly identified client gets a 403 "Just a moment..." interstitial. Reading
them would mean defeating that challenge, which this project does not do. The
permission in `robots.txt` does not change that: the operator's stated rule and
the operator's deployed gate disagree, and the gate is the one in front of us.

Revisit if Disboard publishes an API or removes the challenge.

### Top.gg — declined

*Checked 2026-08-24.*

A Cloudflare managed challenge on `robots.txt` itself — 403 before any rules
can even be read. Nothing here can be read without defeating it.

### Discadia — declined

*Checked 2026-08-24.*

`robots.txt` returns a JavaScript interstitial that sets a cookie by decrypting
an AES payload. That is an anti-bot gate in front of the file that would say
whether crawling is permitted.

### Discord Home — declined

*Checked 2026-08-24.*

`robots.txt` is permissive and publishes a sitemap, but every content page
returns a 403 challenge.

### Discord.me — declined

*Checked 2026-08-24.*

`robots.txt` permits `*` apart from `/server/join/`, `/cr/`, `/api/unit` and
`/server/article/paginate/`. Pages return 200 with no challenge, so at first
look it seemed usable.

It is not. Its category and tag listings render only the site's chrome —
rendered with a browser and given several seconds to settle, no community links
appear. The listings are loaded from `/server/article/paginate/`, which is
exactly what its own `robots.txt` disallows. The only route to its content is
the one it asked crawlers not to take.

### Discord's own server discovery — out of scope

Requires an authenticated user session. Using it would mean acting as a logged-in
account, which is exactly what this project does not do.

---

## Adding a directory

1. Fetch `https://<host>/robots.txt` with the project's real User-Agent. Record
   what it says, including any `Content-Signal`.
2. Fetch a listing page the same way. If the response is a challenge —
   `sources/directory/protections.py` knows the shapes — stop. Record it here
   as declined and move on.
3. If it is readable, add a `DirectorySite` and a `DirectoryAdapter` subclass
   under `sources/directory/`, and register it in `sources/registry.py`.
4. Match community links by URL shape rather than by CSS selector. These sites
   build class names from content hashes; a selector is stale after their next
   deploy and a path pattern is not.
5. Add the entry above, with the date it was checked.
