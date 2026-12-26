"""The compiled inner loops (native/plan_kernels.c), when there is a build for this machine; else LIB is None and the
plan works with numpy alone. Compile test only: the build is read from HEISHAOPT_NATIVE."""
from __future__ import annotations

import ctypes
import os

import numpy as np

_PATH = os.environ.get("HEISHAOPT_NATIVE")
LIB = ctypes.CDLL(_PATH) if _PATH else None
if LIB is not None:
    LIB.distinct_rows.restype = ctypes.c_int64
    LIB.blend.restype = LIB.transpose.restype = LIB.spread.restype = LIB.best.restype = None

_I = ctypes.c_int64


def _p(a, kind):
    a = np.ascontiguousarray(a, kind)
    return a, ctypes.c_void_p(a.ctypes.data)


def blend(rows, low, high, share, add=None):
    rows, r = _p(rows, np.float32)
    low, a = _p(low, np.int64)
    high, b = _p(high, np.int64)
    share, s = _p(np.ravel(share), np.float32)
    add, c = _p(np.ravel(add), np.float32) if add is not None else (None, None)
    out = np.empty((len(low), rows.shape[1]), np.float32)
    LIB.blend(r, _I(rows.shape[1]), _I(len(low)), a, b, s, c, ctypes.c_void_p(out.ctypes.data))
    return out


def transpose(rows):
    rows, r = _p(rows, np.float32)
    out = np.empty(rows.shape[::-1], np.float32)
    LIB.transpose(r, _I(rows.shape[0]), _I(rows.shape[1]), ctypes.c_void_p(out.ctypes.data))
    return out


def spread(found, which):
    found, f = _p(found, np.float32)
    flat, w = _p(which.ravel(), np.int64)
    out = np.empty((*which.shape, len(found)), np.float32)
    LIB.spread(f, _I(found.shape[0]), _I(found.shape[1]), w, _I(flat.size), ctypes.c_void_p(out.ctypes.data))
    return out


def best(table, look, levels, stride, few, big):
    values, v = _p(table.values, np.float32)
    at, a = _p(look.at, np.int64)
    weights, w = _p(look.weights, np.float32)
    corners, c = _p(look.corners, np.int64)
    cost, q = _p(look.cost, np.float32)
    ends, e = _p(table.drop_ends, np.int64)
    sample, s = _p(np.linspace(0, table.columns - 1, few), np.int64)
    out = np.empty((look.points, table.columns), np.float32)
    LIB.best(v, _I(values.shape[0]), _I(values.shape[1]), a, w, _I(len(corners)), c, q, _I(cost.shape[1]), e,
             _I(look.points), _I(levels), _I(stride), _I(few), s, ctypes.c_float(big), ctypes.c_void_p(out.ctypes.data))
    return out


def distinct_rows(rows):
    rows, r = _p(rows, np.float32)
    found, first = np.empty(len(rows), np.int64), np.empty(len(rows), np.int64)
    n = LIB.distinct_rows(r, _I(len(rows)), _I(rows.shape[1]), ctypes.c_void_p(found.ctypes.data),
                          ctypes.c_void_p(first.ctypes.data))
    if n < 0:
        raise MemoryError
    return found, first[:n]
