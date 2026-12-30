# The Paddle service (108-paddle-service-contract.md). Its own image: Paddle and PyMuPDF are never in the review app.
# Build from value_review/: docker build -f paddle_service/Dockerfile .
FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PADDLE_PDX_MODEL_SOURCE=huggingface PADDLE_PDX_CACHE_HOME=/opt/paddlex
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY paddle_service/requirements.in .
RUN pip install --index-url https://www.paddlepaddle.org.cn/packages/stable/cu126/ --extra-index-url https://pypi.org/simple -r requirements.in
RUN useradd --create-home --uid 1000 paddle && mkdir -p /opt/paddlex && chown -R paddle /opt/paddlex
USER paddle
# The layout model goes into the image, so the service needs no internet when it runs.
RUN python -B -c "from paddleocr import PaddleOCRVL; PaddleOCRVL(pipeline_version='v1.8', vl_rec_backend='vllm-server', vl_rec_server_url='http://127.0.0.1:1/v1', use_layout_deform=True, use_chart_recognition=True, use_seal_recognition=True)"
COPY paddle_service /srv/paddle_service
ENV HF_HUB_OFFLINE=1
EXPOSE 8778
HEALTHCHECK --interval=30s --timeout=10s --start-period=120s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8778/health', timeout=8)"
CMD ["uvicorn", "paddle_service.server:app", "--host", "0.0.0.0", "--port", "8778"]
