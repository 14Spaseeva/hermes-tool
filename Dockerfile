# hermes as a container image, published to GitHub Packages (ghcr.io) by CI.
#
#   docker run --rm -v "$PWD:/repo" ghcr.io/14spaseeva/hermes-tool:dev next-version core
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
RUN apt-get update \
 && apt-get install -y --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/*
COPY --from=build /dist/*.whl /tmp/
# The mounted repository belongs to the host user, not root; without safe.directory git refuses
# it ("dubious ownership").
RUN pip install --no-cache-dir /tmp/*.whl \
 && rm /tmp/*.whl \
 && git config --system --add safe.directory '*'
WORKDIR /repo
ENTRYPOINT ["hermes"]
CMD ["--help"]
