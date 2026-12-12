# The MinerU service (106-mineru-service-contract.md). Its own image: MinerU needs another Python and about 9 GB of
# libraries that the review app does not. The models are in the image, so it needs no internet when it runs.
FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MINERU_HOME=/opt/mineru MINERU_CONFIG=/opt/mineru/config.json MINERU_TABLE_DEVICE=cpu
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY requirements.lock .
RUN pip install -r requirements.lock
COPY config.json /opt/mineru/config.json
COPY models.py .
RUN useradd --create-home --uid 1000 mineru && chown -R mineru /opt/mineru
USER mineru
RUN python -B models.py
COPY server.py .
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
EXPOSE 8777
HEALTHCHECK --interval=30s --timeout=10s --start-period=90s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8777/health', timeout=8)"
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8777"]
