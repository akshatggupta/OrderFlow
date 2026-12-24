FROM node:22-alpine AS build
WORKDIR /web
# Packages change rarely, so they get their own cached layer.
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginx:1.30-alpine-slim
COPY nginx/nginx.conf.template /etc/nginx/templates/
COPY --chmod=755 nginx/write-config.sh /docker-entrypoint.d/
COPY --from=build /web/dist /srv/web
# Both files that depend on the environment are written at start, to the only writable folder.
ENV NGINX_ENVSUBST_OUTPUT_DIR=/tmp NGINX_ENTRYPOINT_QUIET_LOGS=1
USER nginx
EXPOSE 8080
CMD ["nginx", "-c", "/tmp/nginx.conf", "-g", "daemon off;"]
