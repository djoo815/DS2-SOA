# Django 6 requires Python >= 3.12 (the template's python:3.11 image cannot install it).
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8000 8501 50051
CMD ["sh", "docker/entrypoint.sh"]
