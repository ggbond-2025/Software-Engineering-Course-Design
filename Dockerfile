FROM node:24-slim AS frontend-build
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/index.html ./
COPY frontend/src ./src
COPY frontend/public ./public
COPY ["演示demo/surface.css", "演示demo/services.css", "演示demo/furniture-art.js", "/app/演示demo/"]
RUN npm run build

FROM python:3.13-slim
WORKDIR /app
COPY backend/requirements.txt ./backend/requirements.txt
RUN python -m pip install --no-cache-dir -r backend/requirements.txt
COPY backend ./backend
COPY gateway ./gateway
COPY sql ./sql
COPY ["演示demo/surface.css", "演示demo/services.css", "./演示demo/"]
COPY --from=frontend-build /app/frontend/dist ./frontend/dist
CMD ["python", "-m", "backend.main"]
