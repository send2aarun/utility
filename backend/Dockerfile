FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# CACHEBUST forces this layer (and everything after it) to always rebuild,
# passed a fresh value by redeploy.sh on every run. Some Docker engines
# (seen on this Synology's older Docker package) fail to detect that files
# under app/ changed and silently reuse a stale cached layer even when the
# content on disk is genuinely different - this makes that class of bug
# impossible, without giving up caching for the slow pip install step above.
ARG CACHEBUST=1
COPY app ./app
RUN mkdir -p /app/data
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
