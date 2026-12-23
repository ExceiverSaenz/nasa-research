# The three table readers (108). One image per reader, each with the libraries of the measured run
# (detector/tablas_out/freeze-*.txt). Build from value_review/table_readers: docker build --target teleocr .
# Each needs a GPU of about 16 GB.

FROM python:3.10-slim AS teleocr
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 READER=teleocr
RUN apt-get update && apt-get install -y --no-install-recommends git libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
# The commit the measured run cloned (its last before 2026-12-17).
RUN git clone https://github.com/caipeng328/TeleOCR.git /opt/TeleOCR && git -C /opt/TeleOCR checkout 1e71f4fe792d12bbb86d2671c5ed6f3a1499b27d \
 && pip install -e /opt/TeleOCR fastapi uvicorn httpx
WORKDIR /srv
COPY server.py .
EXPOSE 8790
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8790"]

FROM python:3.11-slim AS mineru
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 READER=mineru
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
RUN pip install vllm==0.35.0 "mineru-vl-utils[vllm]==2.1.0" pillow fastapi uvicorn httpx
WORKDIR /srv
COPY server.py .
EXPOSE 8790
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8790"]

FROM python:3.11-slim AS chandra
# Chandra's weights have a modified OpenRAIL-M licence with use restrictions: review it before a public deployment.
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 READER=chandra VLLM_API_BASE=http://127.0.0.1:8000/v1
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
RUN python -m venv /opt/vllm && /opt/vllm/bin/pip install vllm==0.35.0 \
 && pip install "chandra-ocr==0.3.0" pillow fastapi uvicorn httpx
WORKDIR /srv
COPY server.py .
EXPOSE 8790
# The vLLM server and the reader in one container, as measured (run_ch_vllm.sh).
CMD ["sh", "-c", "/opt/vllm/bin/vllm serve datalab-to/chandra-ocr-2 --served-model-name chandra --max-model-len 32768 --gpu-memory-utilization 0.9 --limit-mm-per-prompt '{\"image\":1}' --host 127.0.0.1 --port 8000 & exec uvicorn server:app --host 0.0.0.0 --port 8790"]
