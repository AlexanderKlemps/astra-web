#!/bin/sh
set -eu

# The official Nginx entrypoint executes this before starting Nginx. Both CNI
# dnsname (Podman 3) and Netavark/Aardvark provide DNS through resolv.conf.
# Optional arguments permit testing rendering without starting a container.
resolv_conf=${1:-/etc/resolv.conf}
output=${2:-/etc/nginx/conf.d/default.conf}
template=${3:-/etc/nginx/astra/default.conf.template}

resolvers=$(awk '$1 == "nameserver" {
    if (index($2, ":")) printf "[%s] ", $2;
    else printf "%s ", $2;
}' "$resolv_conf")
if [ -z "$resolvers" ]; then
    printf 'No DNS servers found in %s; cannot configure API discovery.\n' "$resolv_conf" >&2
    exit 1
fi
sed "s|__ASTRA_DNS_RESOLVERS__|$resolvers|g" "$template" > "$output"
