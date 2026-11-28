FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY shopbot ./shopbot
RUN useradd --system --uid 10001 bot && mkdir -p /app/data && chown bot:bot /app/data
USER bot

ENV PYTHONUNBUFFERED=1 DATA_DIR=/app/data
CMD ["python", "-m", "shopbot"]
