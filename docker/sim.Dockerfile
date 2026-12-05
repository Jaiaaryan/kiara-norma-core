# Python sim / robot server (MuJoCo, planning, ruckig, OpenCV vision, Feetech bridge).
FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.12.6 /uv /uvx /bin/
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PROJECT_ENVIRONMENT=/opt/venv PYTHONUNBUFFERED=1
WORKDIR /app/sim
# Vibe deploys programs to the Pi Zero over ssh (sshpass for the password-only Pi account)
RUN apt-get update && apt-get install -y --no-install-recommends openssh-client sshpass && rm -rf /var/lib/apt/lists/*
# "hardware" = Feetech servo SDK + pyserial for real mode (USB servo adapters)
ARG SIM_EXTRAS="hardware"
COPY sim/pyproject.toml sim/uv.lock ./
RUN uv sync --frozen --no-install-project $(for e in $SIM_EXTRAS; do printf -- "--extra %s " "$e"; done)
COPY sim/ ./
# the twin loads the ElRobot + gripper meshes from the web app's public folder
COPY public/models/elrobot /app/public/models/elrobot
ENV PYTHONPATH=/app/sim PATH="/opt/venv/bin:$PATH"
EXPOSE 8765
HEALTHCHECK --interval=10s --timeout=3s --start-period=40s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8765/api/health', timeout=2).status == 200 else 1)"
CMD ["uvicorn", "benchsim.server:app", "--host", "0.0.0.0", "--port", "8765"]
