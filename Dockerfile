FROM python:3.11-slim

# Install FFMPEG for audio encoding and basic system dependencies
RUN apt-get update && \
    apt-get install -y ffmpeg libsm6 libxext6 libgl1 libglib2.0-0 && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .

# Install python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Copy remaining code
COPY . .

# Hosts serve this image over HTTPS. Set COOKIE_SECURE= (empty) to use plain HTTP.
ENV COOKIE_SECURE=1

# Start the uvicorn API server
CMD ["sh", "-c", "uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
