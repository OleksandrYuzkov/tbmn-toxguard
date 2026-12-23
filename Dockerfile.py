FROM python:3.12-slim
WORKDIR /app
COPY requirements-service.txt .
RUN pip install --no-cache-dir -r requirements-service.txt
COPY common ./common
COPY api ./api
COPY oracle ./oracle
COPY ml/__init__.py ml/text.py ml/config.py ./ml/
COPY ml/service ./ml/service
COPY ml/artifacts/serve ./ml/artifacts/serve
COPY frontend ./frontend
COPY contracts/artifacts/contracts ./contracts/artifacts/contracts
ENV PYTHONUNBUFFERED=1
