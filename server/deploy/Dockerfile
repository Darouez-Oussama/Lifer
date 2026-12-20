# The Lifer MCP server in a container, for hosts that run containers. Build from the repository root:
#   docker build -f server/deploy/Dockerfile -t lifer-mcp .
#   docker run -d --name lifer-mcp --restart=always -p 127.0.0.1:8765:8765 \
#     --env-file /etc/lifer-mcp.env -e LIFER_DATA=/data -e LIFER_HOST=0.0.0.0 -v lifer-data:/data lifer-mcp
# Put Caddy (or another HTTPS proxy) in front of it, as for the systemd setup.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /opt/lifer
COPY server/requirements.txt server/requirements.txt
RUN pip install --no-cache-dir -r server/requirements.txt
COPY src/lifer src/lifer
COPY server/lifer_mcp server/lifer_mcp
RUN useradd --system --home /data lifer && mkdir -p /data && chown lifer /data
USER lifer
WORKDIR /opt/lifer/server
EXPOSE 8765
VOLUME /data
CMD ["python", "-m", "lifer_mcp", "serve"]
