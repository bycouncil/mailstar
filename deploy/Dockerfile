# For machines that run containers (for example a Home Assistant
# Supervised/Container install or any Docker host).
FROM node:22-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-pip ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && npm install -g @anthropic-ai/claude-code
WORKDIR /app
COPY pyproject.toml README.md ./
COPY mailstar ./mailstar
RUN pip3 install --no-cache-dir --break-system-packages .
# /config holds config.toml, rules.md and password files; /root/.claude holds the Claude sign-in.
ENV MAILSTAR_CONFIG=/config/config.toml XDG_STATE_HOME=/config/state
VOLUME ["/config", "/root/.claude"]
CMD ["mailstar", "run"]
