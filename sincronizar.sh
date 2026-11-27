#!/bin/bash
# Traz para cá a versão EM PRODUÇÃO (CT202 /opt/xeon-watch), sem data/ (banco) e sem webhook.env. Só lê.
set -eu
cd "$(dirname "$0")"
pct exec 202 -- tar -C /opt/xeon-watch -cf - --exclude=./data --exclude='*.env' --exclude='*.bak' --exclude=__pycache__ . | tar -xf -
bash /opt/homelab-memory/scripts/checar-segredos.sh . || echo "ATENÇÃO: revise os achados (watch.py 'token = ml_token()' é falso positivo)"
git status --short
