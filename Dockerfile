FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir streamlink==8.6.3 yt-dlp==2026.10.26
WORKDIR /app
COPY core /app/core
COPY web /app/web
ENV CORTALIVE_DATA=/data
EXPOSE 8766
VOLUME /data
CMD ["python","-m","core.engine","--host","0.0.0.0","--port","8766"]
