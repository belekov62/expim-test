FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir fastapi uvicorn
COPY app ./app
COPY mock_api ./mock_api
ENV EXPIM_DB=/data/expim.db
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/products')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
