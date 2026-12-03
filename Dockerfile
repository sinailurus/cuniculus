# Cuniculus 生产镜像：管理面板与 frpc 子进程同容器运行
FROM python:3.12-slim

ARG FRP_VERSION=0.72.0

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Shanghai \
    DATA_DIR=/data \
    FORWARDED_ALLOW_IPS=

RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata gosu curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# 内嵌 frpc 二进制（Apache-2.0，声明见 THIRD_PARTY.md）。
# 版本随发版节奏更新，需与 VPS 端 frps 同版；官方 GitHub 下载偶发超时，这里带重试。
RUN set -eux; \
    arch="$(dpkg --print-architecture)"; \
    case "$arch" in \
        amd64) frp_arch="amd64" ;; \
        arm64) frp_arch="arm64" ;; \
        *) echo "unsupported arch: $arch"; exit 1 ;; \
    esac; \
    url="https://github.com/fatedier/frp/releases/download/v${FRP_VERSION}/frp_${FRP_VERSION}_linux_${frp_arch}.tar.gz"; \
    for i in 1 2 3 4 5; do \
        curl -fSL --retry 3 --connect-timeout 30 -o /tmp/frp.tar.gz "$url" && break || \
        { echo "download retry $i"; sleep 5; }; \
    done; \
    test -s /tmp/frp.tar.gz || { echo "frp download failed"; exit 1; }; \
    tar -xzf /tmp/frp.tar.gz -C /tmp; \
    install -m 0755 "/tmp/frp_${FRP_VERSION}_linux_${frp_arch}/frpc" /usr/local/bin/frpc; \
    rm -rf /tmp/frp*; \
    frpc --version

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY static ./static
COPY THIRD_PARTY.md ./THIRD_PARTY.md

RUN useradd --system --create-home appuser \
    && mkdir -p /data \
    && chown -R appuser:appuser /data /app

COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh
ENTRYPOINT ["docker-entrypoint.sh"]

VOLUME /data
EXPOSE 8330

HEALTHCHECK --interval=60s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8330/api/health', timeout=4)" || exit 1

# --no-proxy-headers：不信任 X-Forwarded-* 头（防伪造头绕过登录限速）
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8330", "--no-proxy-headers"]
