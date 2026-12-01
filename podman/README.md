# ASTRA Web API with Podman

This directory ports the Docker setup without changing its files. ASTRA stays
in the base image. Python 3.14, locked uv dependencies, Open MPI 4.0.7, API
concurrency limits, health checks, and the production `/astra/` prefix remain.

Runtime target: **Linux amd64, Podman 4.9 or newer, and podman-compose 1.6.0
or newer**. The helper checks both versions. The Podman 3.4.4 / Buildah 1.23.1
installation previously reported on `black` needs upgrading before running this
stack: the newer Compose provider generates per-network alias syntax not covered
by that older engine's documented interface. Merely upgrading podman-compose is
not sufficient. The Containerfiles avoid newer BuildKit-only build features,
but this is not a claim of runtime support for Podman 3.4.4. The development
profile selects `podman-compose` explicitly through `PODMAN_COMPOSE_PROVIDER`,
so `podman compose` uses it even when Docker Compose is also installed.

This port has not been built or deployed as part of its preparation. Validate
MPI, DNS, replicas, writable storage and service recovery on the target host
before switching production traffic.

## Differences from Docker

- `api.Containerfile` uses a separate dependency stage, without BuildKit mounts
  or `COPY --chmod`, for compatibility with the older Buildah. uv and its cache
  stay out of the final image. Images use fully qualified registry names.
- `nginx.Containerfile` installs a startup script that renders its upstream DNS
  resolver from `/etc/resolv.conf`. It handles IPv4 and IPv6 DNS addresses and
  retains dynamic resolution of `api:8080`, including replacement replicas.
  Nginx must be >= 1.27.3; the default is the official stable Alpine image.
- Production logs use **journald**. Retention is controlled by host journald
  settings, not Docker's `local` log-driver rotation options.
- Memory is limited through `mem_limit`. There is no CPU quota, because the
  reported host does not delegate a CPU controller. Application job/MPI limits
  still apply per API process.
- Containers use a bridge network, **not a shared Podman pod**, so multiple API
  replicas can each listen on 8080. Only Nginx publishes a production host port.
- Project names, ports and volume defaults are separate from Docker. The root
  `.containerignore` excludes credentials, profiles, local data and caches from
  build contexts. Podman uses it in preference to `.dockerignore`.

## Host and credentials

Run commands from the repository root **on the intended Podman host**, as the
user who will own the containers and volume. With Podman this is a separate
storage namespace for each user, and another one for `sudo podman`.

`DOCKER_HOST` and `DOCKER_CONTEXT` do not select a Podman host. The helper clears
these and Docker's Compose file/project selection. Podman's own
`CONTAINER_HOST` / `CONTAINER_CONNECTION` can select remote operation; leave
these unset for the local-host workflow documented here. On `black`, use SSH to
log in and run the helper there. Remote builds and remote development bind
mounts have not been validated for the older runtime.

Check prerequisites:

```bash
podman --version
podman-compose --version
podman info
```

If Ubuntu 22.04 has no `podman-compose` package, install the provider using pipx:

```bash
pipx install 'podman-compose==1.6.0'
pipx ensurepath
```

Ensure `~/.local/bin` is ahead of any older `/usr/bin/podman-compose` on PATH.
Service discovery requires container-name/alias resolution on the bridge
network. With Netavark, ensure Aardvark DNS is installed and enabled. A legacy
CNI host instead needs the dnsname plugin. Ubuntu 22.04 packages this as
`golang-github-containernetworking-plugin-dnsname`, but installing the plugin
alone does not upgrade its older Podman engine.

Copy and edit the relevant profile:

```bash
cp podman/development.env.example podman/development.env
cp podman/production.env.example podman/production.env
```

Local `podman/*.env` files are excluded from Git and build contexts. Set
`ASTRA_API_KEY` to your secret. Development uses the shell profile workflow
below. `env_profiles/podman-development.env` loads `podman/development.env`,
so there is a single settings file to edit. The loader unsets remote Podman
selectors; the settings select Compose's files, provider and project and clear
Docker selectors. Loading it also exports its API key and capacity settings
into the current shell.

The optional `compose.sh` helper still reads profiles via `--env-file` without
sourcing them, and selects its files and project explicitly. It clears exported
Docker-era runtime settings, including `ASTRA_HTTP_PORT` and `ASTRA_DATA_VOLUME`.
Put helper overrides in the Podman profile; an exported `ASTRA_API_KEY` takes
precedence over that file's key.

Use `ASTRA_PODMAN_ENV_FILE=/absolute/path/profile.env` to select another profile,
and `ASTRA_PODMAN_PROJECT` to explicitly override the default project name.
Configuration output may contain the API key; do not publish it.

## Images

The API build requires an ASTRA/MPI base image containing Python 3.14. The
default is a local image built from this repository:

```text
localhost/astra-web-base:py314
```

The base recipe uses the Linux executables linked from the
[ASTRA website](https://mpy.desy.de/astra/). DESY's serial and parallel downloads
are both named `Astr.Astra`; their distinct URLs are saved as `astra` and
`parallel_astra` under `/opt/astra`. `generato.generator` is saved as
`/opt/astra/generator`. The API invokes these installed names.

Before the first Compose startup, build this base once as the same Podman user
who will run the API. From the repository root:

```bash
podman build --arch amd64 \
  -f podman/images/astra-web.Containerfile \
  -t localhost/astra-web-base:py314 \
  podman/images
```

The development and production examples already select that tag:

```dotenv
ASTRA_BASE_IMAGE=localhost/astra-web-base:py314
```

Compose builds the API image but does not build this separately maintained base
automatically. If the base is absent, the API build may try to pull it and fail.
After changing the selected base tag, reload the shell profile so an exported
old `ASTRA_BASE_IMAGE` does not override the edited file.

To reuse a published compatible base, set `ASTRA_BASE_IMAGE` to its actual
registry/repository/tag and pull it into the selected Podman user's storage.
The previously suggested `astra-py314-2026-10-09` Docker Hub tag is not published.
Docker-built images are not automatically available in Podman's storage, and a
Python 3.12 base is incompatible with this project's lockfile.

To build, tag and push a base image to Docker Hub:

```bash
podman login docker.io
./podman/images/build_push.sh astra-py314-podman yourname/astra-web
```

The helper runs the selected Podman client; it does not invoke Docker, alter
Docker contexts, deploy applications, or update `latest`. The image includes
ASTRA, so the existing DESY redistribution terms still apply.

To reuse a locally built API/proxy image without building in Podman, export it
from Docker and load it into Podman, then tag it as
`localhost/astra-web-api:podman` or `localhost/astra-web-nginx:podman`. The proxy
must contain this port's DNS-rendering script/template; an old Docker proxy
with hardcoded `127.0.0.11` is not compatible. No automatic image transfer is
performed.

## Development

Default project: `astra-podman-development`; URL: `http://localhost:8082/docs`.
The application and `data/` are bind-mounted from this checkout. Build the base
once as described above, then create the local data directories and load the
development profile from the repository root:

```bash
mkdir -p data/generator data/simulation
envload podman-development
podman compose config --quiet
podman compose up -d
podman compose logs -f api
```

`envload` is the existing shell function that loads `env_profiles/<name>.env`
with automatic export enabled. If that function is unavailable, use this
instead; no shell startup-file changes are needed:

```bash
set -a
source env_profiles/podman-development.env
set +a
podman compose up -d
```

`COMPOSE_FILE` selects `podman/podman-compose.yml` and its development override;
`COMPOSE_PROJECT_NAME` selects the development project. With the base available,
a missing API image is built during the first `up`. After changing the Containerfile or dependencies,
use `podman compose up -d --build`. Application source changes use auto-reload
and do not need an image rebuild. Stop this project with `podman compose down`.
Keep this profile loaded when issuing subsequent Compose commands; use another
terminal or reload the appropriate profile when switching to Docker.

Development requests use `http://localhost:8082/`, without the production
`/astra/` prefix. No external data volume or Nginx service is required.

File watching is enabled only in development. On SELinux-enforcing hosts, adapt
labels for bind mounts as appropriate. The reported Ubuntu host has SELinux
disabled.

## Production trial and existing data

Default project: `astra-podman-production`; port: **127.0.0.1:8081**.
Default volume: **astra-podman-data**, declared external. Provision it explicitly
in the same Podman user/connection used by Compose:

```bash
podman volume create astra-podman-data
podman volume inspect astra-podman-data
```

A Docker volume named `astra_data` is **not** a Podman volume. The most recent
troubleshooting identified the desired data at:

```text
/media/alex/hdd/astra_data/_data
```

The system Docker volume instead pointed at
`/media/alex/hdd/docker/volumes/astra_data/_data`. Verify which directory contains
your expected `generator/` and `simulation/` contents before any migration.

For existing data, use a consistent backup/archive and restore into a separate
Podman volume. Block new submissions and let active jobs finish before making
the backup, or stop the application for the copy. For example, with a prepared
`/path/to/astra-data.tar` containing the generator/simulation directories:

```bash
podman run --rm -i \
  -v astra-podman-data:/restore \
  docker.io/library/alpine:3.22 \
  tar --no-same-owner -xpf - -C /restore < /path/to/astra-data.tar
```

Run this only against the intended restore volume. The rootless container maps
file ownership into its user's namespace. Verify writes and compare restored
content before changing live traffic. Do not run both engines against the same
writable simulation directory. Existing source data is not altered by this port.

With the profile and data ready:

```bash
./podman/compose.sh production config
./podman/compose.sh production build
./podman/compose.sh production up -d
./podman/compose.sh production ps
./podman/compose.sh production logs --tail=50 api nginx
```

If loading prebuilt compatible images, skip `build` and use `up -d --no-build`.
The helper uses two explicit Compose files, so development port/bind mounts
cannot be merged into production accidentally through an old `COMPOSE_FILE`.

Check from the Podman host:

```bash
curl --fail http://127.0.0.1:8081/astra/healthz
curl --fail http://127.0.0.1:8081/astra/openapi.json
```

Swagger: `http://127.0.0.1:8081/astra/docs`. For remote access, use an SSH tunnel
or a TLS proxy. Set `ASTRA_HTTP_BIND` in the Podman profile to a private interface
if direct trusted-network access is needed. The REST request base URL is
`http://HOST:8081/astra/` for that binding.

Nginx waits for healthy API startup. API health checks only test responsiveness;
they do not certify MPI execution or disk capacity. Health checks depend
on host runtime/systemd integration; inspect their status on the target host
rather than relying only on the Compose command's exit status. If necessary,
`podman healthcheck run CONTAINER_NAME` runs a check manually.

Tune replicas, memory, job count and MPI processes from measured workloads. Two
replicas, one job each and one MPI rank per job are the conservative defaults.
There is no assumed performance equivalence between rootless engines.

## Startup after logout/reboot

For persistent rootless production, enable lingering for the owning user and
configure startup with the host's service-management policy. Choose systemd units or Quadlet files supported by the installed version;
the old Podman 3.4 installation predates Quadlet. A Compose restart policy alone should not be treated as a verified
reboot-start mechanism. No host services are installed or modified by these files.

## Target-host acceptance checks

- Read and write a restored particle distribution and simulation result.
- Run a serial ASTRA simulation, then an MPI simulation; inspect `run.err`.
- Exercise concurrent jobs and the configured overload response.
- Verify all API replicas share the same volume and resolve under `api`.
- Replace/scale API containers and confirm Nginx finds the new addresses.
- Check health status, memory limits, logs, and recovery after logout/reboot.

## References

- [Podman 3.4 build reference](https://docs.podman.io/en/v3.4.4/markdown/podman-build.1.html)
- [Podman 3.4 runtime reference](https://docs.podman.io/en/v3.4.4/markdown/podman-run.1.html)
- [podman-compose](https://github.com/containers/podman-compose)
- [Ubuntu CNI DNS plugin](https://packages.ubuntu.com/jammy/golang-github-containernetworking-plugin-dnsname)
