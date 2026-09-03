"""Starter keyword library.

Drawn from the specification's keyword examples (sections 8, 34, and 35) and
the occupation use cases UC-69 to UC-73. This is a starting point, not a final
answer: the whole point of the keywords admin is that an operator refines these
against what discovery actually turns up (use cases UC-67, UC-68).

Community and Discord keywords are shared across every occupation — they are
what turn an occupation term into a community search.
"""

from __future__ import annotations

from backend.core.enums import KeywordType

# Terms that make a query look for a community rather than a definition.
COMMUNITY_KEYWORDS: tuple[str, ...] = (
    "community",
    "workers",
    "employees",
    "staff",
    "crew",
    "breakroom",
    "coworkers",
    "shift",
)

# Terms that point the search at Discord specifically.
DISCORD_KEYWORDS: tuple[str, ...] = (
    "discord",
    "discord server",
    "discord community",
    "discord.gg",
)

#: occupation name -> {keyword type -> terms}
KEYWORD_LIBRARY: dict[str, dict[KeywordType, tuple[str, ...]]] = {
    "Warehouse Worker": {
        KeywordType.PRIMARY: (
            "warehouse worker",
            "warehouse workers",
            "warehouse employee",
            "fulfillment associate",
            "warehouse associate",
        ),
        KeywordType.RELATED: (
            "distribution center",
            "fulfillment center",
            "forklift",
            "inventory",
            "picker",
            "packer",
            "shipping",
            "receiving",
            "night shift warehouse",
        ),
        KeywordType.INDUSTRY: ("logistics", "supply chain", "3pl"),
        KeywordType.COMPANY: ("amazon", "ups", "fedex", "dhl", "xpo", "target dc"),
    },
    "Material Handler": {
        KeywordType.PRIMARY: ("material handler", "material handlers"),
        KeywordType.RELATED: ("forklift operator", "pallet jack", "loader", "unloader"),
        KeywordType.INDUSTRY: ("logistics", "warehousing"),
    },
    "Retail Sales Associate": {
        KeywordType.PRIMARY: (
            "retail worker",
            "retail workers",
            "retail employee",
            "sales associate",
            "store employee",
        ),
        KeywordType.RELATED: ("shop floor", "retail jobs", "customer service"),
        KeywordType.INDUSTRY: ("retail",),
        KeywordType.COMPANY: (
            "walmart",
            "target",
            "costco",
            "best buy",
            "home depot",
            "lowes",
        ),
    },
    "Cashier": {
        KeywordType.PRIMARY: ("cashier", "cashiers", "checkout staff"),
        KeywordType.RELATED: ("register", "point of sale", "front end"),
        KeywordType.INDUSTRY: ("retail", "grocery"),
    },
    "Grocery Clerk": {
        KeywordType.PRIMARY: ("grocery worker", "grocery clerk", "supermarket employee"),
        KeywordType.RELATED: ("deli", "produce", "stocking", "supermarket"),
        KeywordType.INDUSTRY: ("grocery",),
        KeywordType.COMPANY: ("kroger", "safeway", "aldi", "publix", "trader joes"),
    },
    "Stock Clerk": {
        KeywordType.PRIMARY: ("stock associate", "stock clerk", "stocker"),
        KeywordType.RELATED: ("overnight stocking", "backroom", "replenishment"),
        KeywordType.INDUSTRY: ("retail",),
    },
    "Packaging Worker": {
        KeywordType.PRIMARY: ("packaging worker", "packaging operator"),
        KeywordType.RELATED: ("production line", "packing line", "labeling"),
        KeywordType.INDUSTRY: ("manufacturing", "food production"),
    },
    "Production Worker": {
        KeywordType.PRIMARY: ("production worker", "production associate", "factory worker"),
        KeywordType.RELATED: ("assembly line", "machine operator", "plant floor"),
        KeywordType.INDUSTRY: ("manufacturing",),
    },
    "Nursing Assistant": {
        KeywordType.PRIMARY: (
            "cna",
            "certified nursing assistant",
            "nursing assistant",
            "patient care technician",
        ),
        KeywordType.RELATED: ("long term care", "nursing home", "caregiver", "pct"),
        KeywordType.INDUSTRY: ("healthcare",),
    },
    "Home Health Aide": {
        KeywordType.PRIMARY: ("home health aide", "hha", "personal care aide"),
        KeywordType.RELATED: ("caregiver", "in home care", "home care"),
        KeywordType.INDUSTRY: ("healthcare", "home care"),
    },
    "Restaurant Server": {
        # Not the bare word "server". Every record in this corpus is a Discord
        # *server*, so it matched almost everything and at primary weight — one
        # gaming community scored 100 for "occupation +35 (server)". It gave
        # this occupation more than twice the links of any other, all wrong.
        # The four terms left say the job rather than the medium.
        KeywordType.PRIMARY: (
            "restaurant server",
            "waiter",
            "waitress",
            "restaurant worker",
        ),
        KeywordType.RELATED: ("tips", "front of house", "bartender", "food service"),
        KeywordType.INDUSTRY: ("restaurant", "hospitality"),
        KeywordType.COMPANY: ("olive garden", "applebees", "chilis", "dennys"),
    },
    "Hotel Housekeeping Staff": {
        KeywordType.PRIMARY: ("hotel housekeeping", "room attendant", "housekeeper"),
        KeywordType.RELATED: ("hotel worker", "hospitality staff", "turndown"),
        KeywordType.INDUSTRY: ("hotel", "hospitality"),
        KeywordType.COMPANY: ("marriott", "hilton", "hyatt"),
    },
    "Parking Attendant": {
        KeywordType.PRIMARY: ("parking attendant", "valet"),
        KeywordType.RELATED: ("parking garage", "valet parking"),
        KeywordType.INDUSTRY: ("hospitality", "parking"),
    },
}
