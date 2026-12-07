# The site itself is built by generator/generate.py into ./dist before this runs
# (see .github/workflows/build.yml).
FROM caddy:2.8-alpine
COPY docker/Caddyfile /etc/caddy/Caddyfile
COPY dist /srv
RUN caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
