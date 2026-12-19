#!/usr/bin/env bash
# Fresh dedicated Ubuntu 24.04 VM only. Run from the extracted project directory.
set -euo pipefail
domain=${1:?Supply the site DNS hostname}
[[ "$domain" =~ ^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$ ]] || exit 2
[[ $EUID == 0 && -f pyproject.toml ]] || exit 2
if [[ -f /etc/caddy/Caddyfile && ! -f /etc/systemd/system/trace.service ]]; then
 echo "Existing Caddy configuration found. Use a dedicated VM."; exit 1
fi
apt-get update
apt-get install -y python3-venv docker.io caddy
systemctl enable --now docker
id trace >/dev/null 2>&1 || useradd --system --create-home --groups docker trace
install -d -o trace -g trace /var/lib/trace
python3 -m venv /opt/trace
/opt/trace/bin/pip install --upgrade --force-reinstall .
cat >/etc/systemd/system/trace.service <<UNIT
[Unit]
Description=Trace investigation server
After=docker.service network-online.target
Requires=docker.service
[Service]
User=trace
Environment=TRACE_HOST=$domain
Environment=DEBUGAGENT_HOME=/var/lib/trace
Environment=PYTHONUNBUFFERED=1
WorkingDirectory=/var/lib/trace
ExecStart=/opt/trace/bin/uvicorn debugagent.api:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips 127.0.0.1 --workers 1 --no-access-log
Restart=on-failure
UMask=0022
[Install]
WantedBy=multi-user.target
UNIT
cat >/etc/caddy/Caddyfile <<SITE
$domain {
 request_body {
  max_size 128KB
 }
 reverse_proxy 127.0.0.1:8000
}
SITE
caddy validate --config /etc/caddy/Caddyfile
systemctl daemon-reload
systemctl enable trace caddy
systemctl restart trace caddy
echo "Check https://$domain/api/health once TLS is issued."
