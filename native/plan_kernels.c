/* The plan's inner loops in C, for the compile test (branch plan-compiled). Plain C without Python's own interface, read
 * with ctypes: one build per processor works for every Python version. Same rules as plan/heat_search.py. */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef int64_t I;

/* rows[k] = low[k]·(1 − share[k]) + high[k]·share[k] + add[k] */
void blend(const float *in, I width, I n, const I *low, const I *high, const float *share, const float *add, float *out) {
    for (I k = 0; k < n; k++) {
        const float *restrict a = in + low[k] * width, *restrict b = in + high[k] * width;
        float *restrict to = out + k * width;
        const float s = share[k], r = 1.0f - s, c = add ? add[k] : 0.0f;
        for (I i = 0; i < width; i++) to[i] = a[i] * r + b[i] * s + c;
    }
}

void transpose(const float *in, I rows, I cols, float *out) {
    enum { B = 16 };
    for (I r0 = 0; r0 < rows; r0 += B)
        for (I c0 = 0; c0 < cols; c0 += B)
            for (I r = r0; r < rows && r < r0 + B; r++)
                for (I c = c0; c < cols && c < c0 + B; c++) out[c * rows + r] = in[r * cols + c];
}

/* out[m][p] = found[p][which[m]] */
void spread(const float *found, I points, I cols, const I *which, I m, float *out) {
    enum { B = 64 };
    for (I p0 = 0; p0 < points; p0 += B)
        for (I k = 0; k < m; k++)
            for (I p = p0; p < points && p < p0 + B; p++) out[k * points + p] = found[p * cols + which[k]];
}

typedef struct {
    const float *values; I rows, cols; const I *at; const float *w; I nc; const I *corners;
    const float *cost; I nd; const I *ends; I points;
} Look;

/* the least of `best` and the values at a place; whether any got less */
static int read_least(const Look *l, I place, float *restrict best) {
    const float *restrict v[4]; float w[4];
    for (I c = 0; c < l->nc; c++) {
        I row = l->at[place] + l->corners[c];
        v[c] = l->values + (row < 0 ? 0 : row >= l->rows ? l->rows - 1 : row) * l->cols;
        w[c] = l->w[place * l->nc + c];
    }
    int better = 0;
    for (I d = 0; d < l->nd; d++) {
        const float add = l->cost[place * l->nd + d];
        const I a = l->ends[d], b = l->ends[d + 1];
        if (l->nc == 4)
            for (I j = a; j < b; j++) {
                float x = v[0][j] * w[0] + v[1][j] * w[1] + v[2][j] * w[2] + v[3][j] * w[3] + add;
                better |= x < best[j];
                best[j] = x < best[j] ? x : best[j];
            }
        else
            for (I j = a; j < b; j++) {
                float x = v[0][j] * w[0] + v[1][j] * w[1] + add;
                better |= x < best[j];
                best[j] = x < best[j] ? x : best[j];
            }
    }
    return better;
}

static void walk(const Look *l, I point, I levels, char *todo, char *done, float *best) {
    for (int any = 1; any;) {
        any = 0;
        for (I k = 0; k < levels; k++) {
            if (!todo[k]) continue;
            todo[k] = 0;
            if (done[k]) continue;
            done[k] = 1; any = 1;
            if (read_least(l, k * l->points + point, best)) {
                if (k > 0 && !done[k - 1]) todo[k - 1] = 1;
                if (k + 1 < levels && !done[k + 1]) todo[k + 1] = 1;
            }
        }
    }
}

/* HeatSearch.best (search = 1) or Table.read_all (levels = 1, search = 0) */
void best(const float *values, I rows, I cols, const I *at, const float *w, I nc, const I *corners, const float *cost, I nd,
          const I *ends, I points, I levels, I stride, I few, const I *sample, float big, float *out) {
    Look l = {values, rows, cols, at, w, nc, corners, cost, nd, ends, points};
    for (I i = 0; i < points * cols; i++) out[i] = big;
    char todo[256], done[256], valley[256];
    if (levels > 256) return;
    I ns = (levels + stride - 1) / stride, drop[64];
    float v[86][64];
    for (I s = 0; s < few; s++)
        for (drop[s] = 0; drop[s] + 1 < nd && sample[s] >= ends[drop[s] + 1];) drop[s]++;
    for (I p = 0; p < points; p++) {
        float *b = out + p * cols;
        memset(done, 0, levels);
        if (levels <= stride + 1 || cols <= few) {
            memset(todo, 1, levels);
            walk(&l, p, levels, todo, done, b);
            continue;
        }
        I least[64] = {0};
        for (I k = 0; k < ns; k++) {
            I place = k * stride * points + p;
            for (I s = 0; s < few; s++) {
                float x = cost[place * nd + drop[s]];
                for (I c = 0; c < nc; c++) x += values[(at[place] + corners[c]) * cols + sample[s]] * w[place * nc + c];
                v[k][s] = x;
                if (x < v[least[s]][s]) least[s] = k;
            }
        }
        memset(valley, 0, levels);
        for (I k = 0; k < ns; k++)
            for (I s = 0; s < few; s++)
                if ((k == 0 || v[k][s] < v[k - 1][s]) && (k == ns - 1 || v[k][s] <= v[k + 1][s])) valley[k * stride] = 1;
        for (I a = 1; a < few; a++)                      /* the median place */
            for (I c = a; c > 0 && least[c] < least[c - 1]; c--) { I t = least[c]; least[c] = least[c - 1]; least[c - 1] = t; }
        I mid = few % 2 ? least[few / 2] : (least[few / 2 - 1] + least[few / 2]) / 2;
        memset(todo, 0, levels);
        todo[mid * stride] = 1;
        walk(&l, p, levels, todo, done, b);
        for (I k = 0; k < levels; k++)
            todo[k] = k == 0 || k == levels - 1 || valley[k] || valley[k - 1] || valley[k + 1];
        walk(&l, p, levels, todo, done, b);
    }
}

/* found[k]: the number of row k among the distinct rows, in order of first sight; first[]: where each was first seen */
I distinct_rows(const float *rows, I n, I width, I *found, I *first) {
    I size = 16, count = 0;
    while (size < 2 * n) size *= 2;
    I *table = malloc(size * sizeof(I));
    if (!table) return -1;
    for (I i = 0; i < size; i++) table[i] = -1;
    for (I k = 0; k < n; k++) {
        const uint32_t *a = (const uint32_t *)(rows + k * width);
        uint64_t h = 1469598103934665603ULL;
        for (I i = 0; i < width; i++) h = (h ^ a[i]) * 1099511628211ULL;
        h ^= h >> 32;
        I slot = h & (size - 1);
        while (table[slot] >= 0 && memcmp(rows + first[table[slot]] * width, a, width * 4)) slot = (slot + 1) & (size - 1);
        if (table[slot] < 0) { first[count] = k; table[slot] = count++; }
        found[k] = table[slot];
    }
    free(table);
    return count;
}
