# hermes as a container image, published to GitHub Packages (ghcr.io) by CI.
#
#   docker run --rm -v "$PWD:/repo" ghcr.io/14spaseeva/hermes-tool:dev next-version core
#   docker run --rm -p 8080:8080 -v "$PWD:/repo" ghcr.io/14spaseeva/hermes-tool:dev ui --host 0.0.0.0 --port 8080
#   docker run --rm -p 8080:8080 ghcr.io/14spaseeva/hermes-tool:dev staging    # Render, staging
#
# HERMES_VERSION is the dev build's version from scripts/dev-version.sh (e.g. 0.2.0-dev.42),
# so `hermes --version` in the image names the build it came from.

FROM python:3.14-slim AS build
ARG HERMES_VERSION=""
WORKDIR /src
COPY pyproject.toml README.md ./
COPY hermes ./hermes
RUN if [ -n "$HERMES_VERSION" ]; then \
      sed -i "s/^__version__ = .*/__version__ = \"$HERMES_VERSION\"/" hermes/__init__.py; \
    fi \
 && pip wheel . --no-deps --wheel-dir /dist

FROM python:3.14-slim
ARG HERMES_VERSION=""
LABEL org.opencontainers.image.source="https://github.com/14Spaseeva/hermes-tool" \
      org.opencontainers.image.description="hermes: next version, changelog and release tags for the components of a git monorepo" \
      org.opencontainers.image.version="$HERMES_VERSION"
# gh (the GitHub CLI) for the optional `hermes/github-release` step, from GitHub's own apt
# repository as https://cli.github.com documents. It logs in from GH_TOKEN; hermes stores no
# credentials. curl is only needed to fetch the keyring, so it is removed again.
RUN apt-get update \
 && apt-get install -y --no-install-recommends git openssh-client ca-certificates curl \
 && install -d -m 755 /etc/apt/keyrings \
 && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
      -o /etc/apt/keyrings/githubcli-archive-keyring.gpg \
 && chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg \
 && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
      > /etc/apt/sources.list.d/github-cli.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends gh \
 && apt-get purge -y curl \
 && apt-get autoremove -y \
 && rm -rf /var/lib/apt/lists/*
COPY --from=build /dist/*.whl /tmp/
# The mounted repository belongs to the host user, not root; without safe.directory git refuses
# it ("dubious ownership").
RUN pip install --no-cache-dir /tmp/*.whl \
 && rm /tmp/*.whl \
 && git config --system --add safe.directory '*'
COPY make-fixture.sh scripts/staging.sh scripts/docker-entrypoint.sh /opt/hermes/
# `staging` is on PATH too, for a host that replaces the entrypoint rather than the command.
RUN ln -s /opt/hermes/staging.sh /usr/local/bin/staging
WORKDIR /repo
ENTRYPOINT ["/opt/hermes/docker-entrypoint.sh"]
CMD ["--help"]
