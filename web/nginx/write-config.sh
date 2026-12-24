#!/bin/sh
# Tells the page where NATS is. The password belongs to the read-only `web` user, and everyone who
# can open the page can see it. It is written at start, so it is never part of the image.
set -eu
: "${NATS_WEBSOCKET_URL:?}" "${NATS_WEB_PASSWORD:?}"

json_string() { printf '"%s"' "$(printf '%s' "$1" | sed 's/[\\"]/\\&/g')"; }

mkdir -p /tmp/config
printf '{"natsUrl":%s,"password":%s}\n' \
  "$(json_string "$NATS_WEBSOCKET_URL")" "$(json_string "$NATS_WEB_PASSWORD")" \
  >/tmp/config/config.json
