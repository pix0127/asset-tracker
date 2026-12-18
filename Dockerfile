FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Asia/Taipei
RUN apt-get update && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY paths.py .
COPY accounts.py .
COPY secrets_file.py .
COPY gmail ./gmail
COPY parsers ./parsers
COPY store ./store
COPY tools ./tools
COPY web ./web
EXPOSE 8780
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request as u;u.urlopen('http://127.0.0.1:8780/api/summary',timeout=4)"
CMD ["python", "-m", "store.daemon"]
