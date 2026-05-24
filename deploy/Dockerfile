# Minimal multi-stage image for the monitoring loop.
#
# Build:  docker build -t reverse-quant:dev -f deploy/Dockerfile .
# Run:    docker run --rm -e ANTHROPIC_API_KEY=$ANTHROPIC_API_KEY \
#                       -e EDGAR_USER_AGENT="Your Name your@email.com" \
#                       -v $(pwd)/config.yaml:/app/config.yaml:ro \
#                       -p 8080:8080 \
#                       reverse-quant:dev \
#                       --config /app/config.yaml --scheduler --serve --serve-host 0.0.0.0

FROM python:3.12-slim AS build
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir --upgrade pip \
 && pip install --no-cache-dir --target=/install .

FROM python:3.12-slim AS runtime
WORKDIR /app
COPY --from=build /install /usr/local/lib/python3.12/site-packages
COPY scripts ./scripts
COPY prompts ./prompts

# Non-root runtime user for the daemon.
RUN useradd --create-home --uid 10001 reverse \
 && chown -R reverse:reverse /app
USER reverse

EXPOSE 8080
ENTRYPOINT ["python", "scripts/run_monitor.py"]
