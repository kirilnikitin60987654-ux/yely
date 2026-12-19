# Cloudflare Containers працює тільки з linux/amd64
FROM --platform=linux/amd64 denoland/deno:bin AS deno

FROM --platform=linux/amd64 python:3.12-slim

# ffmpeg — для mp3/mp4; deno — JS-рантайм, який yt-dlp потребує для YouTube
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=deno /deno /usr/local/bin/deno

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY index.py storage.py cookies.tx[t] ./

ENV PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["python", "index.py"]
