FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && pip check
COPY server.py .
USER 65532:65532
CMD ["sh", "-c", "exec python -m uvicorn server:application --factory --host 0.0.0.0 --port ${PORT:-8080} --no-access-log --no-proxy-headers"]
