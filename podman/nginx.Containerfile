ARG NGINX_IMAGE=docker.io/library/nginx:stable-alpine
FROM ${NGINX_IMAGE}

COPY config/nginx.conf /etc/nginx/nginx.conf
COPY config/timeout.conf /etc/nginx/conf.d/timeout.conf
COPY podman/config/default.conf.template /etc/nginx/astra/default.conf.template
COPY podman/entrypoint.d/19-astra-resolver.sh /docker-entrypoint.d/19-astra-resolver.sh
RUN chmod 755 /docker-entrypoint.d/19-astra-resolver.sh
