FROM cgr.dev/chainguard/python:latest-dev AS builder
WORKDIR /home/nonroot
COPY pyproject.toml ./
COPY app/ ./app/
RUN pip install --no-cache-dir --target=/home/nonroot/packages .

FROM cgr.dev/chainguard/python:latest
WORKDIR /app
COPY --from=builder /home/nonroot/packages /app/packages
COPY app/ ./app/
ENV PYTHONPATH=/app/packages
ENV PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
