FROM node:22-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-pip ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && npm install -g @anthropic-ai/claude-code
WORKDIR /app
COPY pyproject.toml README.md ./
COPY mailstar ./mailstar
RUN pip3 install --no-cache-dir --break-system-packages .
COPY deploy/homeassistant/run.sh /run.sh
RUN chmod +x /run.sh
CMD ["/run.sh"]
