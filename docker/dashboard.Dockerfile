FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app/apps/orchestrator

WORKDIR /app

RUN pip install --no-cache-dir streamlit==1.52.1 requests==2.32.5

COPY apps/orchestrator /app/apps/orchestrator
COPY apps/dashboard /app/apps/dashboard

CMD ["streamlit", "run", "apps/dashboard/app.py", "--server.address=0.0.0.0", "--server.port=8501"]

