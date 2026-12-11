"""Simple model, ML variants (study): electricity at a heat P(Q, Ta, Tw) learned from the table points only.

Training data: the Model files' table_points (Panasonic + KEYMARK incl. min-load points) of --models. Targets log P.
Learners (--learner):
  poly2, poly3   ridge polynomial in (Ta, Tw, Q) (standardised), degree 2 / 3
  phys           ridge on physics features: log Q, log lift (Tw+3 − Ta + 5·Q/5), Ta, Tw, Q, (Q/5)², lift·Q
  gp             Gaussian process (RBF ARD + white noise) on the standardised inputs
  lgbm           LightGBM (small trees; few points: a reference, not expected to win)
  knn            k nearest neighbours (k 4, distance weighted)
  hybrid         the v9d physics (parameters --hybrid-params, a v9d JSON) × a GP on the log residual
Scores: leave-one-out MAPE/bias of the electricity per Model and source. Export: the learned P on a grid (Ta −20..20
by 1 K, Tw 20..60 by 2.5 K, Q 0.5..10 by 0.25 kW) as models/<name>.json for evaluation without numpy (trilinear).
Packages: numpy, scikit-learn, lightgbm are installed at run time when missing (pip; the job's own environment).
"""
import argparse
import json
import math
import os
import subprocess
import sys
import time


def _ensure(pkgs):
    missing = []
    for mod, pip in pkgs:
        try:
            __import__(mod)
        except ImportError:
            missing.append(pip)
    if missing:
        subprocess.check_call([sys.executable, '-m', 'pip', 'install', '-q', *missing])


_ensure([('numpy', 'numpy'), ('sklearn', 'scikit-learn'), ('lightgbm', 'lightgbm')])
import numpy as np  # noqa: E402

from . import simple_v9 as v9  # noqa: E402

TA = [float(t) for t in range(-20, 21)]
TW = [20.0 + 2.5 * i for i in range(17)]
QS = [0.5 + 0.25 * i for i in range(39)]


def load(models):
    X, y, meta = [], [], []
    for m in models:
        pts, lim = v9.read_model(m)
        for x in pts:
            X.append([x['ta'], x['tw'], x['q']])
            y.append(math.log(x['p']))
            meta.append({'model': m, 'src': x['src']})
    return np.array(X), np.array(y), meta


def feats(X, kind):
    ta, tw, q = X[:, 0], X[:, 1], X[:, 2]
    if kind == 'phys':
        lift = np.maximum(5.0, tw + 3 - ta + 5 * q / 5)
        return np.column_stack([np.log(q), np.log(lift), ta, tw, q, (q / 5) ** 2, lift * q / 100])
    from sklearn.preprocessing import PolynomialFeatures
    deg = 2 if kind == 'poly2' else 3
    return PolynomialFeatures(deg, include_bias=False).fit_transform(X / np.array([10.0, 20.0, 3.0]))


def make(kind, hybrid_par=None):
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.linear_model import RidgeCV
    if kind in ('poly2', 'poly3', 'phys'):
        class Lin:
            def fit(self, X, y):
                self.m = make_pipeline(StandardScaler(), RidgeCV(alphas=np.logspace(-4, 2, 25))).fit(feats(X, kind), y)
                return self

            def predict(self, X):
                return self.m.predict(feats(X, kind))
        return Lin()
    if kind in ('gp', 'hybrid'):
        from sklearn.gaussian_process import GaussianProcessRegressor
        from sklearn.gaussian_process.kernels import RBF, WhiteKernel, ConstantKernel as C

        class GP:
            def base(self, X):
                if kind != 'hybrid':
                    return np.zeros(len(X))
                out = []
                for ta, tw, q in X:
                    try:
                        from . import simple_v9d as v9d
                        p, f, te = v9d.power(hybrid_par, q, ta, tw, v9.rh_test(ta), 5.0)
                        out.append(math.log(p))
                    except Exception:
                        out.append(float('nan'))
                return np.array(out)

            def fit(self, X, y):
                b = self.base(X)
                ok = np.isfinite(b)
                self.sc = StandardScaler().fit(X[ok])
                k = C(0.1) * RBF(length_scale=[1.0, 1.0, 1.0], length_scale_bounds=(0.05, 50)) + WhiteKernel(1e-3, (1e-6, 1e-1))
                self.gp = GaussianProcessRegressor(k, normalize_y=True, n_restarts_optimizer=3, random_state=0)
                self.gp.fit(self.sc.transform(X[ok]), (y - b)[ok])
                return self

            def predict(self, X):
                b = self.base(X)
                return b + self.gp.predict(self.sc.transform(X))
        return GP()
    if kind == 'lgbm':
        import lightgbm as lgb

        class L:
            def fit(self, X, y):
                self.m = lgb.LGBMRegressor(n_estimators=400, learning_rate=0.03, num_leaves=7, min_child_samples=3,
                                           verbose=-1).fit(X, y)
                return self

            def predict(self, X):
                return self.m.predict(X)
        return L()
    if kind == 'knn':
        from sklearn.neighbors import KNeighborsRegressor

        class K:
            def fit(self, X, y):
                self.sc = StandardScaler().fit(X)
                self.m = KNeighborsRegressor(4, weights='distance').fit(self.sc.transform(X), y)
                return self

            def predict(self, X):
                return self.m.predict(self.sc.transform(X))
        return K()
    raise SystemExit(f'unknown learner {kind}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--name', required=True)
    ap.add_argument('--models', default='MDC05J3E5')
    ap.add_argument('--learner', default='gp')
    ap.add_argument('--hybrid-params', default='')
    a, _ = ap.parse_known_args()
    t0 = time.time()
    models = a.models.split(',')
    X, y, meta = load(models)
    hp = None
    if a.learner == 'hybrid':
        hp = json.load(open(a.hybrid_params))['params']
    # leave-one-out
    pred = np.zeros(len(y))
    for i in range(len(y)):
        tr = np.arange(len(y)) != i
        pred[i] = make(a.learner, hp).fit(X[tr], y[tr]).predict(X[i:i + 1])[0]
    err = 100 * (np.exp(pred - y) - 1)
    groups = {}
    for e, m in zip(err, meta):
        for k in ('all', m['src'], m['model'], f"{m['model']}:{m['src']}"):
            groups.setdefault(k, []).append(float(e))
    scores = {k: {'n': len(v), 'mape': round(sum(map(abs, v)) / len(v), 2), 'bias': round(sum(v) / len(v), 2)}
              for k, v in groups.items()}
    model = make(a.learner, hp).fit(X, y)
    G = np.array([[ta, tw, q] for ta in TA for tw in TW for q in QS])
    grid = np.exp(model.predict(G)).round(4).tolist()
    doc = {'study': 'simple_ml', 'learner': a.learner, 'models': models, 'seconds': round(time.time() - t0, 1),
           'n_points': len(y), 'loo': scores, 'grid': {'ta': TA, 'tw': TW, 'q': QS, 'p': grid}}
    os.makedirs('models', exist_ok=True)
    json.dump(doc, open(f'models/{a.name}.json', 'w'))
    lines = [f"# {a.name}: simple ML ({a.learner}) on {', '.join(models)} table points ({len(y)})", '',
             'leave-one-out electricity n/MAPE/bias: ' + '  '.join(f"{k} {v['n']}/{v['mape']}/{v['bias']:+}"
                                                                    for k, v in sorted(scores.items())),
             f"time: {doc['seconds']} s"]
    open(f'models/{a.name}_units.md', 'w').write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
