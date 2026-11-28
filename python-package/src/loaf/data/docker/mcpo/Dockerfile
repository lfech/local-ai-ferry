# The prepared tools and the proxy use the same Node runtime and Linux ABI.
FROM node:24.16.0-trixie-slim@sha256:45fbb3ca3b6c7e6646cd2889d0ac7bf314bb180036da792221fc2f48fe4d43fb AS node
FROM python:3.12-slim-trixie
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && pip install --no-cache-dir mcpo==0.0.21 \
    && node --version && npm --version \
    && useradd --uid 10000 --user-group --no-create-home mcpo \
    && install -d /srv/mcpo /opt/loaf-mcpo
COPY runtime.py /opt/loaf-mcpo/runtime.py
ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1
USER 10000:10000
ENTRYPOINT ["python3", "/opt/loaf-mcpo/runtime.py"]
CMD ["serve"]
