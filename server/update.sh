#!/bin/sh
# Pulls the newest site image and restarts only if it changed.
set -e
cd /opt/foreverline
docker compose pull --quiet
docker compose up -d --remove-orphans --quiet-pull
docker image prune -f >/dev/null
