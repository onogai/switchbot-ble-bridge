FROM python:3.12-slim AS upstream
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
RUN git clone https://github.com/KifKick/ha-switchbot-ble.git /upstream && git -C /upstream checkout --detach 45a87645f085849c81c863cc081d7de549abe972

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app
WORKDIR /app
RUN pip install --no-cache-dir bleak==3.1.0 bleak-retry-connector==4.7.1 cryptography==51.0.1 aiohttp==3.14.5 paho-mqtt==2.2.0
COPY --from=upstream /upstream/custom_components/ha_switchbot_ble/sbble /app/sbble
COPY bridge.py ble_worker.py journal.py mqtt_output.py provision.py /app/
RUN groupadd -g 10001 bridge && useradd -u 10001 -g 10001 -M bridge
USER 10001:10001
ENTRYPOINT ["python", "/app/bridge.py"]
CMD ["--config", "/config/config.json"]
