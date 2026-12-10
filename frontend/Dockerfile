FROM node:22-bookworm-slim
ENV NEXT_TELEMETRY_DISABLED=1

WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY --chown=node:node . .
RUN chown node:node /app

USER node
CMD ["npm", "run", "dev", "--", "--hostname", "0.0.0.0"]
