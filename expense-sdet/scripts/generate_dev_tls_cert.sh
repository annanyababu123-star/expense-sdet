#!/bin/bash
# Generates a self-signed TLS certificate for LOCAL TESTING ONLY.
# Browsers will show a security warning for self-signed certs - that's
# expected and fine for local dev. Never use a self-signed cert in
# production; use a real cert (e.g. via Let's Encrypt / Certbot) instead,
# and in practice, most deployments terminate TLS at a reverse proxy
# (nginx, Caddy, a cloud load balancer) rather than at uvicorn directly.

set -e
mkdir -p certs
openssl req -x509 -newkey rsa:2048 -nodes \
  -keyout certs/key.pem \
  -out certs/cert.pem \
  -days 365 \
  -subj "/CN=localhost"

echo ""
echo "Generated certs/key.pem and certs/cert.pem"
echo ""
echo "Run the API with HTTPS locally:"
echo "  ENFORCE_HTTPS=true uvicorn app.main:app --ssl-keyfile certs/key.pem --ssl-certfile certs/cert.pem"
