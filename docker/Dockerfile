# DELTA closed-loop (AI2-THOR + ProcTHOR) GPU image.
# Build from repo root:  docker build -f docker/Dockerfile -t delta-cl .
FROM nvidia/cuda:12.1.1-cudnn8-runtime-ubuntu22.04

ENV DEBIAN_FRONTEND=noninteractive \
    NVIDIA_VISIBLE_DEVICES=all \
    NVIDIA_DRIVER_CAPABILITIES=all \
    PATH=/opt/conda/bin:$PATH \
    PYTHONUNBUFFERED=1

# Build tools (Fast Downward, VAL), Vulkan loader (AI2-THOR CloudRendering)
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential cmake git wget curl ca-certificates \
        flex bison python3 \
        libvulkan1 vulkan-tools mesa-vulkan-drivers \
        libgl1 libegl1 libglib2.0-0 pciutils \
    && rm -rf /var/lib/apt/lists/*

# Python 3.8 (same as DELTA README)
RUN wget -q https://repo.anaconda.com/miniconda/Miniconda3-py38_23.11.0-2-Linux-x86_64.sh -O /tmp/mc.sh \
    && bash /tmp/mc.sh -b -p /opt/conda && rm /tmp/mc.sh \
    && conda clean -afy

# VAL (Validate on PATH)
RUN git clone https://github.com/KCL-Planning/VAL.git /opt/VAL \
    && cd /opt/VAL && bash scripts/linux/build_linux64.sh all Release \
    && tar -xzf build/linux64/Release/Val--Linux.tar.gz -C /usr/local --strip-components=1 \
    && rm -rf /opt/VAL

# Python dependencies
COPY requirements.txt requirements-closed-loop.txt /tmp/req/
RUN pip install --no-cache-dir -r /tmp/req/requirements.txt \
    && pip install --no-cache-dir -r /tmp/req/requirements-closed-loop.txt

# pddlgym_planners from source; first FD() call clones and builds Fast Downward
RUN git clone https://github.com/ronuchit/pddlgym_planners.git /opt/pddlgym_planners \
    && pip install --no-cache-dir -e /opt/pddlgym_planners \
    && python -c "from pddlgym_planners.fd import FD; FD()"

# The repo is bind-mounted with the host user as owner; let root use git on it
RUN git config --global --add safe.directory /workspace
WORKDIR /workspace
CMD ["bash"]
