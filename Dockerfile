FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml ./
COPY pulmohub ./pulmohub
COPY edge ./edge
RUN pip install --no-cache-dir . && useradd -r -m pulmohub && mkdir -p /data && chown pulmohub /data
USER pulmohub
ENV PULMOHUB_DB_URL=sqlite:////data/pulmohub.db PULMOHUB_EVIDENCE_DIR=/data/evidence PULMOHUB_WAVEFORM_DIR=/data/waveforms
EXPOSE 8000 2575
CMD ["pulmohub", "serve", "--host", "0.0.0.0"]
