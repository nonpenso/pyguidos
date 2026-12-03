"""
Install smoke test (not collected by pytest).

Checks that the pure-Python MSPA engine runs and coexists in one process with
Numba's parallel kernels.
"""
import numpy as np
from pyguidos.engine_mspa import segment_binary_patterns
from pyguidos import engine

a = np.full((300, 300), 2, dtype=np.uint8)
a[100:200, 100:200] = 1                  # a hole -> perforation classes
a[:, :5] = 0                             # some missing data
out = segment_binary_patterns(a, 1.0, 8, 1, 1)
assert out.shape == a.shape and out.dtype == np.uint8
fad = engine.compute_FAD(a, 27, 1)       # Numba parallel kernel
assert fad.shape == a.shape
out2 = segment_binary_patterns(a, 1.0, 8, 1, 1)
assert np.array_equal(out, out2)
print("ci_smoke: MSPA + Numba OK")
