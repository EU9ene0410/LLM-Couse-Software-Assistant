# 3.14-slim follows the patch release; inspect and record its digest when building.
# Docker is not installed on the implementation machine: this image is NOT yet verified.
ARG PYTHON_IMAGE=python:3.14-slim
FROM ${PYTHON_IMAGE}
COPY docker/requirements.txt /opt/swe-requirements.txt
RUN python -m pip install --no-cache-dir -r /opt/swe-requirements.txt
ENV PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
USER 65534:65534
WORKDIR /tmp
CMD ["python", "--version"]
