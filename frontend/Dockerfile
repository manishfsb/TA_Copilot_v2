# Frontend image: Vite dev server.
# Node pinned to match the dev environment (22). pdfjs-dist 5 (react-pdf) needs Node 20.16+.
FROM node:22-slim

WORKDIR /app/frontend

# Install deps first so they cache across source changes.
COPY frontend/package*.json ./
RUN npm install

# App source.
COPY frontend/ ./

EXPOSE 5173

# --host exposes the dev server outside the container so the host browser can reach it.
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0", "--port", "5173"]
