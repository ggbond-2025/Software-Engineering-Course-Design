FROM node:24-slim AS build
WORKDIR /app/frontend-v2
COPY frontend-v2/package.json frontend-v2/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend-v2/index.html frontend-v2/tsconfig.json frontend-v2/vite.config.ts ./
COPY frontend-v2/src ./src
COPY examples/plans /app/examples/plans
COPY definitions/space.json /app/definitions/space.json
COPY ["演示demo/furniture-art.js", "/app/演示demo/"]
ARG QI_SIM=8003
ENV QI_LIVE=1 QI_SIM=$QI_SIM
RUN npm run build

FROM nginx:alpine
COPY frontend-v2/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/frontend-v2/dist /usr/share/nginx/html
