# syntax=docker/dockerfile:1.7
FROM node:24-alpine AS builder

WORKDIR /app

COPY package.json package-lock.json* ./
COPY packages/shared/package.json ./packages/shared/package.json
COPY frontend/package.json ./frontend/package.json
COPY mobile/package.json ./mobile/package.json
RUN npm ci --workspace=@joddi/shared --workspace=joddi-frontend --include-workspace-root=false

COPY contracts ./contracts
COPY packages/shared ./packages/shared
COPY frontend ./frontend
RUN npm -w joddi-frontend run build

FROM caddy:2-alpine AS runtime

COPY --from=builder /app/frontend/dist /srv
RUN printf ':80 {\n\troot * /srv\n\t@assets path /assets/*\n\theader @assets Cache-Control "public, max-age=31536000, immutable"\n\t@html not path /assets/*\n\theader @html Cache-Control "no-cache"\n\ttry_files {path} /index.html\n\tfile_server\n}\n' > /etc/caddy/Caddyfile

EXPOSE 80
HEALTHCHECK --interval=15s --timeout=3s --retries=3 CMD wget -q --spider http://127.0.0.1:80/ || exit 1
