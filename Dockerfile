FROM node:22-slim AS builder

WORKDIR /app

COPY package*.json ./

RUN npm install

COPY . .

RUN npm run build

FROM node:22-slim

WORKDIR /app

COPY --from=builder /app/dist ./dist
COPY --from=builder /app/package*.json ./
COPY --from=builder /app/backend/app ./backend/app


RUN npm install --omit=dev

EXPOSE 3000

ENV PORT=3000

CMD ["npm", "run", "serve:ssr:app"]
