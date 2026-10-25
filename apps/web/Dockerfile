# --- Stage 1: Build Frontend Assets ---
FROM node:22-alpine AS builder

WORKDIR /app

# Cache dependencies
COPY package.json package-lock.json ./
RUN npm ci

# Copy application sources
COPY . .

# Build production bundle
RUN npm run build

# --- Stage 2: Serve via Nginx ---
FROM nginx:1.27-alpine AS runner

# Copy customized Nginx configuration with SSE optimizations
COPY nginx.conf /etc/nginx/nginx.conf

# Copy compiled static assets from builder
COPY --from=builder /app/dist /usr/share/nginx/html

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]