FROM python:3.12-slim

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY agent-runtime/agent_runtime.py /app/agent_runtime.py

ENTRYPOINT ["python", "/app/agent_runtime.py"]
