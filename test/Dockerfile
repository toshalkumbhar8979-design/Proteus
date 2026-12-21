# SPDX-License-Identifier: MIT
# Keep the same Icarus build as the CMOS5L flow. In particular, the cell
# models use delayed clocks from $setuphold, which require Icarus 13.
FROM ghcr.io/librelane/librelane:3.1.0rc1 AS simulator
RUN mkdir -p /runtime/nix/store && \
    nix-store -qR /nix/store/*-iverilog-13.0 > /runtime/paths && \
    xargs -a /runtime/paths cp -a -t /runtime/nix/store

FROM python:3.13-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends make && \
    rm -rf /var/lib/apt/lists/*
COPY --from=simulator /runtime/nix /nix
RUN ln -s /nix/store/*-iverilog-13.0/bin/* /usr/local/bin/
COPY requirements.txt /tmp/requirements.txt
RUN python -m pip install --no-cache-dir -r /tmp/requirements.txt
WORKDIR /work
CMD ["bash", "-ec", "python -m pytest -q tools && bash scripts/build_programs.sh && cd test && make -B && python -m cocotb_tools.check_results results.xml"]
