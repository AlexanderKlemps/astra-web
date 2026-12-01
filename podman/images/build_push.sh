#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: build_push.sh [TAG] [DOCKERHUB_REPOSITORY]

Build the ASTRA base image for linux/amd64, tag it, and push it to Docker Hub.
Defaults: TAG=astra-py314-podman, DOCKERHUB_REPOSITORY=alexanderklemps/astra-web

Authenticate first with: podman login --username YOUR_DOCKERHUB_USERNAME
Run on the intended Podman host/user; Docker contexts do not select Podman.
The image contains ASTRA; DESY's redistribution terms apply.
EOF
}

if [[ "${1:-}" == --help || "${1:-}" == -h ]]; then
    usage
    exit 0
fi
if (( $# > 2 )); then
    usage >&2
    exit 2
fi

tag="${1:-astra-py314-podman}"
repository="${2:-alexanderklemps/astra-web}"
if [[ ! "$tag" =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}$ ]]; then
    printf 'Invalid image tag: %s\n' "$tag" >&2
    exit 2
fi
if [[ ! "$repository" =~ ^[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._-]*$ ]]; then
    printf 'Expected a Docker Hub repository in username/repository format: %s\n' "$repository" >&2
    exit 2
fi
command -v podman >/dev/null 2>&1 || { printf 'Podman CLI is required.\n' >&2; exit 1; }

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
local_image="localhost/astra-web-base:${tag}"
remote_image="docker.io/${repository}:${tag}"

printf 'Building %s for linux/amd64\n' "$local_image"
podman build --pull --arch amd64 \
    --file "${script_dir}/astra-web.Containerfile" \
    --tag "$local_image" \
    "$script_dir"

printf 'Tagging %s\n' "$remote_image"
podman tag "$local_image" "$remote_image"

printf 'Pushing %s\n' "$remote_image"
podman push "$remote_image"
printf 'Published %s\n' "$remote_image"
