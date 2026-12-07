# The gateway stand-in (D37): nginx's own non-root image (uid 101), mainline, Alpine slim, pinned by digest
# (scripts/pin_images.py). It plays API Management's part on the laptop: subscription keys, a rate limit per
# subscription, a body limit, only the API's three operations, JSON errors in APIM's shape, a request id.
#
# At start the image's entrypoint runs /docker-entrypoint.d/*.sh in order: 05-check-keys.sh refuses weak or missing
# keys, then 20-envsubst-on-templates.sh renders templates/gateway.conf.template into /tmp/conf.d (a tmpfs: the root
# filesystem is read-only, D33). nginx.conf includes only that file.
FROM nginxinc/nginx-unprivileged:1.31.7-alpine-slim@sha256:a8cb0f33d51fa107c96fd2bd3a71aaf564ec131e9d2bdf8700944f0ed8b170d7
USER root
RUN apk upgrade --no-cache && rm -f /etc/nginx/conf.d/default.conf && mkdir -p /etc/nginx/templates
COPY --chmod=0644 nginx.conf /etc/nginx/nginx.conf
COPY --chmod=0644 templates/gateway.conf.template /etc/nginx/templates/gateway.conf.template
COPY --chmod=0755 05-check-keys.sh /docker-entrypoint.d/05-check-keys.sh
ENV NGINX_ENVSUBST_OUTPUT_DIR=/tmp/conf.d \
    NGINX_ENVSUBST_FILTER=^GATEWAY_KEY_
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
    CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/status-0123456789abcdef"]
USER 101
