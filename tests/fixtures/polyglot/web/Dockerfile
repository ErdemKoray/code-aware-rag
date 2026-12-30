# syntax=docker/dockerfile:1
ARG NODE=22

FROM node:${NODE}-slim AS build
WORKDIR /app
COPY package.json ./
RUN npm install && \
    npm run build

FROM nginx:1.27
COPY --from=build /app/dist /usr/share/nginx/html
