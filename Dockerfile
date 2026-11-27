FROM python:3.13-slim
WORKDIR /app
# STANEAI_DATA_DIR keeps buckets, account confirmations and quotas: mount a persistent disk at /data.
# FORWARDED_ALLOW_IPS lets gunicorn trust the host's HTTPS proxy. Only expose this container through that proxy.
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000 STANEAI_DATA_DIR=/data FORWARDED_ALLOW_IPS=*
RUN pip install --no-cache-dir gunicorn==27.0.1 \
    && useradd --uid 10001 --create-home staneai \
    && install -d -o staneai -g staneai /data
VOLUME ["/data"]
COPY app.py hosted.py ./
COPY backend/ backend/
COPY dist/ dist/
USER staneai
EXPOSE 8000
CMD ["sh", "-c", "exec gunicorn --bind \"0.0.0.0:${PORT}\" --workers 1 --threads 8 --timeout 180 --access-logfile /dev/null 'hosted:create_app()'"]
