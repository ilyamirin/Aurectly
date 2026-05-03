ARG NULLCLAW_BASE_IMAGE=aurecly/nullclaw:362e93f
FROM ${NULLCLAW_BASE_IMAGE}

USER 0:0

RUN apk add --no-cache ca-certificates curl go python3 py3-pip tzdata

WORKDIR /app

COPY apps/recruiter_bot/requirements.txt /tmp/recruiter_bot_requirements.txt
RUN pip install --break-system-packages --no-cache-dir -r /tmp/recruiter_bot_requirements.txt

COPY apps/recruiter_bot /app/apps/recruiter_bot
COPY assignments /app/assignments
COPY seed_data /app/seed_data
COPY scripts/aurecly-recruiter.sh /usr/local/bin/aurecly-recruiter

RUN chmod +x /usr/local/bin/aurecly-recruiter \
    && mkdir -p /app/state /app/submissions \
    && chown -R 65534:65534 /app/state /app/submissions

ENV PYTHONPATH=/app/apps/recruiter_bot
ENV ASSIGNMENTS_DIR=/app/assignments
ENV STATE_DIR=/app/state

USER 65534:65534

