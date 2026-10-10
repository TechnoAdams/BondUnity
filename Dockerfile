FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# System deps for bcrypt / uvicorn[standard] / sqlite
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libffi-dev \
  && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Northflank / Render / Railway all inject $PORT. Default 8080 for Northflank.
ENV PORT=8080
EXPOSE 8080

# DATA_DIR=/app/data when a Northflank Volume is mounted there (persistent).
# Without a volume the app still runs (repo-root, ephemeral) — never crashes.
CMD sh -c "uvicorn app:app --host 0.0.0.0 --port ${PORT:-8080} --workers 2"
