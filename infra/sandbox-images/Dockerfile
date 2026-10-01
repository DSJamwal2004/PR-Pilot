FROM python:3.12-slim

# Create a non-root user (uid 10001)
RUN groupadd -g 10001 sandbox && \
    useradd -u 10001 -g 10001 -m -s /bin/bash sandbox

# Install standard testing tools
RUN pip install --no-cache-dir pytest

# Remove compilers and unnecessary tools to reduce attack surface
RUN apt-get update && \
    apt-get purge -y --auto-remove gcc g++ make libc6-dev dpkg-dev && \
    rm -rf /var/lib/apt/lists/*

# Set up directories
RUN mkdir -p /workspace /out && \
    chown 10001:10001 /workspace /out

# Switch to the non-root user
USER 10001
WORKDIR /workspace

# Set strict environment variables
ENV HOME=/tmp \
    PATH=/usr/local/bin:/usr/bin:/bin \
    PYTHONHASHSEED=random \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Default command (overridden by executor)
CMD ["python", "-V"]
