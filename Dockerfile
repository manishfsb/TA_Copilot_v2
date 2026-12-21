# Backend image: FastAPI + OpenCV + pdf2image.
# Python pinned to match the dev environment (3.13).
FROM python:3.13-slim

WORKDIR /app

# System libs:
#   poppler-utils  -> required by pdf2image (pdftoppm) for PDF rendering
#   libglib2.0-0   -> runtime dep pulled in by opencv-python-headless
RUN apt-get update && apt-get install -y --no-install-recommends \
        poppler-utils \
        libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

# Install Python deps first so they cache across code changes.
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

# App code.
COPY backend/ backend/

# Persistent data (db + uploads + solution sets) is mounted as volumes at runtime.
RUN mkdir -p /app/data /app/uploads /app/solution_sets

EXPOSE 8000

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
