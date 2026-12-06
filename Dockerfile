# Agente de cortes em Linux (VPS). NAO foi testado em um Linux de verdade: veja docs/servidor-linux.md.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8 PAINEL_HOST=0.0.0.0 DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg xvfb xauth ca-certificates fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt deno \
    && playwright install --with-deps chrome \
    && rm -rf /var/lib/apt/lists/*
COPY . .
RUN chmod +x docker-entrypoint.sh
ENTRYPOINT ["./docker-entrypoint.sh"]
