//! Geometrie-Hilfen.

pub type P2 = [f64; 2];

/// LINESTRING(x y, x y, ...) -> Punkte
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

/// Projektion: (Station, Abstand, Tangente) mit Verlängerung an den Enden
pub(crate) fn proj(p: P2, poly: &[P2], cum: &[f64]) -> (f64, f64, P2) {
    let ns = poly.len() - 1;
    let (mut bd, mut bk, mut bt, mut btc, mut bl) = (f64::INFINITY, 0usize, 0.0, 0.0, 1.0);
    for k in 0..ns {
        let (ax, ay) = (poly[k][0], poly[k][1]);
        let (abx, aby) = (poly[k + 1][0] - ax, poly[k + 1][1] - ay);
        let l2 = (abx * abx + aby * aby).max(1e-12);
        let t = ((p[0] - ax) * abx + (p[1] - ay) * aby) / l2;
        let tc = t.clamp(0.0, 1.0);
        let d = (p[0] - ax - tc * abx).hypot(p[1] - ay - tc * aby);
        if d < bd {
            bd = d;
            bk = k;
            bt = t;
            btc = tc;
            bl = l2.sqrt();
        }
    }
    let mut tt = btc;
    if (bk == 0 && bt < 0.0) || (bk == ns - 1 && bt > 1.0) {
        tt = bt;
    }
    let tv = [(poly[bk + 1][0] - poly[bk][0]) / bl, (poly[bk + 1][1] - poly[bk][1]) / bl];
    (cum[bk] + tt * bl, bd, tv)
}

/// Abtastung einer Linie in Stücke <= h: (Mittelpunkt, Vektor)
pub(crate) fn abtasten(c: &[P2], h: f64) -> Vec<(P2, P2)> {
    let mut out = vec![];
    for w in c.windows(2) {
        let l = hyp(w[0], w[1]);
        if l < 1e-9 {
            continue;
        }
        let n = ((l / h).ceil() as usize).max(1);
        let d = [(w[1][0] - w[0][0]) / n as f64, (w[1][1] - w[0][1]) / n as f64];
        for i in 0..n {
            let f = i as f64 + 0.5;
            out.push(([w[0][0] + f * d[0], w[0][1] + f * d[1]], d));
        }
    }
    out
}

pub(crate) fn wkt(c: &[P2]) -> String {
    let p: Vec<String> = c.iter().map(|q| format!("{:.2} {:.2}", q[0], q[1])).collect();
    format!("SRID=25833;LINESTRING({})", p.join(","))
}

pub(crate) fn dist_seg(p: P2, a: P2, b: P2) -> f64 {
    let (abx, aby) = (b[0] - a[0], b[1] - a[1]);
    let l2 = (abx * abx + aby * aby).max(1e-12);
    let t = (((p[0] - a[0]) * abx + (p[1] - a[1]) * aby) / l2).clamp(0.0, 1.0);
    (p[0] - a[0] - t * abx).hypot(p[1] - a[1] - t * aby)
}


/// Abstand eines Punkts zu einer Polylinie
pub(crate) fn dpoly(q: P2, g: &[P2]) -> f64 {
    g.windows(2).map(|w| dist_seg(q, w[0], w[1])).fold(f64::INFINITY, f64::min)
}

/// Stück einer Linie zwischen den Bogenlängen s0 und s1 (kc = kum(c))
pub(crate) fn linie_teil(c: &[P2], kc: &[f64], s0: f64, s1: f64) -> Vec<P2> {
    let pkt = |s: f64| -> P2 {
        let i = kc.partition_point(|&x| x <= s).clamp(1, c.len() - 1);
        let (a, b) = (c[i - 1], c[i]);
        let l = kc[i] - kc[i - 1];
        let t = if l > 0.0 { ((s - kc[i - 1]) / l).clamp(0.0, 1.0) } else { 0.0 };
        [a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])]
    };
    let mut r = vec![pkt(s0)];
    for i in 0..c.len() {
        if kc[i] > s0 && kc[i] < s1 {
            r.push(c[i]);
        }
    }
    r.push(pkt(s1));
    r
}

/// Lage auf dem geschlossenen Umlauf (Ringmeter 0..Umfang in Polygonrichtung) mit Gitter; für die Lage feld des einfachen
/// Wegs, das harmonische θ und den Überspringterm
pub(crate) struct RingIdx<'a> {
    poly: &'a [P2],
    cum: Vec<f64>,
    pub umfang: f64,
    zl: f64,
    gz: std::collections::HashMap<(i64, i64), Vec<usize>>,
}

impl<'a> RingIdx<'a> {
    pub(crate) fn new(poly: &'a [P2]) -> Self {
        let cum = kum(poly);
        let umfang = cum.last().copied().unwrap_or(0.0);
        let zl = 20.0;
        let mut gz: std::collections::HashMap<(i64, i64), Vec<usize>> = std::collections::HashMap::new();
        for (si, w) in poly.windows(2).enumerate() {
            let (x0, x1) = (w[0][0].min(w[1][0]), w[0][0].max(w[1][0]));
            let (y0, y1) = (w[0][1].min(w[1][1]), w[0][1].max(w[1][1]));
            for gx in (x0 / zl).floor() as i64..=(x1 / zl).floor() as i64 {
                for gy in (y0 / zl).floor() as i64..=(y1 / zl).floor() as i64 {
                    gz.entry((gx, gy)).or_default().push(si);
                }
            }
        }
        RingIdx { poly, cum, umfang, zl, gz }
    }

    /// harmonisches θ: nächste Stelle des Umlaufs, dazu Segment und Anteil darin.
    /// Rückgabe (Ringmeter, Abstand, Segment, Anteil)
    pub(crate) fn naechst(&self, q: P2) -> (f64, f64, usize, f64) {
        let (cx, cy) = ((q[0] / self.zl).floor() as i64, (q[1] / self.zl).floor() as i64);
        let mut best: Option<(f64, usize, f64)> = None;
        let mut r = 0i64;
        loop {
            for gx in cx - r..=cx + r {
                for gy in cy - r..=cy + r {
                    if (gx - cx).abs() != r && (gy - cy).abs() != r {
                        continue;
                    }
                    if let Some(v) = self.gz.get(&(gx, gy)) {
                        for &si in v {
                            let (a, b) = (self.poly[si], self.poly[si + 1]);
                            let (abx, aby) = (b[0] - a[0], b[1] - a[1]);
                            let l2 = (abx * abx + aby * aby).max(1e-12);
                            let t = (((q[0] - a[0]) * abx + (q[1] - a[1]) * aby) / l2).clamp(0.0, 1.0);
                            let d = (q[0] - a[0] - t * abx).hypot(q[1] - a[1] - t * aby);
                            if best.map(|x| d < x.0).unwrap_or(true) {
                                best = Some((d, si, t));
                            }
                        }
                    }
                }
            }
            if let Some((d, si, t)) = best {
                if d <= r as f64 * self.zl {
                    let s = self.cum[si] + t * (self.cum[si + 1] - self.cum[si]);
                    return (s, d, si, t);
                }
            }
            r += 1;
            if r > 10_000 {
                return (0.0, f64::INFINITY, 0, 0.0);
            }
        }
    }

}
/// Punkt bei Anteil f längs einer Linie
pub(crate) fn punkt_bei(c: &[P2], f: f64) -> P2 {
    let cm = kum(c);
    let l = *cm.last().unwrap();
    let xs: Vec<f64> = c.iter().map(|q| q[0]).collect();
    let ys: Vec<f64> = c.iter().map(|q| q[1]).collect();
    let s = f.clamp(0.0, 1.0) * l;
    [interp(s, &cm, &xs), interp(s, &cm, &ys)]
}

