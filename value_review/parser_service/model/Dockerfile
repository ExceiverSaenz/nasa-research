# The language model of MinerU's tiers Standard and Advanced (ADR-044): MinerU2.5-Pro in llama.cpp, for NVIDIA GPUs.
# llama.cpp (MIT) at build b13209 and the model (Apache 2.0) at one revision, both checked by sha256 and kept in the image.
FROM ghcr.io/ggml-org/llama.cpp:server-cuda@sha256:1bee19406ea656879348cc0ac02cc5292d76a25e9d73afcc8c26e15871cca979
RUN mkdir -m 755 /models
ADD --chmod=444 --checksum=sha256:3f3523429c880d675c0330cb3de78240452bc40a961d037e24f91ab8488f03e7 \
  https://huggingface.co/jinzhenj/MinerU2.5-Pro-2605-1.2B-GGUF/resolve/9185688a0495e1577d521a757c7c0b62dd38ca48/MinerU2.5-Pro-2605-1.2B-Q8_0.gguf /models/model.gguf
ADD --chmod=444 --checksum=sha256:b6c08ab50352677f7396af45ee60682f353f55488e26911d8154bfc37514d3f8 \
  https://huggingface.co/jinzhenj/MinerU2.5-Pro-2605-1.2B-GGUF/resolve/9185688a0495e1577d521a757c7c0b62dd38ca48/mmproj-MinerU2.5-Pro-2605-1.2B-Q8_0.gguf /models/mmproj.gguf
USER 1000
# --special: MinerU reads the model's own marks (boxes, cells). 4 requests at a time, 8192 tokens each.
ENTRYPOINT ["/app/llama-server", "-m", "/models/model.gguf", "--mmproj", "/models/mmproj.gguf", "--alias", "MinerU2.5-Pro-2605-1.2B", \
  "--host", "0.0.0.0", "--port", "8080", "-ngl", "99", "-np", "4", "-c", "32768", "--special", "--no-webui"]
