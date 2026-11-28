# jupyter template
JupyterLab + VS Code on `images/jupyter` (Ubuntu 24.04, Python venv `/opt/jupyter` with pandas, NumPy, SciPy,
scikit-learn, matplotlib, seaborn, pyarrow; kernel "Python 3 (Dev Hub)"). Same isolation, limits, secrets mount and
network profiles as `ubuntu-server` - `main.tf` is **generated** by `scripts/gen-templates.py` (edit the generator).
- JupyterLab runs on 127.0.0.1:8888 behind the Coder app proxy (path-based app `jupyter`; Coder authenticates, the
  Jupyter token/password are off). The portal shows a **JupyterLab** button for running workspaces.
- `gpu` parameter (bool, default off): passes all host GPUs (`--gpus all`). Needs a GPU host with the NVIDIA container
  toolkit - **untested on the PoC box (no GPU)**; on a CPU-only host leave it off or the start fails. CUDA wheels
  (torch, cupy) are installed per project into a user venv.
- Schedule (policy.json): 8 h default TTL, 2 h activity bump.
