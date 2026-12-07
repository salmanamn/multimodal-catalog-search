#!/bin/sh
# Runs before the template is rendered (the image's entrypoint, /docker-entrypoint.d/ in order; it stops on the
# first failure). Two subscription keys, like an APIM subscription's primary and secondary (D37): each 32 to 100
# characters of [A-Za-z0-9_-] (the value lands inside a quoted nginx regular expression), and different from each
# other. An empty key would match a request that sends none. Then the folder the template is rendered into.
set -eu

check() {
  if [ "${#2}" -lt 32 ]; then
    echo "$0: $1 is missing or shorter than 32 characters" >&2
    exit 1
  fi
  if [ "${#2}" -gt 100 ]; then
    echo "$0: $1 is longer than 100 characters" >&2
    exit 1
  fi
  case $2 in
    *[!A-Za-z0-9_-]*)
      echo "$0: $1 may hold only letters, digits, '_' and '-'" >&2
      exit 1
      ;;
  esac
}

check GATEWAY_KEY_PRIMARY "${GATEWAY_KEY_PRIMARY:-}"
check GATEWAY_KEY_SECONDARY "${GATEWAY_KEY_SECONDARY:-}"
if [ "$GATEWAY_KEY_PRIMARY" = "$GATEWAY_KEY_SECONDARY" ]; then
  echo "$0: GATEWAY_KEY_PRIMARY and GATEWAY_KEY_SECONDARY must differ" >&2
  exit 1
fi
mkdir -p "${NGINX_ENVSUBST_OUTPUT_DIR:-/tmp/conf.d}"
echo "$0: two subscription keys present"
