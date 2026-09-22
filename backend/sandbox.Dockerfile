# This image is built locally once. Runtime containers never pull images.
FROM python:3.12-alpine

RUN addgroup -S -g 10001 sandbox \
    && adduser -S -D -u 10001 -G sandbox sandbox

USER 10001:10001
WORKDIR /workspace

# -I ignores user-controlled Python environment settings; -B prevents .pyc writes.
ENTRYPOINT ["python", "-I", "-B", "/workspace/main.py"]
