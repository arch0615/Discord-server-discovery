#!/usr/bin/env bash
#
# Prepare an Ubuntu host to run this application.
#
# Idempotent: safe to run again on a host that is already set up. It installs
# Docker, configures the firewall, creates an unprivileged service user, and
# stops there — it does not deploy the application or generate secrets. Those
# are separate decisions, and a provisioning script that quietly invents a
# database password is one whose output nobody records.
#
# Usage, as root on a fresh Ubuntu 24.04 host:
#   ./scripts/provision.sh
#
# Then follow docs/DEPLOYMENT.md.

set -Eeuo pipefail

readonly SERVICE_USER="${SERVICE_USER:-discovery}"
readonly APP_DIR="${APP_DIR:-/opt/discovery}"
readonly SSH_PORT="${SSH_PORT:-22}"

log() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
die() { printf '\033[31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "Run this as root."
command -v apt-get >/dev/null || die "This expects a Debian or Ubuntu host."

# ---------------------------------------------------------------------------
log "Updating the package index"
# ---------------------------------------------------------------------------
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get upgrade -y -qq

# ---------------------------------------------------------------------------
log "Installing packages"
# ---------------------------------------------------------------------------
apt-get install -y -qq \
    ca-certificates curl gnupg \
    ufw fail2ban \
    unattended-upgrades \
    postgresql-client \
    gettext-base

# ---------------------------------------------------------------------------
log "Installing Docker"
# ---------------------------------------------------------------------------
if ! command -v docker >/dev/null; then
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
        | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
    chmod a+r /etc/apt/keyrings/docker.gpg

    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
        > /etc/apt/sources.list.d/docker.list

    apt-get update -qq
    apt-get install -y -qq \
        docker-ce docker-ce-cli containerd.io \
        docker-buildx-plugin docker-compose-plugin
else
    echo "Docker is already installed."
fi

systemctl enable --now docker

# Docker logs are unbounded by default and will fill a disk given time.
if [[ ! -f /etc/docker/daemon.json ]]; then
    log "Bounding Docker's log files"
    mkdir -p /etc/docker
    cat > /etc/docker/daemon.json <<'JSON'
{
  "log-driver": "json-file",
  "log-opts": {
    "max-size": "50m",
    "max-file": "5"
  },
  "live-restore": true
}
JSON
    systemctl restart docker
fi

# ---------------------------------------------------------------------------
log "Creating the service user"
# ---------------------------------------------------------------------------
if ! id -u "$SERVICE_USER" >/dev/null 2>&1; then
    # No login shell: this account exists to own files and run containers.
    useradd --system --create-home --shell /usr/sbin/nologin "$SERVICE_USER"
fi
usermod -aG docker "$SERVICE_USER"

mkdir -p "$APP_DIR" "$APP_DIR/backups"
chown -R "$SERVICE_USER:$SERVICE_USER" "$APP_DIR"
# Backups hold every row in the database, including password hashes.
chmod 700 "$APP_DIR/backups"

# ---------------------------------------------------------------------------
log "Configuring the firewall"
# ---------------------------------------------------------------------------
# Deny inbound by default, then open only what has to be reachable. Notably
# NOT 5432 or 6379: the database and Redis are on the compose network and
# nothing outside the host has any business reaching them.
ufw --force reset >/dev/null
ufw default deny incoming
ufw default allow outgoing
ufw limit "${SSH_PORT}/tcp" comment 'SSH, rate limited'
ufw allow 80/tcp comment 'HTTP'
ufw allow 443/tcp comment 'HTTPS'
ufw --force enable
ufw status verbose

# Docker publishes ports by writing iptables rules that bypass ufw. The
# production compose file publishes only Nginx, so this matters less than it
# might — but a port published by accident should not become reachable
# silently.
cat > /etc/docker/daemon.json.iptables-note <<'NOTE'
Docker's published ports bypass ufw by writing directly to the DOCKER-USER
chain. docker-compose.prod.yml publishes only Nginx, on 80 and 443, which ufw
already allows. If you ever publish another port, restrict it here:

    iptables -I DOCKER-USER -p tcp --dport <port> ! -s 127.0.0.1 -j DROP
NOTE

# ---------------------------------------------------------------------------
log "Configuring fail2ban"
# ---------------------------------------------------------------------------
cat > /etc/fail2ban/jail.local <<JAIL
[DEFAULT]
bantime  = 1h
findtime = 10m
maxretry = 5
backend  = systemd

[sshd]
enabled = true
port    = $SSH_PORT
JAIL
systemctl enable --now fail2ban
systemctl restart fail2ban

# ---------------------------------------------------------------------------
log "Enabling unattended security updates"
# ---------------------------------------------------------------------------
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'CONF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
CONF

# Reboots are not automatic: this host runs a database, and an unannounced
# restart in the middle of a discovery run is worse than a delayed patch. The
# operator reboots when the file below appears.
cat > /etc/apt/apt.conf.d/51-no-auto-reboot <<'CONF'
Unattended-Upgrade::Automatic-Reboot "false";
CONF

# ---------------------------------------------------------------------------
log "Hardening SSH"
# ---------------------------------------------------------------------------
# Only if key-based access already works — locking out password login on a host
# with no authorised keys locks out the operator.
if [[ -s /root/.ssh/authorized_keys ]] || [[ -s "/home/$SUDO_USER/.ssh/authorized_keys" ]]; then
    cat > /etc/ssh/sshd_config.d/99-hardening.conf <<'CONF'
PermitRootLogin prohibit-password
PasswordAuthentication no
KbdInteractiveAuthentication no
X11Forwarding no
MaxAuthTries 3
CONF
    systemctl reload ssh || systemctl reload sshd
    echo "Password authentication disabled."
else
    echo "No authorised keys found; SSH left as it is."
    echo "Add a key and re-run this script to harden it."
fi

# ---------------------------------------------------------------------------
log "Done"
# ---------------------------------------------------------------------------
cat <<NEXT

The host is ready. It has Docker, a firewall, fail2ban, and an unprivileged
'$SERVICE_USER' user owning $APP_DIR.

Nothing has been deployed and no secrets have been generated. Next:

  1. Clone the repository into $APP_DIR
  2. Create $APP_DIR/.env from .env.example, with real secrets:
       openssl rand -base64 48   # for JWT_SECRET_KEY
       openssl rand -base64 32   # for POSTGRES_PASSWORD and REDIS_PASSWORD
  3. Follow docs/DEPLOYMENT.md

NEXT
