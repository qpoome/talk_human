FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/bot-server
COPY bot-server/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shared /srv/shared
COPY bot-server/app ./app
COPY bot-server/scripts ./scripts
COPY bot-server/.env.example .
RUN mkdir /data && chown 10001:10001 /data
USER 10001:10001
CMD ["python", "scripts/container.py"]
