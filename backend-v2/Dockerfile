FROM python:3.13-slim
WORKDIR /app
COPY backend/requirements.txt ./backend/requirements.txt
RUN python -m pip install --no-cache-dir -r backend/requirements.txt
COPY backend ./backend
COPY backend-v2 ./backend-v2
COPY gateway-v2 ./gateway-v2
COPY definitions ./definitions
COPY examples ./examples
ENV PYTHONPATH=/app/backend-v2:/app/gateway-v2
CMD ["python", "-m", "uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8002"]
