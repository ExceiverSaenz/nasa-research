# The readings that the text check asks for (108; ADR-050), one image each, with the versions of the measured run (S10).
# Build from value_review/: docker build -f text_readers/Dockerfile --target mineru .
# Together they load about 20 GB of GPU memory. The images have not been built yet, only the same steps on a rented GPU: see 110-s10-integration-report.md.

# MinerU 4.0.12 with its language model in vLLM, inside the same program: the MinerU service's server with /blocks.
FROM python:3.11-slim AS mineru
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MINERU_MODEL_SMALL_BACKEND=torch MINERU_DEVICE_MODE=cuda MINERU_MODEL_VLM_ENGINE=vllm MINERU_MODEL_SOURCE=huggingface
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY text_readers/mineru.lock .
RUN pip install --require-hashes -r mineru.lock \
 && mineru-kit models download --tier standard --small-backend torch --vlm-engine vllm --source huggingface
COPY parser_service/server.py .
EXPOSE 8777
HEALTHCHECK --interval=30s --timeout=10s --start-period=120s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8777/health', timeout=8)"
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8777"]

FROM python:3.11-slim AS doctr
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
RUN pip install "python-doctr[torch]==1.2.0" torch==2.16.0 torchvision==0.29.2 pypdfium2==5.16.0 numpy==2.4.6 opencv-python==5.1.0.95 \
    fastapi uvicorn
RUN python -c "from doctr.models import ocr_predictor; ocr_predictor(det_arch='db_resnet50', reco_arch='parseq', pretrained=True)"
WORKDIR /srv
COPY text_readers/doctr_server.py .
EXPOSE 8791
HEALTHCHECK --interval=30s --timeout=10s --start-period=120s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8791/health', timeout=8)"
CMD ["uvicorn", "doctr_server:app", "--host", "0.0.0.0", "--port", "8791"]

# MiniCPM-OCR-Jev behind its own render and score service. Code and weights at the last commits before the measured runs
# (2026-12-07 and 2026-11-02), which did not record them.
FROM python:3.12-slim-bookworm AS jev
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 JEV_BACKEND_CONFIG=sdk/backends/transformers.yaml RM_RENDER_BROWSERS=4
RUN apt-get update && apt-get install -y --no-install-recommends git curl ca-certificates libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
RUN git clone https://github.com/OpenBMB/MiniCPM-OCR.git /opt/MiniCPM-OCR \
 && git -C /opt/MiniCPM-OCR checkout f8f866102ccfc8b8f8bd5e38549a92624e0cd0dd
WORKDIR /opt/MiniCPM-OCR/scripts/minicpm-ocr-jev
RUN bash sdk/setup_render.sh /opt/venv-render && /opt/venv-render/bin/pip install "transformers>=5.19" "torch>=2.13" torchvision huggingface_hub \
 && /opt/venv-render/bin/python -c "from huggingface_hub import snapshot_download as get; get('openbmb/MiniCPM-OCR-Jev', revision='a0ed278eb6aa1f333a711665ab610055a4a816ab', local_dir='/opt/weights')" \
 && sed -i 's#^model_path:.*#model_path: /opt/weights#; s/^max_batch_size:.*/max_batch_size: 8/' sdk/backends/transformers.yaml
ENV PATH=/opt/venv-render/bin:$PATH
EXPOSE 18500
HEALTHCHECK --interval=30s --timeout=10s --start-period=300s --retries=3 CMD curl -fsS http://127.0.0.1:18500/healthz
CMD ["bash", "sdk/start_render_score.sh", "18500"]
