# Linux builder for bootstrap stages 0 and 1, also used by differ.py as linux/amd64.
FROM rust:1-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends \
    bash coreutils diffutils findutils gawk sed grep git gcc libc6-dev ca-certificates curl procps time python3 && rm -rf /var/lib/apt/lists/*
