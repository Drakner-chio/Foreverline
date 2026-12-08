# Build from the repo root:  docker build -f app/Dockerfile .
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY app/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app/foreverline_app ./foreverline_app
COPY site/static/fonts ./foreverline_app/static/fonts
RUN useradd -u 10001 -M app && mkdir /data && chown app /data
USER app
VOLUME /data
EXPOSE 8000
CMD ["uvicorn", "foreverline_app.main:app_factory", "--factory", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*", "--no-server-header", "--no-access-log"]
