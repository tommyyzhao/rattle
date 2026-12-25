# arm64 Linux builder for stages 0 and 1 of the Rattle bootstrap.
FROM rust:1-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends \
    bash coreutils diffutils findutils gawk sed grep git gcc libc6-dev ca-certificates curl procps time && rm -rf /var/lib/apt/lists/*
