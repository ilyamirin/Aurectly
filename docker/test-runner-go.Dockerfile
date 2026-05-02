FROM golang:1.25-alpine

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app/apps/test_runner

RUN apk add --no-cache python3

WORKDIR /app
COPY apps/test_runner /app/apps/test_runner
COPY assignments /app/assignments

CMD ["python3", "-m", "test_runner.worker"]

