# Dockerfile - OpenLIT 2.2.0 with four loaf changes:
# - LOAF_OPENLIT_ADMIN_EMAIL gives OpenLIT's seeded first account, its instance administrator and the owner of
#   the default organisation, loaf's administrator address, admin@[login] tls_host;
# - LOAF_OPENLIT_PASSWORD_LOGIN=false removes OpenLIT's password sign-in and sign-up, so that every account signs
#   in through the login service;
# - LOAF_OPENLIT_ISSUER names the login service's issuer, which the Okta provider then accepts over http and
#   under a name below localhost, such as http://login.localhost:3100/auth/v1;
# - every start applies INIT_DB_* to the default ClickHouse connection, which upstream keeps from the first start.
# OpenLIT has no plugin or setting for any of them. patch.js changes exact upstream text and fails the build when that
# text is missing, so a new OpenLIT release needs a reviewed patch.
FROM ghcr.io/openlit/openlit:2.2.0@sha256:ccbd488310746cd6174659435917212856f16aacc0e520e4d78235baec3b7d4e

# Ship the seed override next to the upstream seed script it modifies.
COPY loaf-seed.js /app/client/prisma/loaf-seed.js
COPY patch.js /tmp/loaf-patch.js

# Patch the exact upstream text and remove the patcher so it stays out of the image.
RUN node /tmp/loaf-patch.js && rm /tmp/loaf-patch.js
