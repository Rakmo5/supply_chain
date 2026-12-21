FROM python:3.12-slim
WORKDIR /app
COPY services/requirements.txt ./services/requirements.txt
RUN pip install --no-cache-dir -r services/requirements.txt
COPY packages/contracts ./packages/contracts
COPY packages/doclens-ocr ./packages/doclens-ocr
RUN pip install --no-cache-dir -e packages/contracts -e packages/doclens-ocr
COPY services ./services
ENV PYTHONPATH=/app
EXPOSE 8000
CMD ["uvicorn", "services.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
