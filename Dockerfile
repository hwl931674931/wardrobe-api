FROM python:3.11.15-slim

WORKDIR /app

ARG PIP_INDEX_URL=https://pypi.org/simple

# 先复制依赖清单（利用缓存层）；中国大陆构建可传 --build-arg PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/
COPY requirements.txt .

RUN pip install --no-cache-dir --timeout 300 --retries 10 \
    -i "${PIP_INDEX_URL}" \
    -r requirements.txt

COPY app ./app
# 视觉模型对比工具（docker run ... python -m scripts.vision_bench）
COPY scripts ./scripts

# 创建非特权用户并授权数据目录（最小权限原则）
RUN useradd --system --create-home --uid 10001 appuser \
    && mkdir -p /app/data \
    && chown -R appuser:appuser /app

VOLUME ["/app/data"]

ENV PORT=8000

EXPOSE 8000

USER appuser

# 单 worker 异步服务，确保内存原图缓存、全局并发信号量与定时清理一致；
# 如需水平扩展多 worker，请先将原图缓存与并发信号量迁至 Redis。
# 环境变量由 docker run --env-file 注入，不写入镜像。
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
