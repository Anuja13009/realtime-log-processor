FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN useradd --create-home app
COPY logflow logflow
COPY static static
USER app
CMD ["uvicorn", "logflow.api:app", "--host", "0.0.0.0", "--port", "8000"]
