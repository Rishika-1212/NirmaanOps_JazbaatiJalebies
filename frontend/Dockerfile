# Build with the shared contracts folder as a second context:
#   docker build --build-context contracts=./contracts --target runtime ./frontend
# The app sits in /app and the contracts in /contracts, so ../contracts resolves the same
# way here as it does in the repository.
FROM node:22-alpine AS deps
ENV NEXT_TELEMETRY_DISABLED=1
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

FROM deps AS dev
COPY --from=contracts . /contracts
COPY . .
RUN mkdir -p .next && chown -R node:node /app
USER node
CMD ["npm", "run", "dev"]

FROM deps AS build
ARG NEXT_PUBLIC_API_URL
ARG NEXT_PUBLIC_WS_URL
ARG NEXT_PUBLIC_HERO_VIDEO_URL
ARG NEXT_PUBLIC_HERO_POSTER_URL
ARG NEXT_PUBLIC_APP_NAME
ARG NEXT_PUBLIC_APP_TAGLINE
COPY --from=contracts . /contracts
COPY . .
RUN npm run build

FROM node:22-alpine AS runtime
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0
WORKDIR /app
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
COPY --from=build --chown=node:node /app/public ./public
USER node
EXPOSE 3000
CMD ["node", "server.js"]
