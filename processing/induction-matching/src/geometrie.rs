//! Lage eines Leiters gegen die RVN-Linie: Abstand am gleichen harmonischen θ.

use crate::geo::{kum, P2, RingIdx};
use crate::netz::Leiter;

/// Proben einer Linie wie `abtasten` (Mitten von Stücken bis h m je Segment), mit Anteil der Lauflänge (0 am Anfang, 1 am Ende)
pub(crate) fn proben_anteil(c: &[P2], h: f64) -> Vec<(P2, f64)> {
    let kc = kum(c);
    let total = kc.last().copied().unwrap_or(0.0);
    if total < 1e-9 {
        return vec![];
    }
    let mut out = vec![];
    for (i, w) in c.windows(2).enumerate() {
        let l = crate::geo::hyp(w[0], w[1]);
        if l < 1e-9 {
            continue;
        }
        let n = ((l / h).ceil() as usize).max(1);
        for k in 0..n {
            let f = (k as f64 + 0.5) / n as f64;
            out.push(([w[0][0] + f * (w[1][0] - w[0][0]), w[0][1] + f * (w[1][1] - w[0][1])], (kc[i] + f * l) / total));
        }
    }
    out
}

/// Proben der RVN-Linie (Umlauf bzw. Fensterlinie) nach θ sortiert;
/// `kreis`: θ mod 1 (Fläche, Wiedereintritt am Schnitt), sonst θ von 0 bis 1 (Fenster)
pub(crate) struct ThetaLinie {
    th: Vec<f64>,
    q: Vec<P2>,
    kreis: bool,
}

impl ThetaLinie {
    pub fn neu(mut v: Vec<(f64, P2)>, kreis: bool) -> Self {
        v.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap_or(std::cmp::Ordering::Equal));
        ThetaLinie { th: v.iter().map(|x| x.0).collect(), q: v.iter().map(|x| x.1).collect(), kreis }
    }

    /// Mittel des quadrierten Abstands (m²) eines Leiters c zur Probe mit dem nächsten θ, nach Länge; θ läuft linear von ta um d
    pub fn abstand2(&self, c: &[P2], ta: f64, d: f64) -> f64 {
        let mut bis = 0.0;
        proben_anteil(c, 5.0)
            .iter()
            .map(|&(q, fr)| {
                // Proben liegen in der Mitte ihres Stücks
                let w = 2.0 * (fr - bis);
                bis += w;
                self.punkt(ta + fr * d).map_or(0.0, |x| w * crate::geo::hyp(q, x).powi(2))
            })
            .sum()
    }

    /// Probe mit dem nächsten θ
    fn punkt(&self, u: f64) -> Option<P2> {
        let n = self.th.len();
        if n == 0 {
            return None;
        }
        let u = if self.kreis { u.rem_euclid(1.0) } else { u };
        let i = self.th.partition_point(|&t| t < u);
        let kand = if self.kreis { [(i + n - 1) % n, i % n] } else { [i.saturating_sub(1), i.min(n - 1)] };
        let ab = |k: usize| { let d = u - self.th[k]; if self.kreis { (d - d.round()).abs() } else { d.abs() } };
        kand.into_iter().min_by(|&a, &b| ab(a).total_cmp(&ab(b))).map(|k| self.q[k])
    }
}

/// Proben des Umlaufs aus den Stützleitern (nur Proben auf dem Umlauf, Stiche fallen weg), θ längs jedes Stücks linear,
/// mod 1
pub(crate) fn linie_flaeche(m0: usize, m: usize, lcs: &[&Leiter], ia: &[usize], ib: &[usize], phi: &[f64], eps_t: &[f64], ri: &RingIdx) -> ThetaLinie {
    // nur Proben auf der RVN-Linie: Stiche zu Kreuzungen und Anschlüsse an Bandknoten liegen daneben und gäben Zacken
    let nah = |q: P2| ri.naechst(q).1 < 0.05;
    let mut v: Vec<(f64, P2)> = vec![];
    for j in m0..m {
        if lcs[j].kante != -1 {
            continue;
        }
        let (ta, d_ab) = ((-phi[ia[j]]).rem_euclid(1.0), phi[ia[j]] - phi[ib[j]] + eps_t[j]);
        for (q, fr) in proben_anteil(&lcs[j].c, 2.0) {
            if nah(q) {
                v.push(((ta + fr * d_ab).rem_euclid(1.0), q));
            }
        }
    }
    ThetaLinie::neu(v, true)
}

/// Mittel d² je realem Leiter 0..m0 einer Fläche, θ aus `flaeche_harm`
#[allow(clippy::too_many_arguments)]
pub(crate) fn abstand_flaeche(m0: usize, m: usize, lcs: &[&Leiter], ia: &[usize], ib: &[usize], phi: &[f64], eps_t: &[f64], poly: &[P2]) -> Vec<f64> {
    let linie = linie_flaeche(m0, m, lcs, ia, ib, phi, eps_t, &RingIdx::new(poly));
    (0..m0).map(|j| linie.abstand2(&lcs[j].c, (-phi[ia[j]]).rem_euclid(1.0), phi[ia[j]] - phi[ib[j]] + eps_t[j])).collect()
}

/// Mittel d² (wie `abstand_flaeche`) je realem Leiter `ls` eines Fensters gegen die Fensterlinie g12; θ (`th` je Knoten) = Station / Länge, die Linie ist offen
/// (kein Weg über Anfang und Ende)
pub(crate) fn abstand_fenster(leiter: &[Leiter], ls: &[usize], ia: &[usize], ib: &[usize], th: &[f64], g12: &[P2]) -> Vec<f64> {
    let linie = ThetaLinie::neu(proben_anteil(g12, 2.0).into_iter().map(|(q, fr)| (fr, q)).collect(), false);
    ls.iter().enumerate().map(|(j, &k)| linie.abstand2(&leiter[k].c, th[ia[j]], th[ib[j]] - th[ia[j]])).collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::geo::hyp;

    fn leiter(c: &[P2], einbahn: bool, form: &str) -> Leiter {
        let l = c.windows(2).map(|w| hyp(w[0], w[1])).sum::<f64>();
        Leiter {
            kante: 1,
            schild: [false; 2], nebenweg: false, ohne_zugang: false,
            a: 0,
            b: 1,
            c: c.to_vec(),
            len: l,
            beide: !einbahn,
            routing: true,
            f_hin: form.into(),
            f_rueck: form.into(),
        }
    }

    /// Linie 0..100 m auf y = 0, θ = x / 100: parallel in 20 m 400 m²; Schräge 0 -> 30 m d² = 300, in zwei Teilen dasselbe Mittel; kurze
    /// Segmente am Anfang zählen nach ihrer Länge; am falschen θ (50 m weiter) 50²; Kreis über die Naht
    #[test]
    fn abstand_von_hand() {
        let g = [[0.0, 0.0], [100.0, 0.0]];
        let l = |kreis| ThetaLinie::neu(proben_anteil(&g, 1.0).into_iter().map(|(q, f)| (f, q)).collect(), kreis);
        let o = l(false);
        let nah = |a: f64, b: f64, e: f64| assert!((a - b).abs() < e, "{} {}", a, b);
        nah(o.abstand2(&[[0.0, 20.0], [100.0, 20.0]], 0.0, 1.0), 400.0, 0.5);
        let ganz = o.abstand2(&[[0.0, 0.0], [100.0, 30.0]], 0.0, 1.0);
        nah(ganz, 300.0, 2.0);
        nah((o.abstand2(&[[0.0, 0.0], [50.0, 15.0]], 0.0, 0.5) + o.abstand2(&[[50.0, 15.0], [100.0, 30.0]], 0.5, 0.5)) / 2.0, ganz, 2.0);
        nah(o.abstand2(&(0..=20).map(|i| [0.5 * i as f64, 0.15 * i as f64]).chain([[100.0, 30.0]]).collect::<Vec<_>>(), 0.0, 1.0), ganz, 2.0);
        nah(o.abstand2(&[[0.0, 0.0], [50.0, 0.0]], 0.5, 0.5), 2500.0, 50.0);
        nah(l(true).abstand2(&[[90.0, 10.0], [100.0, 10.0]], 1.9, 0.1), 100.0, 0.5);
    }

    /// Quadrat 100 m, Stütze auf der Unterseite, 3 m langer Stich quer dazu: nur die Proben der Stütze zählen, alle auf der Linie
    #[test]
    fn linie_ohne_stiche() {
        let poly: Vec<P2> = vec![[0.0, 0.0], [100.0, 0.0], [100.0, 100.0], [0.0, 100.0], [0.0, 0.0]];
        let stuetze = |c: &[P2]| Leiter { kante: -1, ..leiter(c, false, "#stuetz") };
        let (a, b) = (stuetze(&[[0.0, 0.0], [100.0, 0.0]]), stuetze(&[[50.0, 3.0], [50.0, 0.0]]));
        let l = linie_flaeche(0, 2, &[&a, &b], &[0, 2], &[1, 3], &[0.0, -0.25, -0.125, -0.125], &[0.0, 0.0], &RingIdx::new(&poly));
        assert_eq!(l.q.len(), 50);
        assert!(l.q.iter().all(|q| q[1].abs() < 1e-9));
    }
}
