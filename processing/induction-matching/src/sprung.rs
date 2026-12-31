//! Sprünge: gerade Linien über die Lücken (Stütze) der fertigen Wege, einmal um jeden RVN-Umlauf.
//!
//! Je Lücke eine gerade Linie vom Ende des letzten zum Anfang des nächsten Wegs in Fahrtrichtung, auch über RVN-Knoten. An einer Wende
//! (Sackgasse) oder neben einer Richtung ohne Weg endet sie am RVN-Knoten; ohne Weg auf dem ganzen Stück ist es die RVN-Linie.

use crate::geo::*;
use crate::kontext::TeilWeg;
use crate::lesart::Anteil;

/// Halbkante des Umlaufs mit ihrem Weg
pub(crate) struct Seite {
    pub d: usize,
    pub linie: Vec<P2>,
    pub weg: TeilWeg,
    pub luecken: Vec<Vec<P2>>,
}

/// Lücke von Weg zu Weg: Halbkanten, RVN-Meter ohne Weg, Linie
pub(crate) struct Sprung {
    pub seiten: Vec<usize>,
    pub m_rvn: f64,
    pub linie: Vec<P2>,
}

struct Glied {
    seite: usize,
    x: Anteil,
    von: P2,
    bis: P2,
}

/// Spielraum in m: Lücke zwischen zwei Gliedern nach Station
const STATION_M: f64 = 2.0;
/// Enden näher beieinander sind kein Sprung
const SPRUNG_MIN: f64 = 0.5;

/// Umlauf in Stücke ohne Wende und ohne Halbkante ohne Weg teilen; `None` = Halbkante ohne Weg. Geschlossen: Beginn, wo zwei Wege sich berühren
pub(crate) fn stuecke(umlauf: Vec<Option<Seite>>, enden: &dyn Fn(usize, bool) -> (P2, P2)) -> Vec<Vec<Seite>> {
    let n = umlauf.len();
    let schnitt = |i: usize| -> bool {
        let (a, b) = (&umlauf[(i + n - 1) % n], &umlauf[i]);
        !matches!((a, b), (Some(a), Some(b)) if a.d != b.d ^ 1)
    };
    let beruehrt = |i: usize| -> bool {
        let (a, b) = (umlauf[(i + n - 1) % n].as_ref(), umlauf[i].as_ref());
        let ende = a.and_then(|s| s.weg.last()).map(|&(k, h)| enden(k, h).1);
        let anfang = b.and_then(|s| s.weg.first()).map(|&(k, h)| enden(k, h).0);
        matches!((ende, anfang), (Some(p), Some(q)) if hyp(p, q) < SPRUNG_MIN)
    };
    let start = (0..n).find(|&i| schnitt(i)).or_else(|| (0..n).find(|&i| beruehrt(i))).unwrap_or(0);
    let neu: Vec<bool> = (0..n).map(|t| t == 0 || schnitt((start + t) % n)).collect();
    let mut umlauf = umlauf;
    umlauf.rotate_left(start);
    let mut aus: Vec<Vec<Seite>> = vec![];
    for (s, neu) in umlauf.into_iter().zip(neu) {
        if neu {
            aus.push(vec![]);
        }
        aus.last_mut().unwrap().extend(s);
    }
    aus.retain(|x| !x.is_empty());
    aus
}

/// Lücken eines Stücks; `linie` = Leiter in Fahrtrichtung
pub(crate) fn spruenge(s: &[Seite], linie: &dyn Fn(usize, bool) -> Vec<P2>) -> Vec<Sprung> {
    let mut g: Vec<Glied> = vec![];
    for (i, x) in s.iter().enumerate() {
        for (&(k, hin), t) in x.weg.iter().zip(&x.weg.teil) {
            let c = linie(k, hin);
            let kc = kum(&c);
            let l = *kc.last().unwrap();
            let c = linie_teil(&c, &kc, t.a * l, t.b * l);
            g.push(Glied { seite: i, x: *t, von: c[0], bis: *c.last().unwrap() });
        }
    }
    // Mitte jeder Lücke: (Seite, Station)
    let mitten: Vec<(usize, f64)> = s
        .iter()
        .enumerate()
        .flat_map(|(i, x)| {
            let kc = kum(&x.linie);
            x.luecken.iter().map(move |l| (i, (proj(l[0], &x.linie, &kc).0 + proj(*l.last().unwrap(), &x.linie, &kc).0) / 2.0)).collect::<Vec<_>>()
        })
        .collect();
    // Lücke vor Glied i (i = n: nach dem letzten)
    let n = g.len();
    let l: Vec<bool> = (0..=n)
        .map(|i| {
            let (von, bis) = (i.checked_sub(1).map(|j| (g[j].seite, g[j].x.sb - STATION_M)), g.get(i).map(|x| (x.seite, x.x.sa + STATION_M)));
            mitten.iter().any(|m| von.is_none_or(|v| *m >= v) && bis.is_none_or(|b| *m <= b))
                && !matches!((i.checked_sub(1).map(|j| g[j].bis), g.get(i).map(|x| x.von)), (Some(p), Some(q)) if hyp(p, q) < SPRUNG_MIN)
        })
        .collect();
    let mut aus = vec![];
    for i in (0..=n).filter(|&i| l[i]) {
        let vor = i.checked_sub(1);
        let (a, b) = (vor.map_or(0, |j| g[j].seite), g.get(i).map_or(s.len() - 1, |x| x.seite));
        let (sa, sb) = (vor.map_or(0.0, |j| g[j].x.sb), g.get(i).map_or(f64::INFINITY, |x| x.x.sa));
        // RVN-Linie der Lücke je Seite
        let teil = |j: usize| -> Vec<P2> {
            let kc = kum(&s[j].linie);
            let ll = *kc.last().unwrap();
            let (x, y) = (if j == a { sa.clamp(0.0, ll) } else { 0.0 }, if j == b { sb.min(ll) } else { ll });
            if y > x + 0.01 { linie_teil(&s[j].linie, &kc, x, y) } else { vec![] }
        };
        let rvn: Vec<(usize, Vec<P2>)> = (a..=b).map(|j| (s[j].d, teil(j))).filter(|x| !x.1.is_empty()).collect();
        let m_rvn = rvn.iter().map(|x| *kum(&x.1).last().unwrap()).sum();
        let c = if n == 0 {
            rvn.iter().flat_map(|x| x.1.iter().copied()).collect()
        } else {
            vec![vor.map_or(s[0].linie[0], |j| g[j].bis), g.get(i).map_or(*s[s.len() - 1].linie.last().unwrap(), |x| x.von)]
        };
        let seiten: Vec<usize> = if rvn.is_empty() { vec![s[a].d] } else { rvn.iter().map(|x| x.0).collect() };
        if c.len() > 1 && *kum(&c).last().unwrap() >= SPRUNG_MIN {
            aus.push(Sprung { seiten, m_rvn, linie: c });
        }
    }
    aus
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Zwei Halbkanten zu 100 m. Leiter 0 (0..40 m, 5 m daneben), 1 (40..60), Lücke bis 110, 2 (110..120), 3 (120..200)
    fn seiten() -> Vec<Seite> {
        let x = |sa: f64, sb: f64| Anteil { a: 0.0, b: 1.0, sa, sb };
        vec![
            Seite { d: 0, linie: vec![[0.0, 0.0], [100.0, 0.0]], weg: [((0, true), x(0.0, 40.0)), ((1, true), x(40.0, 60.0))].into_iter().collect(), luecken: vec![vec![[60.0, 0.0], [100.0, 0.0]]] },
            Seite { d: 2, linie: vec![[100.0, 0.0], [200.0, 0.0]], weg: [((2, true), x(10.0, 20.0)), ((3, true), x(20.0, 100.0))].into_iter().collect(), luecken: vec![vec![[100.0, 0.0], [110.0, 0.0]]] },
        ]
    }

    fn linie(k: usize, _: bool) -> Vec<P2> {
        let e = [(0.0, 40.0), (40.0, 60.0), (110.0, 120.0), (120.0, 200.0)][k];
        vec![[e.0, 5.0], [e.1, 5.0]]
    }

    #[test]
    fn von_weg_zu_weg() {
        let a = spruenge(&seiten(), &linie);
        assert_eq!((a.len(), a[0].linie.clone(), a[0].m_rvn), (1, vec![[60.0, 5.0], [110.0, 5.0]], 50.0));
    }

    /// Wende trennt: Sprung bis zum RVN-Ende, nicht hinüber auf die Gegenrichtung
    #[test]
    fn wende_trennt() {
        let mut v = seiten();
        v.truncate(1);
        let gegen = Seite { d: 1, linie: vec![[100.0, 0.0], [0.0, 0.0]], weg: TeilWeg::default(), luecken: vec![] };
        v.push(gegen);
        let t = stuecke(v.into_iter().map(Some).collect(), &|k, h| (linie(k, h)[0], linie(k, h)[1]));
        assert_eq!(t.len(), 2);
        let i = t.iter().position(|x| x[0].d == 0).unwrap();
        assert_eq!(spruenge(&t[i], &linie)[0].linie, vec![[60.0, 5.0], [100.0, 0.0]]);
    }
}
