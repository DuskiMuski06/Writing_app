# Runs the app on a host (Render, Railway, Fly.io...). Worlds live on a
# persistent disk mounted at /data, never inside the image.
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WORLDBUILDER_DATA=/data/worlds

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app

# One worker only: the storage locks and the backup scheduler live in the process.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
