#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'USAGE'
Usage: ./podman/compose.sh development|production [COMPOSE_COMMAND ...]

Uses podman-compose with explicit project and Compose files, independently of
Docker profiles/contexts. With no command, validates configuration without printing
secrets. Explicit config output can contain secrets.
Set ASTRA_PODMAN_ENV_FILE to select another environment file.
Set ASTRA_PODMAN_PROJECT to override the isolated astra-podman-<profile> project.
Run on the intended Podman host as the user who owns the images and volumes.
The profile supplies runtime settings; exported ASTRA_API_KEY is also accepted.
USAGE
}
if [[ ${1:-} == --help || ${1:-} == -h ]]; then
    usage
    exit 0
fi
profile=${1:-}
case "$profile" in development|production) ;; *) usage >&2; exit 2 ;; esac
shift
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
project_root="$(cd -- "$script_dir/.." && pwd)"
env_file=${ASTRA_PODMAN_ENV_FILE:-$script_dir/$profile.env}
[[ -f "$env_file" ]] || {
    printf 'Missing profile: %s. Copy podman/%s.env.example and edit it first.\n' "$env_file" "$profile" >&2
    exit 1
}
command -v podman-compose >/dev/null 2>&1 || {
    printf 'Install podman-compose 1.6.0 or newer (for example, with pipx).\n' >&2
    exit 1
}
version_output=$(podman-compose version 2>&1) || {
    printf '%s\n' "$version_output" >&2
    exit 1
}
if [[ "$version_output" =~ podman-compose[[:space:]]version:?[[:space:]]([0-9]+)\.([0-9]+) ]] \
    && (( BASH_REMATCH[1] > 1 || (BASH_REMATCH[1] == 1 && BASH_REMATCH[2] >= 6) )); then
    :
else
    printf 'podman-compose >= 1.6.0 is required; check which executable is on PATH.\n' >&2
    exit 1
fi
engine_output=$(podman --version 2>&1) || {
    printf '%s\n' "$engine_output" >&2
    exit 1
}
if [[ "$engine_output" =~ podman[[:space:]]version[[:space:]]([0-9]+)\.([0-9]+) ]] \
    && (( BASH_REMATCH[1] > 4 || (BASH_REMATCH[1] == 4 && BASH_REMATCH[2] >= 9) )); then
    :
else
    printf 'Podman >= 4.9 is required for this Compose port. Podman 3.4 on black needs an upgrade before deployment.\n' >&2
    exit 1
fi
# Freeze relative paths before changing cwd; never source a credentials file.
if [[ "$env_file" != /* ]]; then env_file="$PWD/$env_file"; fi
cd -- "$project_root"
# Old Docker COMPOSE_FILE/project values must not select Docker files or collide
# with the running Docker deployment. Explicit arguments take priority.
unset COMPOSE_FILE COMPOSE_PROJECT_NAME DOCKER_HOST DOCKER_CONTEXT
# Prevent an exported Docker profile from overriding the Podman trial's port,
# storage or capacity. Put runtime overrides in the selected Podman env file.
unset ASTRA_BASE_IMAGE ASTRA_DATA_VOLUME ASTRA_API_REPLICAS ASTRA_API_MEMORY \
    ASTRA_MAX_CONCURRENT_JOBS ASTRA_MAX_MPI_PROCESSES ASTRA_HTTP_BIND ASTRA_HTTP_PORT \
    ASTRA_DEV_HTTP_BIND ASTRA_DEV_HTTP_PORT
if (( $# == 0 )); then set -- config --quiet; fi
exec podman-compose --in-pod=false --env-file "$env_file" \
    -p "${ASTRA_PODMAN_PROJECT:-astra-podman-$profile}" \
    -f "$script_dir/podman-compose.yml" \
    -f "$script_dir/podman-compose.$profile.yml" "$@"
