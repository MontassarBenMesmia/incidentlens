FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py console.html ./
USER 10001
CMD ["uvicorn","api:app","--host","0.0.0.0","--port","8000"]
