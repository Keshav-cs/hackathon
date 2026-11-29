# Build from the web/ directory (or via deploy/cloudbuild.yaml):
#   docker build -f web/Dockerfile -t rta-web web
#
# Optional build arg to bake the gateway origin into the client bundle:
#   --build-arg NEXT_PUBLIC_GATEWAY_URL=https://rta-gateway-....run.app
# Optional: the QA frontend origin, for the "Open in QA" button after a call is saved:
#   --build-arg NEXT_PUBLIC_QA_URL=https://qa-frontend-....run.app

FROM node:22-alpine@sha256:1314fb30ec37592d5845e5a160d522c0e680972aa534549940b8d73bde88481a AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

FROM node:22-alpine@sha256:1314fb30ec37592d5845e5a160d522c0e680972aa534549940b8d73bde88481a AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY package.json package-lock.json next.config.ts tsconfig.json ./
COPY public ./public
COPY scripts ./scripts
COPY src ./src

ARG NEXT_PUBLIC_GATEWAY_URL=""
ARG NEXT_PUBLIC_QA_URL=""
ARG NEXT_PUBLIC_DEMO_AGENT_ID=""
ARG NEXT_PUBLIC_DEMO_AGENT_PASSWORD=""
ARG NEXT_PUBLIC_DEMO_PASSCODE=""
ENV NEXT_PUBLIC_GATEWAY_URL=${NEXT_PUBLIC_GATEWAY_URL} \
    NEXT_PUBLIC_QA_URL=${NEXT_PUBLIC_QA_URL} \
    NEXT_PUBLIC_DEMO_AGENT_ID=${NEXT_PUBLIC_DEMO_AGENT_ID} \
    NEXT_PUBLIC_DEMO_AGENT_PASSWORD=${NEXT_PUBLIC_DEMO_AGENT_PASSWORD} \
    NEXT_PUBLIC_DEMO_PASSCODE=${NEXT_PUBLIC_DEMO_PASSCODE} \
    NEXT_TELEMETRY_DISABLED=1 \
    NEXT_PRIVATE_STANDALONE=true

RUN npm run build

FROM node:22-alpine@sha256:1314fb30ec37592d5845e5a160d522c0e680972aa534549940b8d73bde88481a AS runner
WORKDIR /app

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=8080

RUN addgroup --system --gid 1001 nodejs \
    && adduser --system --uid 1001 nextjs

COPY --from=builder --chown=nextjs:nodejs /app/public ./public
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static

USER nextjs

EXPOSE 8080

CMD ["node", "server.js"]
