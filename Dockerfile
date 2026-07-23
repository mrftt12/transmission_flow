FROM node:22-slim AS builder

WORKDIR /app

COPY package*.json ./

RUN npm ci

COPY . .

ENV SKIP_LOCAL_API_DATA=true

RUN npm run build

FROM node:22-slim

WORKDIR /app

COPY --from=builder /app/package*.json ./
RUN npm ci --omit=dev

COPY --from=builder /app/dist ./dist
COPY --from=builder /app/backend/app ./backend/app

EXPOSE 8080

ENV PORT=8080

CMD ["npm", "run", "serve:ssr:app"]
