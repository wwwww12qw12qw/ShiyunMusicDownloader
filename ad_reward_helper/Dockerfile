FROM node:22-alpine

ENV NODE_ENV=production
ARG NPM_REGISTRY=https://registry.npmmirror.com

WORKDIR /app

# netease-api 的依赖（xeapi 加密、axios 等）。
RUN npm config set registry "$NPM_REGISTRY" \
 && npm install -g pnpm@9 \
 && pnpm config set registry "$NPM_REGISTRY"

WORKDIR /app/netease-api
COPY netease-api/package.json netease-api/pnpm-lock.yaml netease-api/pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile --prod --ignore-scripts

# netease-api 只保留依赖闭包里的 12 个 module 与 10 个 util 文件
COPY netease-api/module ./module
COPY netease-api/util ./util
COPY netease-api/data ./data

WORKDIR /app
COPY music_listen_core.js music_listen.js web_server.js web_ui.js record_store.js ./

# 登录 cookie、二维码、xeapi 令牌（anonymous_token / xeapi_public_key / neapi_key）全部落在 /app/data：
# MUSIC_LISTEN_DATA_DIR 给项目自己的文件，TMPDIR 把 os.tmpdir() 指进同一个卷。挂上卷，重建容器也不用重新扫码。
ENV MUSIC_LISTEN_DATA_DIR=/app/data TMPDIR=/app/data/tmp PORT=8787 HOST=0.0.0.0
VOLUME ["/app/data"]

EXPOSE 8787
CMD ["node", "web_server.js"]
