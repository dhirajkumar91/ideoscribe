# Website of the live site: builds the React app and serves it with Caddy.
# Built and started by deploy/compose.yaml.
FROM node:24-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --fetch-retries=10 --fetch-timeout=600000
COPY . .
# "/" = the API has the same address as the website.
ENV VITE_API_BASE_URL=/
RUN npm run build

FROM caddy:2-alpine
COPY --from=build /app/dist /srv
