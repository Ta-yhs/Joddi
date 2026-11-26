# syntax=docker/dockerfile:1.7
FROM node:24-alpine AS builder

WORKDIR /app

COPY package.json package-lock.json* ./
COPY packages/shared/package.json ./packages/shared/package.json
COPY frontend/package.json ./frontend/package.json
RUN npm ci

COPY contracts ./contracts
COPY packages/shared ./packages/shared
COPY frontend ./frontend
RUN npm -w finora-frontend run build

FROM caddy:2-alpine AS runtime

COPY --from=builder /app/frontend/dist /srv
RUN printf ':80 {\n\troot * /srv\n\ttry_files {path} /index.html\n\tfile_server\n}\n' > /etc/caddy/Caddyfile

EXPOSE 80
