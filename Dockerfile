FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    GDKB_KB=/kb

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir ".[mcp]" && useradd --system --uid 10001 gdkb

USER gdkb
EXPOSE 8000
# Mount the knowledge base read-only at /kb (kb.yaml at its root).
CMD ["gdkb", "serve", "--transport", "http", "--host", "0.0.0.0", "--port", "8000"]
