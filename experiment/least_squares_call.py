"""Run NumPy least squares and retain the evidence for the exact call."""

import hashlib
import inspect
import math
import platform
import warnings

import numpy as np


_OMITTED = object()


def observed_signature(function):
    try:
        return str(inspect.signature(function))
    except (TypeError, ValueError):
        return None


def array_identity(array):
    digest = hashlib.sha256()
    digest.update(f"{array.dtype.str}:{array.shape}:".encode("ascii"))
    digest.update(array.tobytes(order="C"))
    return {"shape": list(array.shape), "dtype": array.dtype.str, "sha256": digest.hexdigest()}


def fit_lstsq(matrix, response, *, rcond=_OMITTED):
    """Return NumPy's original result tuple and an audit for numeric ndarray inputs."""
    matrix = np.asarray(matrix)
    response = np.asarray(response)
    keywords = {}
    if rcond is not _OMITTED:
        if rcond is not None:
            rcond = float(rcond)
            if not math.isfinite(rcond):
                raise ValueError("Explicit rcond must be finite or None")
        keywords["rcond"] = rcond

    solver = np.linalg.lstsq
    record = {
        "python_version": platform.python_version(),
        "numpy_version": np.__version__,
        "callable": f"{solver.__module__}.{solver.__qualname__}",
        "signature": observed_signature(solver),
        "keywords": keywords,
        "matrix": array_identity(matrix),
        "response": array_identity(response),
    }
    with warnings.catch_warnings(record=True) as captured:
        warnings.simplefilter("always")
        fit = solver(matrix, response, **keywords)

    coefficients, residuals, rank, singular_values = fit
    error = matrix @ coefficients - response
    record.update({
        "warnings": [{"category": w.category.__name__, "message": str(w.message)} for w in captured],
        "rank": int(rank),
        "singular_values": singular_values.tolist(),
        "solver_residual_sumsq": residuals.tolist(),
        "recomputed_sse": np.sum(np.abs(error) ** 2, axis=0).tolist(),
    })
    return fit, record
