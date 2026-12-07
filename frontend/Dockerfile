FROM node:26-alpine
WORKDIR /app
# The named node_modules volume copies this owner on first use, so the non-root user can install.
RUN mkdir -p /app/node_modules && chown node:node /app /app/node_modules
USER node
CMD ["sh", "-c", "npm ci && npm run dev -- --host 0.0.0.0"]
