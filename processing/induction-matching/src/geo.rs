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


/// Projektion mit signiertem Querabstand (links positiv)
pub(crate) fn proj_s(p: P2, poly: &[P2], cum: &[f64]) -> (f64, f64, P2) {
    let (s, d, t) = proj(p, poly, cum);
    // Seite über das nächste Segment
    let mut bk = 0usize;
    let mut bd = f64::INFINITY;
    for k in 0..poly.len() - 1 {
        let dd = dist_seg(p, poly[k], poly[k + 1]);
        if dd < bd {
            bd = dd;
            bk = k;
        }
    }
    let cr = t[0] * (p[1] - poly[bk][1]) - t[1] * (p[0] - poly[bk][0]);
    (s, if cr >= 0.0 { d } else { -d }, t)
}

/// S(x, y) = Σ_c s_c·min(y, y_c) über die Schnitte der Senkrechten bei x mit dem geschlossenen Polygon (Eichung
/// A_x = -S, rot A = Windungszahl); für kleine Polygone ohne Index
pub(crate) fn s_poly(q: P2, poly: &[P2], bb: &[f64; 4]) -> f64 {
    if q[0] < bb[0] || q[0] >= bb[2] || q[1] < bb[1] {
        return 0.0;
    }
    let mut s = 0.0;
    for w in poly.windows(2) {
        let (a, b) = (w[0], w[1]);
        if (b[0] - a[0]).abs() < 1e-12 {
            continue;
        }
        let (x0, x1) = (a[0].min(b[0]), a[0].max(b[0]));
        if q[0] < x0 || q[0] >= x1 {
            continue;
        }
        let t = (q[0] - a[0]) / (b[0] - a[0]);
        let yc = a[1] + t * (b[1] - a[1]);
        s += if b[0] < a[0] { 1.0 } else { -1.0 } * q[1].min(yc);
    }
    s
}

/// Schlüssel im Max-Heap der Wegsuchen (Engpass, Länge, Knoten)
#[derive(PartialEq, PartialOrd)]
pub(crate) struct Hk(pub f64, pub f64, pub usize);
impl Eq for Hk {}
impl Ord for Hk {
    fn cmp(&self, o: &Self) -> std::cmp::Ordering {
        // Max-Heap: größerer Engpass zuerst, dann kürzer
        self.0.partial_cmp(&o.0).unwrap_or(std::cmp::Ordering::Equal).then(o.1.partial_cmp(&self.1).unwrap_or(std::cmp::Ordering::Equal))
    }
}
