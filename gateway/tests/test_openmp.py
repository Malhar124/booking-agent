import subprocess
import sys

# torch starts its OpenMP pool for large ops. A second OpenMP runtime that also starts (faiss
# did) aborts the process with "OMP Error #15" or segfaults. A subprocess, so a crash fails
# this test instead of killing pytest.
SCRIPT = """
import importlib.util
import numpy as np
import gateway.api.main  # everything the gateway process imports
from gateway.core.cache import FlatIndex
if importlib.util.find_spec("torch"):
    import torch
    torch.ones(512, 512) @ torch.ones(512, 512)
index = FlatIndex(64)
index.add(np.arange(2000), np.random.rand(2000, 64).astype("float32"))
index.search(index.vecs[7], 4)
print("ok")
"""


def test_gateway_process_survives_torch_parallel_work():
    r = subprocess.run([sys.executable, "-c", SCRIPT], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stderr[-500:]
