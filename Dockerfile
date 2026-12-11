FROM node:24-slim AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY alembic.ini start.sh ./
COPY migrations ./migrations
COPY app ./app
COPY scripts ./scripts
COPY --from=frontend /frontend/dist ./frontend/dist
RUN sed -i 's/\r$//' start.sh
EXPOSE 8000
CMD ["bash", "start.sh"]