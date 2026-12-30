# Nova as a Tapas app (docs/plans/nova-in-tapas.md, Phase 3D). The image holds the locked environment (pixi.lock): Python,
# pymongo, pypdf and mypy, and beside them mongod, rclone, Graphviz and SearXNG, which Nova starts and does not depend on. It runs as any
# uid from 100000 to 199999 with gid 100, with a read-only root: it writes only to /tmp and /scratch. Nothing in it is
# a volume. Its command is scripts/tapas-start.sh. Docker Compose and Helm run Nova with `nova` as their own entrypoint.
#
#   docker build --build-arg NOVA_COMMIT=$(git rev-parse HEAD) -t nova:local .
#
# Collabora Online (CODE) is in the image by default, for the document page's viewer. `--build-arg NOVA_COLLABORA=0`
# builds the image without it: then nothing of Collabora is fetched or installed (docs/tapas.md, "Collabora in the app").

ARG PIXI_IMAGE=ghcr.io/prefix-dev/pixi:0.86.0
ARG BASE_IMAGE=ubuntu:24.04
ARG NOVA_COLLABORA=1

# ---- Nova's environment, and Nova from this source (no dependency fetched beyond the lock)
FROM ${PIXI_IMAGE} AS nova
WORKDIR /opt/nova
COPY pixi.toml pixi.lock ./
RUN pixi install --frozen -e default && pixi install --frozen -e build
COPY pyproject.toml README.md ./
COPY nova ./nova
RUN pixi run --frozen -e build pip wheel --no-deps --no-build-isolation -q -w /tmp/wheels . \
    && pixi run --frozen -e build pip --python /opt/nova/.pixi/envs/default/bin/python install \
        --no-deps --no-index --no-cache-dir -q /tmp/wheels/nova-*.whl \
    && rm -rf /opt/nova/nova /opt/nova/build /opt/nova/*.egg-info /opt/nova/.pixi/envs/build
# the tz database: the organization's "now" and "today" are in its own time zone, not the container's (UTC)
RUN /opt/nova/.pixi/envs/default/bin/python -c "import zoneinfo; zoneinfo.ZoneInfo('America/Halifax')" \
    && /opt/nova/.pixi/envs/default/bin/python -m compileall -q -j 0 --invalidation-mode unchecked-hash \
        /opt/nova/.pixi/envs/default/lib/python3.12

# ---- SearXNG: a pinned commit (git checks it; its version is frozen into the source), its Python in its own environment
FROM ${PIXI_IMAGE} AS searxng
ARG SEARXNG_COMMIT=41017942909eb759cf3f0ed820d7b8001582ef0a
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/searxng
COPY pixi.toml pixi.lock ./
RUN pixi install --frozen -e searxng
RUN git init -q src && cd src && git remote add origin https://github.com/searxng/searxng.git \
    && git fetch -q --depth 1 origin ${SEARXNG_COMMIT} && git checkout -q FETCH_HEAD \
    && test "$(git rev-parse HEAD)" = "${SEARXNG_COMMIT}" \
    && SEARXNG_SECRET=build /opt/searxng/.pixi/envs/searxng/bin/python -m searx.version freeze \
    && rm -rf .git
RUN /opt/searxng/.pixi/envs/searxng/bin/python -m compileall -q -j 0 --invalidation-mode unchecked-hash \
        /opt/searxng/.pixi/envs/searxng/lib/python3.12 /opt/searxng/src/searx

# ---- Nova's own files (what the overlays, modules and connectors hold), world-readable, bytecode compiled
FROM nova AS app
ARG NOVA_COMMIT=unknown
WORKDIR /app
COPY overlays ./overlays
COPY modules ./modules
COPY connectors ./connectors
COPY base ./base
COPY scripts/tapas-start.sh scripts/tapas_mongo_setup.py scripts/tapas_cool_setup.py scripts/tapas_seed.py /app/scripts/
RUN /opt/nova/.pixi/envs/default/bin/python -m compileall -q -j 0 --invalidation-mode unchecked-hash \
        /app/overlays /app/modules /app/connectors /app/scripts \
    && echo "${NOVA_COMMIT}" > /app/COMMIT \
    && chmod -R a+rX,go-w /app /opt/nova && chmod a+rx /app/scripts/tapas-start.sh

# ---- Collabora's signed keyring, pinned by checksum (fingerprint 7EB1530818B7683284483B7BD8915E456E7C440E). Two stages
# and a choice by the build argument, because ADD --checksum cannot be conditional: with NOVA_COLLABORA=0 the stage is an
# empty one and nothing is fetched.
FROM scratch AS cool-key-1
ADD --checksum=sha256:b77f959916c0ec2072b72860d80f9c066910d9bddd2f69534b488f4b4d5ca4dd \
    https://www.collaboraoffice.com/downloads/gpg/collaboraonline-release-keyring.gpg \
    /collaboraonline-release-keyring.gpg
FROM scratch AS cool-key-0
FROM cool-key-${NOVA_COLLABORA} AS cool-key

# ---- the image
FROM ${BASE_IMAGE}
ARG NOVA_COMMIT=unknown
ARG NOVA_COLLABORA=1
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates graphviz && rm -rf /var/lib/apt/lists/*
# Collabora Online (CODE) for the document page's viewer, when NOVA_COLLABORA is 1: the vendor's signed apt repository
# (its keyring above), the versions pinned and checked after the install. The install's own proof key is removed (each
# start makes one), the tools Nova does not use are removed, and /etc/passwd becomes a link to a file the start writes:
# coolwsd's forkit runs only as a user named "cool", whatever the uid. With NOVA_COLLABORA=0 none of this is done.
ARG COOL_VERSION=26.04.7.1-1 COOL_OFFICE_VERSION=26.04.7-1 COOL_BRAND_VERSION=26.04.7.1-1
COPY --from=cool-key / /opt/cool-key/
RUN if [ "${NOVA_COLLABORA}" = "1" ]; then \
        set -e; \
        install -m 644 /opt/cool-key/collaboraonline-release-keyring.gpg /usr/share/keyrings/collaboraonline-release-keyring.gpg; \
        echo "deb [signed-by=/usr/share/keyrings/collaboraonline-release-keyring.gpg] https://collaboraoffice.com/repos/CollaboraOnline/CODE-deb ./" \
            > /etc/apt/sources.list.d/collabora.list; \
        printf 'Package: collaboraoffice*\nPin: version %s\nPin-Priority: 1001\n\nPackage: coolwsd\nPin: version %s\nPin-Priority: 1001\n\nPackage: code-brand\nPin: version %s\nPin-Priority: 1001\n' \
            "${COOL_OFFICE_VERSION}" "${COOL_VERSION}" "${COOL_BRAND_VERSION}" > /etc/apt/preferences.d/collabora; \
        apt-get update; \
        apt-get install -y --no-install-recommends coolwsd code-brand; \
        test "$(dpkg-query -W -f '${Version}' coolwsd)" = "${COOL_VERSION}"; \
        test -n "$(dpkg-query -W -f '${Version}\n' 'collaboraoffice*')"; \
        for v in $(dpkg-query -W -f '${Version}\n' 'collaboraoffice*'); do test "$v" = "${COOL_OFFICE_VERSION}"; done; \
        test "$(dpkg-query -W -f '${Version}' code-brand)" = "${COOL_BRAND_VERSION}"; \
        rm -rf /var/lib/apt/lists/* /var/cache/apt/*; \
        rm -f /etc/coolwsd/proof_key /etc/coolwsd/proof_key.pub /usr/bin/coolstress /usr/bin/coolconvert /usr/bin/coolconfig; \
        chmod 644 /etc/coolwsd/coolwsd.xml; \
        cp /etc/passwd /etc/passwd.image; \
        ln -sf /tmp/nova-passwd /etc/passwd; \
        ln -s /tmp/nova-cool/proof_key /etc/coolwsd/proof_key; \
    fi; \
    rm -rf /opt/cool-key
COPY --from=app /opt/nova/.pixi/envs/default /opt/nova/.pixi/envs/default
COPY --from=searxng /opt/searxng/.pixi/envs/searxng /opt/searxng/.pixi/envs/searxng
COPY --from=searxng /opt/searxng/src /opt/searxng/src
COPY --from=app /app /app

# Python writes no bytecode (it was compiled above) and its output reaches the app's log at once. Nothing is written
# under /app or /opt: the app's files are read-only, and a start writes only to /tmp and /scratch.
ENV PATH=/opt/nova/.pixi/envs/default/bin:/usr/local/bin:/usr/bin:/bin \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp TMPDIR=/tmp \
    NOVA_COMMIT=${NOVA_COMMIT} NOVA_OVERLAYS=/app/overlays NOVA_MODULES=/app/modules \
    NOVA_SHIPPED_CONNECTORS=/app/connectors NOVA_BASE=/app/base NOVA_STATE=/tmp/nova-state
USER 100000:100
EXPOSE 8200
CMD ["/app/scripts/tapas-start.sh"]
