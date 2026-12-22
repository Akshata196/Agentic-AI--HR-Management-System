# Frontend image: build the React app, serve it with nginx. Build context = frontend/.
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Public build-time values (baked into the JavaScript - never put secrets here).
ARG VITE_API_URL=http://localhost:8000
ARG VITE_DEMO_PASSWORD_HR=
ARG VITE_DEMO_PASSWORD_MANAGER=
ARG VITE_DEMO_PASSWORD_EMPLOYEE=
ARG VITE_DEMO_PASSWORD_CEO=
ENV VITE_API_URL=$VITE_API_URL \
    VITE_DEMO_PASSWORD_HR=$VITE_DEMO_PASSWORD_HR \
    VITE_DEMO_PASSWORD_MANAGER=$VITE_DEMO_PASSWORD_MANAGER \
    VITE_DEMO_PASSWORD_EMPLOYEE=$VITE_DEMO_PASSWORD_EMPLOYEE \
    VITE_DEMO_PASSWORD_CEO=$VITE_DEMO_PASSWORD_CEO
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=3s CMD wget -qO- http://127.0.0.1/ >/dev/null || exit 1
