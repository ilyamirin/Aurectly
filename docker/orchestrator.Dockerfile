FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app/apps/orchestrator

WORKDIR /app

COPY apps/orchestrator/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY apps/orchestrator /app/apps/orchestrator
COPY seed_data /app/seed_data
COPY assignments /app/assignments

CMD ["python", "-m", "recruiter.main"]

