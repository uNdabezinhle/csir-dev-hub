# CSIR Dev Hub - Jupyter data-science workspace (on the Ubuntu Server image: code-server, git, sudo, user coder)
# GPU: the template passes --gpus all when the 'gpu' parameter is on (host needs the NVIDIA container toolkit);
# the image itself stays CPU-only - CUDA wheels (torch, cupy) are installed per project into the user venv.
ARG BASE=csir-devhub/ubuntu-server:24.04
FROM ${BASE}
USER root
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN python3 -m venv /opt/jupyter \
    && /opt/jupyter/bin/pip install --no-cache-dir "jupyterlab>=4.4,<5" ipykernel ipywidgets \
         numpy pandas scipy scikit-learn matplotlib seaborn pyarrow \
    && /opt/jupyter/bin/python -m ipykernel install --name devhub --display-name "Python 3 (Dev Hub)" --prefix /usr/local \
    && ln -s /opt/jupyter/bin/jupyter /usr/local/bin/jupyter \
    && rm -rf /root/.cache
LABEL org.csir.devhub.image="jupyter"
USER coder
WORKDIR /home/coder
