"""Stratified fit rows (tools/modelbuild/joint_fit.stratified_rows): every outdoor bin an equal share of the budget,
a sparse bin keeps all its rows and passes the rest on, the budget is met exactly when there are enough rows, and
inside a dense bin the power terciles are filled the same way."""
import os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from tools.modelbuild import joint_fit as JF

rnd = random.Random(1)
pool = []
for out, n in ((-9, 30), (-4, 200), (0, 3000), (5, 9000), (10, 6000), (15, 2000)):
    pool += [(u, {'out': out + rnd.random(), 'pel': rnd.random() * 2}) for u in (1, 2) for _ in range(n // 2)]
take, rep = JF.stratified_rows(pool, 1200)
assert len(take) == 1200, len(take)
assert rep['<-7'] == (30, 30) and rep['-7..-2'] == (200, 200)        # sparse: all rows
dense = [rep[b][1] for b in ('-2..2', '2..7', '7..12', '>12')]
assert max(dense) - min(dense) <= 1 and sum(dense) == 970, rep      # the rest evenly
take2, rep2 = JF.stratified_rows(pool, 1200, by_hz=True)
assert len(take2) == 1200 and rep2 == rep
b = sorted((x[1]['pel'] for x in take2 if 2 <= x[1]['out'] < 7))
# terciles of the bin's power: about a third of the taken rows in each
xs = sorted(x[1]['pel'] for x in pool if 2 <= x[1]['out'] < 7)
t1, t2 = xs[len(xs) // 3], xs[2 * len(xs) // 3]
c = [sum(v < t1 for v in b), sum(t1 <= v < t2 for v in b), sum(v >= t2 for v in b)]
assert max(c) - min(c) <= 1, c
small, rs = JF.stratified_rows(pool[:50], 1200)                      # fewer rows than the budget: all of them
assert len(small) == 50
print("stratified rows ok", rep)

# soft: shares ∝ sqrt(rows) (a bin smaller than its share keeps all), the budget met; the mild bins keep more than with
# equal shares, the cold ones far more than their natural share
import math
take3, rep3 = JF.stratified_rows(pool, 1200, power=0.5)
assert len(take3) == 1200, len(take3)
assert rep3['2..7'][1] > rep['2..7'][1] and rep3['<-7'][1] > 30 * 1200 / len(pool) * 5
r = rep3['2..7'][1] / rep3['>12'][1]
assert abs(r - math.sqrt(9000 / 2000)) < 0.05, r
_, rep4 = JF.stratified_rows(pool, 6000, power=0.5)                 # a larger budget: the small bins keep all
assert rep4['<-7'] == (30, 30) and rep4['-7..-2'] == (200, 200), rep4
print("soft stratified rows ok", rep3)
