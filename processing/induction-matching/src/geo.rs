//! Geometrie-Hilfen mit derselben Arithmetik wie numpy/Python in domaene.py.

pub type P2 = [f64; 2];

/// LINESTRING(x y, x y, ...) -> Punkte (wie `koords` in domaene.py)
pub fn wkt_linie(s: &str) -> Vec<P2> {
    let a = match s.find('(') {
        Some(a) => a,
        None => return vec![],
    };
    let inner = &s[a + 1..s.len() - 1];
    inner
        .split(',')
        .filter_map(|p| {
            let mut it = p.split_whitespace();
            let x = it.next()?.trim_start_matches('(').parse().ok()?;
            let y = it.next()?.trim_end_matches(')').parse().ok()?;
            Some([x, y])
        })
        .collect()
}

pub fn hyp(a: P2, b: P2) -> f64 {
    (a[0] - b[0]).hypot(a[1] - b[1])
}

/// kumulierte Länge (np.cumsum über np.hypot)
pub fn kum(c: &[P2]) -> Vec<f64> {
    let mut r = Vec::with_capacity(c.len());
    let mut s = 0.0;
    r.push(0.0);
    for w in c.windows(2) {
        s += (w[1][0] - w[0][0]).hypot(w[1][1] - w[0][1]);
        r.push(s);
    }
    r
}

/// np.interp(x, xp, fp)
pub fn interp(x: f64, xp: &[f64], fp: &[f64]) -> f64 {
    let n = xp.len();
    if n == 1 {
        return fp[0];
    }
    if x < xp[0] {
        return fp[0];
    }
    if x > xp[n - 1] {
        return fp[n - 1];
    }
    if x == xp[n - 1] {
        return fp[n - 1];
    }
    // größtes j mit xp[j] <= x, j < n - 1
    let mut lo = 0usize;
    let mut hi = n - 1;
    while hi - lo > 1 {
        let mid = (lo + hi) / 2;
        if xp[mid] <= x {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    let j = lo;
    let slope = (fp[j + 1] - fp[j]) / (xp[j + 1] - xp[j]);
    let mut r = slope * (x - xp[j]) + fp[j];
    if r.is_nan() {
        r = slope * (x - xp[j + 1]) + fp[j + 1];
        if r.is_nan() && fp[j] == fp[j + 1] {
            r = fp[j];
        }
    }
    r
}

/// Gitterindex für Kugelabfragen (Ersatz für cKDTree.query_ball_point, Ergebnis aufsteigend sortiert)
pub struct Gitter {
    zelle: f64,
    karte: std::collections::HashMap<(i64, i64), Vec<usize>>,
    pkt: Vec<P2>,
}

impl Gitter {
    pub fn neu(pkt: Vec<P2>, zelle: f64) -> Self {
        let mut karte: std::collections::HashMap<(i64, i64), Vec<usize>> = std::collections::HashMap::new();
        for (i, p) in pkt.iter().enumerate() {
            karte.entry(((p[0] / zelle).floor() as i64, (p[1] / zelle).floor() as i64)).or_default().push(i);
        }
        Gitter { zelle, karte, pkt }
    }
    pub fn kugel(&self, c: P2, r: f64) -> Vec<usize> {
        let (x0, x1) = (((c[0] - r) / self.zelle).floor() as i64, ((c[0] + r) / self.zelle).floor() as i64);
        let (y0, y1) = (((c[1] - r) / self.zelle).floor() as i64, ((c[1] + r) / self.zelle).floor() as i64);
        let mut out = vec![];
        for gx in x0..=x1 {
            for gy in y0..=y1 {
                if let Some(v) = self.karte.get(&(gx, gy)) {
                    for &i in v {
                        if hyp(self.pkt[i], c) <= r {
                            out.push(i);
                        }
                    }
                }
            }
        }
        out.sort_unstable();
        out
    }
}
