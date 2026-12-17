FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --silent
COPY web/ ./
RUN npm run build

FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY hub/ hub/
COPY connector/ connector/
RUN uv sync --frozen --no-dev
COPY --from=web /web/dist web/dist
ENV AGENTRATOR_WEB_DIR=/app/web/dist AGENTRATOR_DB=/data/agentrator.db
VOLUME /data
EXPOSE 8787
CMD ["uv", "run", "--no-sync", "agentrator-hub", "--host", "0.0.0.0", "--port", "8787"]
