FROM python:3.12-slim
COPY runner.py /opt/codeforge/runner.py
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 65534:65534
WORKDIR /workspace
ENTRYPOINT ["python", "-I", "/opt/codeforge/runner.py"]
