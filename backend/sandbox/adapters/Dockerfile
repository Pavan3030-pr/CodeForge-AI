FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN apt-get update && apt-get install -y --no-install-recommends nodejs node-typescript g++ libc6-dev make cmake default-jdk-headless junit5 && rm -rf /var/lib/apt/lists/*
RUN command -v make && cmake --version && c++ --version
ARG ADAPTER
ENV CODEFORGE_ADAPTER=${ADAPTER} HOME=/tmp PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY runner.py /opt/codeforge/runner.py
USER 65534:65534
WORKDIR /workspace
ENTRYPOINT ["python", "-I", "/opt/codeforge/runner.py"]
