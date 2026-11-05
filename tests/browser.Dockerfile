FROM node:22.22.0-bookworm-slim
WORKDIR /qa
RUN npm init -y && npm install playwright@1.56.1 && npx playwright install --with-deps --only-shell chromium
