# Multi-stage build: compile the Vite app, serve the static output with nginx.
FROM node:22-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# VITE_GATEWAY_URL is baked into the JS bundle at build time (Vite inlines
# import.meta.env.* at build, not runtime) — override via --build-arg if the
# gateway isn't reachable at the default http://localhost:8002.
ARG VITE_GATEWAY_URL=http://localhost:8002
ENV VITE_GATEWAY_URL=$VITE_GATEWAY_URL
RUN npm run build

FROM nginx:1.27-alpine AS serve
COPY --from=build /app/dist /usr/share/nginx/html
# Single-page app: unknown paths fall back to index.html.
RUN printf 'server {\n\
    listen 80;\n\
    root /usr/share/nginx/html;\n\
    location / {\n\
        try_files $uri $uri/ /index.html;\n\
    }\n\
}\n' > /etc/nginx/conf.d/default.conf
EXPOSE 80
