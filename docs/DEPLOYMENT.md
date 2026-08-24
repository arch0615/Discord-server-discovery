# Deployment

Running this on a server, and what to do when something goes wrong.

Assumes an Ubuntu 24.04 host with a domain pointed at it. Two CPUs and 4 GB of
memory is enough for a single-tenant install; the browser-rendering container is
what makes memory rather than CPU the binding constraint.

---

## 1. Prepare the host

```bash
git clone <repository> /tmp/discovery && cd /tmp/discovery
sudo ./scripts/provision.sh
```

That installs Docker, configures ufw to allow only SSH, HTTP and HTTPS, enables
fail2ban and unattended security updates, and creates an unprivileged
`discovery` user owning `/opt/discovery`.

It deliberately does **not** generate secrets or deploy anything. A script that
invents a database password is one whose output nobody records.

Note what it does not open: 5432 and 6379 are never reachable from outside the
host. The database and Redis live on the compose network, and the production
compose file does not publish them.

---

## 2. Configure

```bash
sudo -u discovery git clone <repository> /opt/discovery
cd /opt/discovery
sudo -u discovery cp .env.example .env
```

Generate real secrets — do not reuse the examples:

```bash
openssl rand -base64 48   # JWT_SECRET_KEY
openssl rand -base64 32   # POSTGRES_PASSWORD
openssl rand -base64 32   # REDIS_PASSWORD
```

The values that must be set, and what happens if they are not:

| Variable | Why it matters |
|---|---|
| `JWT_SECRET_KEY` | Signs sessions. The application refuses to start in production without one, because a key that changes on restart logs every operator out and a guessable one is worse. |
| `POSTGRES_PASSWORD` | Compose refuses to start without it rather than falling back to the development default. |
| `REDIS_PASSWORD` | Same. Redis holds rate-limit state and daily quotas. |
| `SERVER_NAME` | The hostname Nginx serves. Requests on any other are closed without a response. |
| `APP_ENV=production` | Turns on the validators that refuse an insecure cookie and an empty signing key. |

API keys are all optional. A source without credentials reports itself
unconfigured on the Sources page and a discovery run refuses to start with a
readable message, rather than running and finding nothing.

Lock the file down — it holds every secret the application has:

```bash
sudo chmod 600 /opt/discovery/.env
sudo chown discovery:discovery /opt/discovery/.env
```

---

## 3. Deploy

```bash
cd /opt/discovery
sudo -u discovery docker compose \
  -f docker-compose.yml -f docker-compose.prod.yml \
  up -d --build
```

Migrations run as a one-shot `migrate` service that everything else waits on,
so there is no separate step and no race between replicas.

Create the first account — there is no public sign-up:

```bash
sudo -u discovery docker compose exec api \
  python scripts/create_user.py --email you@example.com --role admin
```

The password is prompted for rather than passed as an argument, so it does not
land in shell history or a process listing.

Optionally load the reference data and some sample rows to confirm the screens
work:

```bash
sudo -u discovery docker compose exec api python scripts/seed.py
sudo -u discovery docker compose exec api python scripts/seed_demo.py
```

`seed_demo.py` inserts fabricated communities so a fresh install is not an empty
dashboard. Remove them once real data arrives:
`python scripts/seed_demo.py --clear`.

---

## 4. TLS

The stack serves plain HTTP by default, because shipping a config that refuses
to start without certificate files nobody has is worse than one that works
behind whatever terminates TLS in front of it.

To terminate TLS on this host:

```bash
sudo apt-get install -y certbot
sudo certbot certonly --standalone -d discovery.example.com
sudo mkdir -p /opt/discovery/nginx/certs
sudo cp /etc/letsencrypt/live/discovery.example.com/{fullchain,privkey}.pem \
  /opt/discovery/nginx/certs/
```

Then copy `nginx/tls.conf.example` into the server block in
`nginx/templates/app.conf.template`, uncomment the `443` port and the `certs`
volume in `docker-compose.prod.yml`, and restart Nginx.

Two things worth knowing before enabling HSTS: a browser that has seen the
header will refuse plain HTTP to this host for the stated period, and there is
no way to withdraw it early. Enable it only once TLS is known to work. And the
ACME challenge path must stay reachable over HTTP or renewal fails.

---

## 5. Backups

```bash
sudo -u discovery crontab -e
```

```cron
17 3 * * * cd /opt/discovery && ./scripts/backup.sh >> /var/log/discovery-backup.log 2>&1
```

`scripts/backup.sh` dumps the database, then **restores the dump into a scratch
database and counts the rows** before keeping it. A backup nobody has restored
is a hope, not a backup — this way a corrupt or truncated dump fails on an
ordinary Tuesday rather than on the day it is needed.

It also refuses to prune down to zero backups, whatever the retention says: a
wrong clock or a mistyped retention should not be able to delete everything.

To restore:

```bash
gunzip -c backups/workforce-20260824-031701.sql.gz \
  | docker compose exec -T postgres psql -U workforce -d workforce
```

The dumps are taken with `--clean --if-exists`, so this works over an existing
database without dropping it first — which is what a restore under pressure
needs.

Copy them off the host. A backup on the same disk as the database survives a
mistake but not a failure.

---

## 6. Checking it works

```bash
curl -f http://SERVER_NAME/healthz              # Nginx itself
curl -f http://SERVER_NAME/api/health           # the API through the proxy
docker compose ps                               # every service healthy
docker compose logs -f --tail=100 worker
```

`/healthz` is answered by Nginx without touching an upstream, so it
distinguishes "the proxy is down" from "the application is down".
`/api/health` is deliberately dependency-free for the same reason: a database
outage should not make the container look dead and get restarted into a crash
loop while the database is what needs attention.

Logs are JSON, one object per line, and every line carries the request or job
it belongs to:

```bash
# Everything that happened during discovery run 7
docker compose logs --no-log-prefix api worker | jq 'select(.job_id == 7)'

# One request, end to end
docker compose logs --no-log-prefix nginx api | jq 'select(.request_id == "abc123")'
```

---

## When something is wrong

**A discovery run finds nothing.** Look at the pipeline funnel on the run's
page: it shows where the numbers stopped. Queries but no results means the
search provider returned nothing or is rate limited — check the Sources page.
Results but no pages means robots.txt refused the crawl, which is recorded per
URL in the crawler log. Pages but no invites means the pages genuinely had none.

**A directory produces nothing.** Expected for several of them. See
`docs/SOURCES.md`: Disboard, Top.gg, Discadia and Discord Home all serve
anti-bot challenges, and this project does not work around one. The Sources
page says which are actually usable.

**Jobs stay queued.** Nothing is consuming their queue. `docker compose ps`
will show which worker is down; each queue is consumed by exactly one service
and a test enforces that mapping.

**Everything is slow.** The worker containers have memory limits, and the
directory container holds a browser. `docker stats` shows which is at its
ceiling.

**The API will not start in production.** Almost always a refused setting
rather than a crash: an empty or short `JWT_SECRET_KEY`, or a cookie
configuration that is not secure. The message says which.

---

## Updating

```bash
cd /opt/discovery
sudo -u discovery ./scripts/backup.sh          # before, not after
sudo -u discovery git pull
sudo -u discovery docker compose \
  -f docker-compose.yml -f docker-compose.prod.yml \
  up -d --build
```

Migrations run automatically as part of the deploy. If one fails the `migrate`
service exits non-zero and the services depending on it do not start, which
leaves the previous containers running rather than starting new ones against a
half-migrated database.

To roll a migration back:

```bash
sudo -u discovery docker compose run --rm migrate alembic downgrade -1
```

Every migration in this repository has a tested downgrade path; CI applies them
from empty, reverses them all, and reapplies them on every run.
