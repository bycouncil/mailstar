# Home Assistant local add-on. Built by Home Assistant from this folder after
# make-addon.sh copies the mailstar package in. Debian base, because Claude
# Code is simplest there.
FROM node:22-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-pip ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && npm install -g @anthropic-ai/claude-code
WORKDIR /app
COPY src/ ./
RUN pip3 install --no-cache-dir --break-system-packages .
COPY run.sh /run.sh
RUN chmod +x /run.sh
CMD ["/run.sh"]
