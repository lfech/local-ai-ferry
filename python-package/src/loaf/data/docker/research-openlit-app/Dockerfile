# Dockerfile - OpenLIT 2.2.0 with three loaf changes for the login service, all inert while [login] is off:
# - LOAF_OPENLIT_ADMIN_EMAIL gives OpenLIT's seeded first account, its instance administrator and the owner of
#   the default organisation, the login service's administrator address;
# - LOAF_OPENLIT_PASSWORD_LOGIN=false removes OpenLIT's password sign-in and sign-up, so that every account signs
#   in through the login service.
# - LOAF_OPENLIT_ISSUER names the login service's issuer, which the Okta provider then accepts over http and
#   under a name below localhost, such as http://login.localhost:3100/auth/v1.
# OpenLIT has no plugin or setting for either. patch.js changes exact upstream text and fails the build when that
# text is missing, so a new OpenLIT release needs a reviewed patch.
FROM ghcr.io/openlit/openlit:2.2.0@sha256:ccbd488310746cd6174659435917212856f16aacc0e520e4d78235baec3b7d4e

# Ship the seed override next to the upstream seed script it modifies.
COPY loaf-seed.js /app/client/prisma/loaf-seed.js
COPY patch.js /tmp/loaf-patch.js

# Patch the exact upstream text and remove the patcher so it stays out of the image.
RUN node /tmp/loaf-patch.js && rm /tmp/loaf-patch.js
