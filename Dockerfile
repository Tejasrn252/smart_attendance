FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 APP_ENV=production \
    CAMERA_MODE=browser TZ=Asia/Kolkata OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
WORKDIR /srv/attendance
RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 libgomp1 tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --no-create-home attendance
COPY requirements-cloud.txt ./
RUN pip install --no-cache-dir -r requirements-cloud.txt && pip check \
    && python -c "import cv2; cv2.face.LBPHFaceRecognizer_create(); cv2.face.StandardCollector_create()"
COPY app.py camera_service.py cloud.py config.py extensions.py models.py serve.py ./
COPY templates/ templates/
COPY static/ static/
COPY data/haarcascades/ data/haarcascades/
EXPOSE 8080
CMD ["python", "cloud.py"]
