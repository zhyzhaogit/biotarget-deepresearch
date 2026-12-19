FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir --upgrade pip && pip install --no-cache-dir .

EXPOSE 18100
CMD ["uvicorn", "biotarget.main:app", "--host", "0.0.0.0", "--port", "18100"]
