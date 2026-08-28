FROM python:3.12-slim

# Install system dependencies (FFmpeg is required for merging/transcoding audio & video)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python requirements
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application source code
COPY . .

# Create temporary downloads directory
RUN mkdir -p /app/temp_downloads && chmod 777 /app/temp_downloads

EXPOSE 5000

ENV PORT=5000
ENV PYTHONUNBUFFERED=1

# Run with multi-threaded Gunicorn for high concurrency
CMD ["gunicorn", "--config", "gunicorn_config.py", "app:app"]
