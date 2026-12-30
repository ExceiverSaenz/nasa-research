# The PaddleOCR-VL-1.8-0.9B model behind Paddle's own server with vLLM, as in the measured run
# (job/setup.sh: paddleocr 3.8.0, `paddleocr install_genai_server_deps vllm`, vllm 0.19.0). Needs a GPU.
FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PADDLE_PDX_MODEL_SOURCE=huggingface \
    PIP_EXTRA_INDEX_URL=https://download.pytorch.org/whl/cu129
RUN apt-get update && apt-get install -y --no-install-recommends curl gcc libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
RUN pip install paddleocr==3.8.0 paddlex==3.8.0 && paddleocr install_genai_server_deps vllm
EXPOSE 8118
HEALTHCHECK --interval=30s --timeout=10s --start-period=600s --retries=3 CMD curl -fsS http://127.0.0.1:8118/v1/models
# The part of the GPU, from 0 to 1, that the server may take. 0.5 is Paddle's own; the text check was measured with 0.25 of 48 GB.
ENV PADDLE_MODEL_GPU_MEMORY=0.5
CMD ["sh", "-c", "echo \"gpu-memory-utilization: $PADDLE_MODEL_GPU_MEMORY\" > /tmp/vllm.yaml && exec paddleocr genai_server --model_name PaddleOCR-VL-1.8-0.9B --backend vllm --backend_config /tmp/vllm.yaml --host 0.0.0.0 --port 8118"]
