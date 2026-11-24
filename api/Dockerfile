FROM python:3.12-slim
WORKDIR /srv
COPY requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock
# pymupdf sin dependencias: solo se usa para leer texto; sus extras (onnxruntime, numpy) suman ~240 MB
RUN pip install --no-cache-dir --no-deps pymupdf==2.1
COPY app ./app
COPY config ./config
RUN useradd --system --no-create-home apiuser
USER apiuser
CMD ["sh", "-c", "uvicorn app.main:app --host ${API_HOST:-127.0.0.1} --port ${API_PORT:-8000}"]
