"""The deployment files and the settings model must agree.

A compose file names its environment variables as strings. Nothing else in the
repository connects them to the settings they are meant to fill, so a typo is
silent: the variable is set, nothing reads it, and the default applies. That is
how a production stack ends up with a development cookie policy.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from backend.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]


class _ComposeLoader(yaml.SafeLoader):
    """A loader that understands Compose's own YAML tags.

    `!override` is how a layered file replaces a list rather than appending to
    it — a plain empty list would leave the base file's published ports in
    place, which is the opposite of what the production file means. PyYAML
    rejects unknown tags, so the tag is resolved to its value here.
    """


def _passthrough(loader: yaml.Loader, node: yaml.Node) -> object:
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node)
    return loader.construct_scalar(node)


for tag in ("!override", "!reset"):
    _ComposeLoader.add_constructor(tag, _passthrough)


def _load(filename: str) -> dict:
    # ruff flags yaml.load on principle. This loader subclasses SafeLoader and
    # only adds two tags that resolve to their own values, so it constructs no
    # arbitrary objects — and the alternative, safe_load, cannot read the file.
    return yaml.load(
        (ROOT / filename).read_text(),
        Loader=_ComposeLoader,  # noqa: S506
    )


#: Variables consumed by something other than the settings model.
NON_SETTINGS = {
    # PostgreSQL's own image reads these.
    "POSTGRES_DB",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    # Read by Nginx's entrypoint, not by the application.
    "SERVER_NAME",
    # Next.js build arguments, inlined into the browser bundle.
    "NEXT_PUBLIC_API_BASE_URL",
    "NEXT_PUBLIC_APP_NAME",
    "NEXT_PUBLIC_SENTRY_DSN",
    "NEXT_PUBLIC_ENVIRONMENT",
    # Compose's own knobs, not the application's.
    "WORKER_CONCURRENCY",
    "REDIS_MAXMEMORY",
    "HTTP_PORT",
    "POSTGRES_PUBLISHED_PORT",
    "REDIS_PUBLISHED_PORT",
    "API_PUBLISHED_PORT",
    "FRONTEND_PUBLISHED_PORT",
    "WITH_BROWSER",
}


def _settings_env_names() -> set[str]:
    """Every environment variable the settings model actually reads."""
    return {name.upper() for name in Settings.model_fields}


def _environment_keys(compose: dict) -> set[str]:
    """Environment keys set on any service, plus the anchors they inherit."""
    keys: set[str] = set()

    for spec in (compose.get("services") or {}).values():
        environment = spec.get("environment") or {}
        if isinstance(environment, dict):
            keys.update(environment)
        else:
            keys.update(entry.split("=", 1)[0] for entry in environment)

    # The shared anchor, which YAML has already expanded into each service, but
    # which also appears at the top level.
    for key, value in compose.items():
        if key.startswith("x-") and isinstance(value, dict):
            keys.update(value)

    return keys


@pytest.mark.parametrize("filename", ["docker-compose.yml", "docker-compose.prod.yml"])
def test_every_environment_variable_reaches_a_setting(filename: str) -> None:
    """A variable nothing reads is a setting that silently keeps its default."""
    compose = _load(filename)

    unknown = sorted(_environment_keys(compose) - _settings_env_names() - NON_SETTINGS)

    assert unknown == [], (
        f"{filename} sets variables no setting reads: {unknown}. "
        "Either the name is wrong or it belongs in NON_SETTINGS."
    )


def test_production_forces_a_secure_cookie() -> None:
    """Over HTTPS behind the proxy, the session cookie must not travel plainly."""
    compose = _load("docker-compose.prod.yml")
    api = compose["services"]["api"]["environment"]

    assert api["AUTH_COOKIE_SECURE"] == "true"
    assert api["AUTH_COOKIE_SAMESITE"] == "strict"
    assert api["APP_ENV"] == "production"


def test_production_publishes_only_the_proxy() -> None:
    """A database published with a default password is how this goes wrong."""
    compose = _load("docker-compose.prod.yml")

    published = {
        name: spec.get("ports")
        for name, spec in compose["services"].items()
        if spec.get("ports")
    }

    assert set(published) == {"nginx"}, f"Also published: {sorted(published)}"


def test_production_requires_its_secrets() -> None:
    """`:?` makes compose refuse to start rather than fall back to a default."""
    text = (ROOT / "docker-compose.prod.yml").read_text()

    for secret in ("JWT_SECRET_KEY", "POSTGRES_PASSWORD", "REDIS_PASSWORD"):
        assert re.search(rf"\$\{{{secret}:\?", text), (
            f"{secret} has no `:?` guard, so the stack would start without it"
        )


def test_the_frontend_is_built_same_origin_in_production() -> None:
    """The httpOnly cookie only works because the API is the same site.

    Empty, not "/api". Every call site already asks for a path beginning
    `/api`, so a base of "/api" yields `/api/api/auth/login` and 404s on every
    request. That shipped here and was only caught when the stack was first
    opened from another machine.
    """
    compose = _load("docker-compose.prod.yml")
    args = compose["services"]["frontend"]["build"]["args"]

    assert args["NEXT_PUBLIC_API_BASE_URL"] == ""


def test_the_api_base_url_never_carries_a_path() -> None:
    """It is an origin. A path on it is duplicated onto every request."""
    import re
    from pathlib import Path as _Path

    root = _Path(__file__).resolve().parents[2]
    offenders: list[str] = []

    for name in (
        "docker-compose.yml",
        "docker-compose.prod.yml",
        "docker/frontend.Dockerfile",
        ".github/workflows/ci.yml",
    ):
        for line_no, line in enumerate((root / name).read_text().splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            match = re.search(r"NEXT_PUBLIC_API_BASE_URL[:=]\s*(\S*)", line)
            if not match:
                continue
            value = match.group(1).strip("\"'")
            # ${VAR:-default} is checked through its default; a bare $VAR just
            # forwards a value defined elsewhere, which this already checks
            # wherever it is actually set.
            if value.startswith("${") and ":-" in value:
                value = value.split(":-", 1)[1].rstrip("}")
            elif value.startswith("$"):
                continue
            if value and not value.startswith("http"):
                offenders.append(f"{name}:{line_no} -> {value!r}")

    assert offenders == [], (
        "NEXT_PUBLIC_API_BASE_URL must be an origin or empty, never a path: "
        + "; ".join(offenders)
    )


def test_the_nginx_template_is_mounted_where_the_image_reads_it() -> None:
    """The image runs envsubst over /etc/nginx/templates and nowhere else."""
    compose = _load("docker-compose.prod.yml")
    volumes = compose["services"]["nginx"]["volumes"]

    assert any(v.startswith("./nginx/templates:/etc/nginx/templates") for v in volumes)
    # And the snippet must NOT land in conf.d, where it would be included as a
    # config file and rejected — it holds only proxy_set_header directives.
    assert any(v.startswith("./nginx/snippets:/etc/nginx/snippets") for v in volumes)


def test_the_proxy_splits_the_paths_the_frontend_expects() -> None:
    """/api to FastAPI and everything else to Next, on one origin."""
    template = (ROOT / "nginx" / "templates" / "app.conf.template").read_text()

    assert "location /api/ {" in template
    assert "proxy_pass http://api;" in template
    assert "location / {" in template
    assert "proxy_pass http://frontend;" in template


def test_every_proxied_location_forwards_the_client_context() -> None:
    """A location that forgets these makes the app see only the proxy."""
    snippet = (ROOT / "nginx" / "snippets" / "proxy-common.conf").read_text()

    for header in ("X-Forwarded-For", "X-Forwarded-Proto", "X-Request-ID", "Host"):
        assert header in snippet

    template = (ROOT / "nginx" / "templates" / "app.conf.template").read_text()
    proxied = template.count("proxy_pass http://")
    included = template.count("include /etc/nginx/snippets/proxy-common.conf;")

    assert included == proxied, (
        f"{proxied} locations proxy but only {included} include the common headers"
    )
