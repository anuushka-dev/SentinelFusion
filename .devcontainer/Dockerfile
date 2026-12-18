FROM mcr.microsoft.com/devcontainers/python:1-3.12-bookworm
# The demo uses npm. Avoid the base image's stale Yarn APT source.
RUN rm -f /etc/apt/sources.list.d/yarn.list /etc/apt/sources.list.d/yarn.sources
