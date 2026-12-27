# Hugging Face Spaces Dockerfile (single port 7860)
# Builds the clean SQLite warehouse during image build from the official dataset zip,
# runs all 30 data quality tests, removes temporary CSVs, and starts FastAPI.

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1
WORKDIR /app

# Create non-root user (Hugging Face Spaces best practice)
RUN useradd -m -u 1000 user

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=user:user . .

# Download official dataset, build clean data/tomato.db, verify 30/30 tests, and clean up raw CSVs.
RUN python -c "import urllib.request, zipfile, pathlib; \
    urllib.request.urlretrieve('https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832535136-tomato_ads_v1.zip', '/tmp/tomato.zip'); \
    zipfile.ZipFile('/tmp/tomato.zip').extractall('/tmp/raw_tomato'); \
    print('Extracted:', list(pathlib.Path('/tmp/raw_tomato').rglob('*.csv')))" \
 && python -c "import pathlib, subprocess, sys; \
    raw = next(pathlib.Path('/tmp/raw_tomato').rglob('orders.csv')).parent; \
    subprocess.check_call([sys.executable, 'etl/build_db.py', '--raw-dir', str(raw)]); \
    subprocess.check_call([sys.executable, 'etl/run_tests.py'])" \
 && rm -rf /tmp/tomato.zip /tmp/raw_tomato \
 && chown -R user:user /app

USER user
EXPOSE 7860

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "7860"]
