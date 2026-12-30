# syntax=docker/dockerfile:1.7
# Web image (Next.js standalone server). Build from the repository root:
#   docker build -f apps/web/Dockerfile -t mos-web .
# All MOS_* settings are read at runtime, so one image serves every environment.

# Debian 13 (trixie), the same Debian the API image stands on.
FROM node:22-trixie-slim AS build
ENV PNPM_HOME=/pnpm \
    PATH=/pnpm:$PATH \
    NEXT_TELEMETRY_DISABLED=1 \
    MOS_STANDALONE=1
RUN corepack enable
WORKDIR /src
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY apps/web/package.json apps/web/package.json
COPY packages/ui/package.json packages/ui/package.json
COPY packages/api-client/package.json packages/api-client/package.json
RUN --mount=type=cache,id=pnpm,target=/pnpm/store \
    pnpm install --frozen-lockfile --filter "@mos/web..."
COPY packages packages
COPY apps/web apps/web
# The key Next.js uses for its form actions (NEXT_SERVER_ACTIONS_ENCRYPTION_KEY), from a
# build secret. The same key on every build keeps each save button's id the same across
# deploys, so a page opened before a deploy still saves after it. Without the secret each
# build makes its own key, as before. nextjs.org/docs/messages/failed-to-find-server-action
RUN --mount=type=secret,id=actions_key \
    if [ -s /run/secrets/actions_key ]; then \
      NEXT_SERVER_ACTIONS_ENCRYPTION_KEY="$(cat /run/secrets/actions_key)"; \
      export NEXT_SERVER_ACTIONS_ENCRYPTION_KEY; \
    fi; \
    pnpm --filter @mos/web build

FROM node:22-trixie-slim AS runtime
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0
# perl-base is only there for Debian's package tools; the web server never runs Perl. Like the
# API image, this one goes without it: it has critical findings with no Debian fix yet
# (CVE-2026-151128, CVE-2026-151129), and the deploy's scan refuses an image that has any.
RUN dpkg --purge --force-remove-essential --force-depends perl-base
WORKDIR /app
COPY --from=build --chown=node:node /src/apps/web/.next/standalone ./
COPY --from=build --chown=node:node /src/apps/web/.next/static ./apps/web/.next/static
# Landing-page images and other files served as they are.
COPY --from=build --chown=node:node /src/apps/web/public ./apps/web/public
USER node
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s \
  CMD ["node", "-e", "fetch('http://127.0.0.1:3000/').then(r=>process.exit(r.status<500?0:1)).catch(()=>process.exit(1))"]
CMD ["node", "apps/web/server.js"]
