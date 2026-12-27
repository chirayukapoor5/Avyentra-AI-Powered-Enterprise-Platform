FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 AVYENTRA_DB=/workspace/state/knowledge.db
ARG AVYENTRA_REQUIREMENTS=requirements-workspace.txt
COPY requirements.txt requirements-workspace.txt ./
RUN python -m pip install --no-cache-dir --upgrade pip==26.3.1 \
    && python -m pip install --no-cache-dir -r "$AVYENTRA_REQUIREMENTS" \
    && groupadd --system avyentra \
    && useradd --system --gid avyentra avyentra \
    && install -d -o avyentra -g avyentra /workspace/state
COPY . .
USER avyentra
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --no-access-log"]
