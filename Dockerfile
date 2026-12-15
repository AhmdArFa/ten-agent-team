FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY . /app

ENV TEAM_HOST=0.0.0.0
ENV TEAM_PORT=8765
ENV TEAM_DATA_DIR=/app/data

EXPOSE 8765
CMD ["python3", "run.py"]
