FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir fastapi uvicorn[standard] pydantic httpx pypdf pypdfium2 pillow
COPY packages/contracts ./packages/contracts
COPY packages/doclens-ocr ./packages/doclens-ocr
RUN pip install --no-cache-dir -e packages/contracts -e packages/doclens-ocr
EXPOSE 8090
CMD ["uvicorn", "doclens_ocr.server:app", "--host", "0.0.0.0", "--port", "8090"]
