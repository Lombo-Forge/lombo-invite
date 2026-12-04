FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LOMBO_INVITE_BIND=0.0.0.0:8097
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . && useradd --system --no-create-home --uid 999 app && mkdir /data && chown app /data
USER app
VOLUME /data
EXPOSE 8097
HEALTHCHECK --interval=60s --timeout=5s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8097/healthz', timeout=4)"]
ENTRYPOINT ["lombo-invite"]
CMD ["serve"]
