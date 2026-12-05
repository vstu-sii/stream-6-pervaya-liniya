FROM python:3.12-slim
WORKDIR /srv
COPY app/ app/
RUN install -d -o 65534 -g 65534 /srv/data
USER 65534:65534
EXPOSE 8000
CMD ["python", "-m", "app.server", "--host", "0.0.0.0"]
