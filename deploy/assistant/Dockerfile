FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY deploy/assistant/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY deploy/assistant /app
COPY extensions/WikiKGExtractor/schema/ontology-v1.json /app/schema/ontology-v1.json
COPY extensions/WikiKGExtractor/schema/reviewed-query.v4.schema.json /app/schema/reviewed-query.v4.schema.json

RUN useradd --system --uid 10001 assistant && chown -R assistant:assistant /app
USER assistant

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
