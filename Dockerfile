FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY scripts/ scripts/
COPY cloud/ cloud/
RUN python -m compileall -q scripts cloud && python scripts/test_radar.py
ENV PORT=8080
CMD ["sh","-c","exec gunicorn --bind :$PORT --workers 1 --threads 2 --timeout 100 cloud.app:app"]
