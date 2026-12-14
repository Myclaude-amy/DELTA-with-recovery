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
        libgl1 libglib2.0-0 pciutils \
    && rm -rf /var/lib/apt/lists/*

# Vulkan ICD for the NVIDIA driver: the container toolkit mounts the driver
# libraries (libGLX_nvidia) but not always this JSON, leaving only llvmpipe.
RUN mkdir -p /usr/share/vulkan/icd.d \
    && printf '{"file_format_version":"1.0.0","ICD":{"library_path":"libGLX_nvidia.so.0","api_version":"1.3.0"}}\n' \
       > /usr/share/vulkan/icd.d/nvidia_icd.json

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

WORKDIR /workspace
CMD ["bash"]
