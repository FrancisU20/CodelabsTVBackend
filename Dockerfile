FROM python:3.14-slim-trixie@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates tzdata && rm -rf /var/lib/apt/lists/*
COPY tools/catalog-audit/requirements.txt tools/catalog-audit/cloud-requirements.txt ./
RUN pip install --no-cache-dir --only-binary=:all: -r cloud-requirements.txt
COPY tools/catalog-audit/*.py ./
USER 10001:10001
ENTRYPOINT ["python","cloud_job.py"]
