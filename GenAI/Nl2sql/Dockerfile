FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8080 \
    NL2SQL_DATA_DIR=/app/data

WORKDIR /app

# Copy project files
COPY pyproject.toml README.md ./
COPY nl2sql_eval ./nl2sql_eval
COPY tests ./tests

# Create persistent data directory
RUN mkdir -p /app/data && pip install --no-cache-dir -e .

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=3)" || exit 1

CMD ["python3", "-m", "nl2sql_eval.cli", "serve", "--host", "0.0.0.0", "--port", "8080"]
