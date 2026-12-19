# Exposure Watch — Docker image
# Build + run everything with:  docker compose up --build

FROM python:3.12-slim

# Don't write .pyc files; show logs immediately.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install dependencies first (this layer is cached until requirements change).
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the application code.
COPY app ./app

# The SQLite database lives in /app/data (a Docker volume, see compose file).
RUN mkdir -p /app/data
ENV DATABASE_PATH=/app/data/exposure_watch.db

EXPOSE 8000

# Run as a non-root user for safety.
RUN useradd --create-home appuser && chown -R appuser /app
USER appuser

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
