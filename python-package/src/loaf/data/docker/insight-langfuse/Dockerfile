# Dockerfile - Langfuse 4.92.0 that accepts an email address whose domain has no dot, such as admin@localhost,
# so that the login service's accounts on a local host name can sign in to Langfuse and its first account can
# be the login service's administrator. Langfuse validates addresses with zod's email pattern, which requires a
# dotted domain with a top-level domain of two letters; Langfuse has no setting for it. patch.js changes exactly
# that pattern in the built web application and fails the build when it is missing, so a new Langfuse release
# needs a reviewed patch.
FROM docker.langfuse.com/langfuse/langfuse:4.92.0@sha256:70d350ba8fca7e2d671ac567fbc54cfc1f650e1c271d875cfa8acfe28b9d2018

# Patch as Langfuse's own user, who owns the application files; the mounted patcher stays out of the image.
RUN --mount=type=bind,source=patch.js,target=/tmp/loaf-patch.js node /tmp/loaf-patch.js
