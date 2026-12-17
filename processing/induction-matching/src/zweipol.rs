//! Komponente zweipol: harter Feldlöser zwischen zwei Polmengen (Sammelschienen). Das Teilnetz (Knoten, Leiter mit
//! Leitwerten je Richtung, Pol 0 = Quelle, Pol 1 = Senke) baut der Aufrufer (Fenster, Knotenring); hier: ideale Quelle
//! von Pol 1 nach Pol 0, Lösung, Zerlegung des Stroms in Wege 0 -> 1, Zufluss an Pol 1.

use crate::geo::Hk;
use crate::induktion::loese_netz;
use std::collections::BinaryHeap;

pub(crate) struct Zweipol<'a> {
    pub n: usize,
    pub ia: &'a [usize],
    pub ib: &'a [usize],
    pub gh: &'a [f64],
    pub gr: &'a [f64],
}

impl<'a> Zweipol<'a> {
    /// Ideale Quelle von Pol 1 nach Pol 0 (Leitwert 1e4 · größter Leitwert des Netzes), gelöst. Strom je Leiter
    /// (a -> b positiv); an Stelle m (= Zahl der Leiter) der Strom der Quelle.
    pub fn loese(&self) -> Result<Vec<f64>, String> {
        let m = self.ia.len();
        let gmax = self.gh.iter().chain(self.gr.iter()).fold(0.0f64, |x, &y| x.max(y));
        let mut ia = self.ia.to_vec();
        let mut ib = self.ib.to_vec();
        let mut eps = vec![0.0; m];
        let mut gh = self.gh.to_vec();
        let mut gr = self.gr.to_vec();
        ia.push(1);
        ib.push(0);
        eps.push(1.0);
        gh.push(1e4 * gmax);
        gr.push(1e4 * gmax);
        loese_netz(self.n, &ia, &ib, &eps, &gh, &gr).map(|(x, _)| x)
    }

    /// Reststrom der Leiter 0..bis (Strom über 1e-9 · i_ges, ohne Schleifen a = b) und gerichtete Nachbarschaft längs
    /// des Stroms
    pub fn rest_und_wege(&self, strom: &[f64], i_ges: f64, bis: usize) -> (Vec<f64>, Vec<Vec<(usize, usize)>>) {
        let rest: Vec<f64> = (0..bis)
            .map(|j| if self.ia[j] != self.ib[j] && strom[j].abs() > 1e-9 * i_ges { strom[j].abs() } else { 0.0 })
            .collect();
        let mut adj: Vec<Vec<(usize, usize)>> = vec![vec![]; self.n];
        for j in 0..bis {
            if rest[j] > 0.0 {
                let (u, v) = if strom[j] > 0.0 { (self.ia[j], self.ib[j]) } else { (self.ib[j], self.ia[j]) };
                adj[u].push((v, j));
            }
        }
        (rest, adj)
    }

    /// Zerlegung in Wege 0 -> 1: höchstens n_wege mal der günstigste Weg auf dem Reststrom (Kosten Länge · i_ges /
    /// Reststrom), Engpass abziehen; Gewicht = Engpass / i_ges. Mit `stop`: Ende, sobald die Summe der Gewichte stop
    /// erreicht.
    pub fn zerlege(
        &self,
        rest: &mut [f64],
        adj: &[Vec<(usize, usize)>],
        i_ges: f64,
        n_wege: usize,
        laenge: impl Fn(usize) -> f64,
        stop: Option<f64>,
    ) -> Vec<(Vec<usize>, f64)> {
        let n = self.n;
        let mut aus = vec![];
        let mut summe = 0.0;
        for _ in 0..n_wege {
            let mut dist = vec![f64::INFINITY; n];
            let mut vor = vec![(usize::MAX, usize::MAX); n];
            let mut hp = BinaryHeap::new();
            dist[0] = 0.0;
            hp.push(Hk(0.0, 0.0, 0));
            while let Some(Hk(negd, _, u)) = hp.pop() {
                let du = -negd;
                if du > dist[u] {
                    continue;
                }
                if u == 1 {
                    break;
                }
                for &(v, j) in &adj[u] {
                    if rest[j] <= 1e-9 * i_ges {
                        continue;
                    }
                    let c = du + laenge(j).max(0.1) * i_ges / rest[j];
                    if c < dist[v] {
                        dist[v] = c;
                        vor[v] = (u, j);
                        hp.push(Hk(-c, 0.0, v));
                    }
                }
            }
            if !dist[1].is_finite() {
                break;
            }
            let mut seq = vec![];
            let mut x = 1;
            while x != 0 && seq.len() <= n {
                let (u, j) = vor[x];
                seq.push(j);
                x = u;
            }
            seq.reverse();
            let bott = seq.iter().map(|&j| rest[j]).fold(f64::INFINITY, f64::min);
            for &j in &seq {
                rest[j] = (rest[j] - bott).max(0.0);
            }
            let w_ = bott / i_ges;
            summe += w_;
            aus.push((seq, w_));
            if let Some(s_) = stop {
                if summe >= s_ {
                    break;
                }
            }
        }
        aus
    }

    /// Netto-Zufluss an Pol 1 über die Leiter 0..bis
    pub fn zufluss(&self, strom: &[f64], bis: usize) -> f64 {
        (0..bis).filter(|&j| self.ib[j] == 1 && self.ia[j] != 1).map(|j| strom[j]).sum::<f64>()
            - (0..bis).filter(|&j| self.ia[j] == 1 && self.ib[j] != 1).map(|j| strom[j]).sum::<f64>()
    }
}
