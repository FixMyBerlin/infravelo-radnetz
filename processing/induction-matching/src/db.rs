//! Datenbankzugriff: psql-Aufruf aus ABGLEICH_PSQL, COPY als CSV.

use crate::formen::{OHNE_SCHILD, SONST};
use std::io::Write;
use std::process::{Command, Stdio};
use std::sync::OnceLock;

// Schemas des RVN (reference_edges) und des Routinggraphen (g) (--ref_schema, --graph_schema)
static REF_SCHEMA: OnceLock<String> = OnceLock::new();
static GRAPH_SCHEMA: OnceLock<String> = OnceLock::new();

pub fn schemas_setzen(rvn: &str, graph: &str) {
    let _ = REF_SCHEMA.set(rvn.to_string());
    let _ = GRAPH_SCHEMA.set(graph.to_string());
}

/// RVN-Kantentabelle, z. B. matching.reference_edges
pub fn ref_tab() -> String {
    format!("{}.reference_edges", REF_SCHEMA.get().map(|s| s.as_str()).unwrap_or("abgleich_matching_rvn2026"))
}

/// Kantentabelle des Routinggraphen, z. B. routing_graph.g
pub fn graph_tab() -> String {
    format!("{}.g", GRAPH_SCHEMA.get().map(|s| s.as_str()).unwrap_or("abgleich_graph_rvn2026"))
}

fn psql_cmd() -> Vec<String> {
    match std::env::var("ABGLEICH_PSQL") {
        Ok(s) if !s.trim().is_empty() => s.split_whitespace().map(String::from).collect(),
        _ => {
            let mut v = vec!["psql".to_string()];
            if let Ok(u) = std::env::var("MATCHING_PG") {
                v.push(u);
            }
            v
        }
    }
}

fn run(befehle: &[String], eingabe: Option<&[u8]>) -> Vec<u8> {
    let c = psql_cmd();
    let mut cmd = Command::new(&c[0]);
    cmd.args(&c[1..]).args(["-v", "ON_ERROR_STOP=1", "-q", "-X"]);
    for b in befehle {
        cmd.arg("-c").arg(b);
    }
    cmd.stdin(if eingabe.is_some() { Stdio::piped() } else { Stdio::null() });
    cmd.stdout(Stdio::piped()).stderr(Stdio::piped());
    let mut ch = cmd.spawn().expect("psql startet nicht");
    if let Some(e) = eingabe {
        let mut st = ch.stdin.take().unwrap();
        let e = e.to_vec();
        std::thread::spawn(move || {
            st.write_all(&e).expect("psql stdin");
        });
    }
    let out = ch.wait_with_output().expect("psql");
    if !out.status.success() {
        panic!("psql-Fehler: {}\n{}", String::from_utf8_lossy(&out.stderr), befehle.join("; "));
    }
    out.stdout
}

/// SQL ausführen (mehrere Befehle)
pub fn ausfuehren(befehle: &[String]) {
    run(befehle, None);
}

/// Abfrage als CSV-Zeilen (Strings; NULL = "")
pub fn lesen(sql: &str) -> Vec<Vec<String>> {
    let raw = run(&[format!("COPY ({}) TO STDOUT (FORMAT csv)", sql)], None);
    let mut rd = csv::ReaderBuilder::new().has_headers(false).flexible(true).from_reader(&raw[..]);
    rd.records().map(|r| r.expect("csv").iter().map(String::from).collect()).collect()
}

/// Zeilen in Tabelle schreiben (Felder bereits als Text; None = NULL)
pub fn schreiben(tabelle: &str, zeilen: &[Vec<Option<String>>]) {
    let mut w = csv::WriterBuilder::new().terminator(csv::Terminator::Any(b'\n')).from_writer(vec![]);
    for z in zeilen {
        // NULL als unquotiertes leeres Feld; leere Strings kommen nicht vor. OHNE_SCHILD heißt nach außen "Sonstige Wege"
        let f: Vec<&str> = z.iter().map(|x| x.as_deref().map_or("", |x| if x == OHNE_SCHILD { SONST } else { x })).collect();
        w.write_record(&f).unwrap();
    }
    let buf = w.into_inner().unwrap();
    run(&[format!("COPY {} FROM STDIN (FORMAT csv)", tabelle)], Some(&buf));
}
