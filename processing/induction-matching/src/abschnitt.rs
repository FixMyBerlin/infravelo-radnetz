//! Abschnitte: Siegerabschnitte je RVN-Richtung wie Datensatz B in main (map-matching assemble): je Stück zwischen zwei
//! Wechseln des Wegs Siegerform
//! und Siegerleiter (meiste Meter des Wegs unter den Leitern der Siegerform) mit seinem TILDA-Objekt, dann die
//! Bereinigung von assemble: gleiche Nachbarn verschmelzen, unbelegte Lücken bis 6 m zwischen gleichen Nachbarn und bis
//! 8 m an den Enden schließen, Stücke unter 3 m dem längeren Nachbarn zuschlagen.
use crate::db;
use std::collections::HashMap;

pub(crate) const GAP_FILL_M: f64 = 6.0;
pub(crate) const END_FILL_M: f64 = 8.0;
pub(crate) const MIN_SEG_M: f64 = 3.0;

/// TILDA-Objekt je Graphkante und Leiterrichtung: (hin, rück) wie beim Laden der Leiter (ohne faktor0 umgedreht)
pub(crate) fn objekte_laden() -> HashMap<i64, (Option<String>, Option<String>)> {
    let mut m = HashMap::new();
    for r in db::lesen(&format!(
        "SELECT g.id, coalesce(g.objekt0, ''), coalesce(g.objekt1, ''), (g.faktor0 IS NULL)::text FROM {} g WHERE g.len > 0",
        db::graph_tab()
    )) {
        let o = |s: &str| if s.is_empty() { None } else { Some(s.to_string()) };
        let (o0, o1) = (o(&r[1]), o(&r[2]));
        let v = if r[3] == "true" { (o1, o0) } else { (o0, o1) };
        m.insert(r[0].parse().unwrap(), v);
    }
    m
}

/// Stück einer Richtung: Stationen, Siegerform, Siegerobjekt (Schlüssel zum Verschmelzen), Kante, Längenbeiträge je Objekt
#[derive(Clone, Debug)]
pub(crate) struct Stueck {
    pub von: f64,
    pub bis: f64,
    pub form: Option<String>,
    pub obj: Option<String>,
    pub kante: Option<i64>,
    pub beitrag: Vec<(String, f64, i64)>,
    pub regel: &'static str,
}

impl Stueck {
    fn len(&self) -> f64 {
        self.bis - self.von
    }
    fn sieger(&self) -> Option<(&Option<String>, &Option<String>)> {
        self.form.as_ref().map(|_| (&self.form, &self.obj))
    }
}

fn verbinde(a: &mut Stueck, b: Stueck) {
    a.bis = b.bis;
    for (o, l, k) in b.beitrag {
        match a.beitrag.iter_mut().find(|x| x.0 == o) {
            Some(x) => x.1 += l,
            None => a.beitrag.push((o, l, k)),
        }
    }
}

fn verschmelze(v: &mut Vec<Stueck>, gleich: impl Fn(&Stueck, &Stueck) -> bool) {
    let mut out: Vec<Stueck> = Vec::with_capacity(v.len());
    for s in v.drain(..) {
        if let Some(l) = out.last_mut() {
            if gleich(l, &s) {
                verbinde(l, s);
                continue;
            }
        }
        out.push(s);
    }
    *v = out;
}

fn gleicher_sieger(a: &Stueck, b: &Stueck) -> bool {
    a.sieger() == b.sieger()
}

/// Abschnitte aus den Stücken des Wegs: von, bis, (Form, Objekt, Kante) oder None
pub(crate) fn abschnitte(sieger: &[(f64, f64, Option<(String, Option<String>, i64)>)]) -> Vec<Stueck> {
    let mut v: Vec<Stueck> = vec![];
    for &(von, bis, ref s) in sieger {
        if bis - von < 1e-6 {
            continue;
        }
        v.push(match s {
            Some((f, o, k)) => {
                let key = o.clone().unwrap_or_else(|| format!("kante:{}", k));
                Stueck { von, bis, form: Some(f.clone()), obj: Some(key.clone()), kante: Some(*k), beitrag: vec![(key, bis - von, *k)], regel: "weg" }
            }
            None => Stueck { von, bis, form: None, obj: None, kante: None, beitrag: vec![], regel: "kein Weg" },
        });
    }
    verschmelze(&mut v, gleicher_sieger);
    // unbelegte Lücken schließen
    let n = v.len();
    for i in 0..n {
        if v[i].form.is_some() {
            continue;
        }
        let l = v[i].len();
        let prev = (i > 0).then(|| v[i - 1].clone());
        let next = (i + 1 < n).then(|| v[i + 1].clone());
        let src = match (&prev, &next) {
            (Some(p), Some(q)) if p.form.is_some() && gleicher_sieger(p, q) && l <= GAP_FILL_M => Some(p.clone()),
            (None, Some(q)) if q.form.is_some() && l <= END_FILL_M => Some(q.clone()),
            (Some(p), None) if p.form.is_some() && l <= END_FILL_M => Some(p.clone()),
            _ => None,
        };
        if let Some(s) = src {
            let x = &mut v[i];
            x.form = s.form;
            x.obj = s.obj.clone();
            x.kante = s.kante;
            x.beitrag = vec![(s.obj.unwrap(), l, s.kante.unwrap_or(-1))];
            x.regel = "luecke";
        }
    }
    verschmelze(&mut v, gleicher_sieger);
    // kurze Stücke dem längeren Nachbarn zuschlagen
    while v.len() > 1 {
        let Some((i, _)) = v.iter().enumerate().filter(|(_, s)| s.len() < MIN_SEG_M).min_by(|a, b| a.1.len().total_cmp(&b.1.len())) else {
            break;
        };
        let t = match (i.checked_sub(1), (i + 1 < v.len()).then_some(i + 1)) {
            (Some(p), Some(q)) => {
                if v[p].len() >= v[q].len() {
                    p
                } else {
                    q
                }
            }
            (Some(p), None) => p,
            (None, Some(q)) => q,
            (None, None) => break,
        };
        let s = v.remove(i);
        let t = if t > i { t - 1 } else { t };
        let x = &mut v[t];
        x.von = x.von.min(s.von);
        x.bis = x.bis.max(s.bis);
        if let Some(o) = x.obj.clone() {
            let k = x.kante.unwrap_or(-1);
            match x.beitrag.iter_mut().find(|c| c.0 == o) {
                Some(c) => c.1 += s.len(),
                None => x.beitrag.push((o, s.len(), k)),
            }
        }
        verschmelze(&mut v, gleicher_sieger);
    }
    // Objekt = größter Längenbeitrag (nicht nach Form verschmelzen: je TILDA-Objekt ein Abschnitt, damit dessen Attribute
    // übernommen werden können; assemble verschmilzt danach nur bei gleichen Attributen)
    for s in v.iter_mut() {
        if let Some(x) = s.beitrag.iter().max_by(|a, b| a.1.total_cmp(&b.1).then(b.0.cmp(&a.0))) {
            s.obj = Some(x.0.clone());
            s.kante = Some(x.2);
        }
    }
    v
}

#[cfg(test)]
mod tests {
    use super::*;
    /// Stücke zu 5 m bis ll
    fn raster(b: Vec<Option<(String, Option<String>, i64)>>, ll: f64) -> Vec<(f64, f64, Option<(String, Option<String>, i64)>)> {
        b.into_iter().enumerate().map(|(i, x)| (5.0 * i as f64, (5.0 * (i + 1) as f64).min(ll), x)).collect()
    }
    fn s(f: &str, o: &str) -> Option<(String, Option<String>, i64)> {
        Some((f.into(), Some(o.into()), 1))
    }
    #[test]
    fn luecke_und_kurz() {
        // R R _ R M(2.0 m am Ende)
        let b = vec![s("R", "a"), s("R", "a"), None, s("R", "a"), s("M", "b")];
        let v = abschnitte(&raster(b, 22.0));
        assert_eq!(v.len(), 1);
        assert_eq!(v[0].form.as_deref(), Some("R"));
        assert!((v[0].bis - 22.0).abs() < 1e-9);
    }
    #[test]
    fn formwechsel_bleibt() {
        let b = vec![s("R", "a"), s("R", "a"), s("M", "b"), s("M", "b")];
        let v = abschnitte(&raster(b, 20.0));
        assert_eq!(v.len(), 2);
        assert!((v[0].bis - 10.0).abs() < 1e-9);
    }
}
