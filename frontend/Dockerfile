# 빌드 context는 저장소 루트다(docker-compose.demo.yml). 루트 .dockerignore의 허용 목록만 전달된다.
FROM node:22.23.3-bookworm-slim@sha256:3ed98443660ff48413b5af19ecefce3b9d50845a901a43420d47cc63a9fddbe9 AS build

WORKDIR /web
COPY frontend/package.json frontend/package-lock.json frontend/.npmrc ./
RUN npm ci --no-audit --no-fund
COPY frontend/index.html frontend/env.d.ts frontend/vite.config.ts ./
COPY frontend/tsconfig.json frontend/tsconfig.app.json frontend/tsconfig.test.json ./
COPY frontend/src ./src
# 브라우저에 노출되는 주소만 넣는다. 비밀값을 build arg로 넘기지 않는다.
ARG VITE_FRS_API_BASE_URL=http://127.0.0.1:8001
RUN VITE_FRS_API_BASE_URL="$VITE_FRS_API_BASE_URL" npm run build

FROM nginx:1.28-alpine@sha256:a8b39bd9cf0f83869a2162827a0caf6137ddf759d50a171451b335cecc87d236
COPY frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /web/dist /usr/share/nginx/html
EXPOSE 5173
