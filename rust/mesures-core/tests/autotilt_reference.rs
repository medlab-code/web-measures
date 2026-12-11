// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later

//! Compare le port Rust de `autotilt` aux cas de référence écrits par `tools/cas-autotilt.py`
//! (dossier `~/.cache/web-measures/cas-rust/autotilt/`, hors du dépôt).
//!
//! Commande : `cargo test --release -p mesures-core --test autotilt_reference -- --nocapture`
//! (le mode debug est trop lent sur les bandes de 6144 colonnes).

use mesures_core::autotilt::{estimate_band, estimate_standard_json, segments};
use serde_json::Value;
use std::path::PathBuf;

const TOL_ANGLE: f64 = 1e-9;
const TOL_CHAMP: f64 = 1e-9;

fn dossier() -> PathBuf {
    let home = std::env::var("HOME").unwrap_or_default();
    PathBuf::from(home).join(".cache/web-measures/cas-rust/autotilt")
}

/// Égalité à `tol` près, absolue ou relative.
fn proche(a: f64, b: f64, tol: f64) -> bool {
    let d = (a - b).abs();
    d <= tol || d <= tol * a.abs().max(b.abs())
}

/// Compare deux dictionnaires de résultat clé par clé.
fn comparer_dict(chemin: &str, py: &Value, rs: &Value, ecarts: &mut Vec<String>) {
    let (Some(py), Some(rs)) = (py.as_object(), rs.as_object()) else {
        ecarts.push(format!("{chemin} : pas un objet"));
        return;
    };
    let mut cles_py: Vec<_> = py.keys().collect();
    let mut cles_rs: Vec<_> = rs.keys().collect();
    cles_py.sort();
    cles_rs.sort();
    if cles_py != cles_rs {
        ecarts.push(format!(
            "{chemin} : clés différentes, Python {cles_py:?}, Rust {cles_rs:?}"
        ));
    }
    for (cle, vp) in py {
        let Some(vr) = rs.get(cle) else { continue };
        let nom = format!("{chemin}.{cle}");
        match (vp, vr) {
            (Value::Array(a), Value::Array(b)) if a.len() == b.len() => {
                for (i, (x, y)) in a.iter().zip(b).enumerate() {
                    comparer_valeurs(&format!("{nom}[{i}]"), x, y, ecarts);
                }
            }
            _ => comparer_valeurs(&nom, vp, vr, ecarts),
        }
    }
}

/// Entiers et textes égaux ; nombres flottants à `TOL_CHAMP` près.
fn comparer_valeurs(nom: &str, vp: &Value, vr: &Value, ecarts: &mut Vec<String>) {
    let entier = vp.is_i64() || vp.is_u64();
    match (vp.as_f64(), vr.as_f64()) {
        (Some(a), Some(b)) if !entier => {
            if !proche(a, b, TOL_CHAMP) {
                ecarts.push(format!("{nom} : Python {a:e}, Rust {b:e}"));
            }
        }
        _ => {
            if vp != vr {
                ecarts.push(format!("{nom} : Python {vp}, Rust {vr}"));
            }
        }
    }
}

fn verifier_cas(nom: &str, json: &Value, octets: &[u8]) -> Vec<String> {
    let mut ecarts = Vec::new();
    let entier = |c: &str| json[c].as_u64().unwrap() as usize;
    let (row0, height, width) = (entier("row0"), entier("height"), entier("width"));
    let azimuth = json["azimuth"].as_f64().unwrap();
    let bande: Vec<f32> = octets
        .as_chunks::<4>()
        .0
        .iter()
        .map(|b| f32::from_le_bytes(*b))
        .collect();
    if bande.len() != entier("rows") * width {
        return vec![format!("{nom} : taille de bande incohérente")];
    }

    // (1) segments
    let attendus = json["pairs"].as_array().unwrap();
    let obtenus = segments(&bande, row0, height, width, azimuth);
    if attendus.len() != obtenus.len() {
        ecarts.push(format!(
            "segments : {} en Python, {} en Rust",
            attendus.len(),
            obtenus.len()
        ));
    }
    let mut nb_diff = 0;
    for (i, (p, r)) in attendus.iter().zip(&obtenus).enumerate() {
        let p4 = [
            p[0][0].as_f64().unwrap(),
            p[0][1].as_f64().unwrap(),
            p[1][0].as_f64().unwrap(),
            p[1][1].as_f64().unwrap(),
        ];
        let r4 = [r.bottom.0, r.bottom.1, r.top.0, r.top.1];
        if p4.iter().zip(&r4).any(|(a, b)| (a - b).abs() > TOL_ANGLE) {
            if nb_diff == 0 {
                ecarts.push(format!(
                    "premier segment différent : indice {i}, Python {p4:?}, Rust {r4:?}"
                ));
            }
            nb_diff += 1;
        }
    }
    if nb_diff > 0 {
        ecarts.push(format!("{nb_diff} segments différents (sur les communs)"));
    }

    // (2) estimate_band
    let rs: Value =
        serde_json::from_str(&estimate_band(&bande, row0, height, width, azimuth).to_json())
            .expect("to_json invalide");
    let py = &json["resultat"];
    let famille = |v: &Value| match (v.get("reason"), v.get("loose")) {
        (None, _) => "succès",
        (Some(_), None) => "échec",
        (Some(_), Some(_)) => "échec avec loose",
    };
    if famille(py) != famille(&rs) {
        ecarts.push(format!(
            "famille : Python {}, Rust {}",
            famille(py),
            famille(&rs)
        ));
    } else if let Some(raison) = py.get("reason") {
        if raison != &rs["reason"] {
            ecarts.push(format!("reason : Python {raison}, Rust {}", rs["reason"]));
        }
        if let Some(loose) = py.get("loose") {
            comparer_dict("loose", loose, &rs["loose"], &mut ecarts);
        }
    } else {
        comparer_dict("résultat", py, &rs, &mut ecarts);
    }

    // (3) `autotilt.estimate` (seuils standard) : le même dict qu'un succès de `web_tilt.estimate`, sinon `null`
    let std: Value = serde_json::from_str(&estimate_standard_json(
        &bande, row0, height, width, azimuth,
    ))
    .expect("estimate_standard_json invalide");
    if py.get("reason").is_some() {
        if !std.is_null() {
            ecarts.push(format!("autotilt.estimate : null attendu, Rust {std}"));
        }
    } else {
        comparer_dict("autotilt.estimate", py, &std, &mut ecarts);
    }
    ecarts
}

#[test]
fn autotilt_conforme_aux_cas_python() {
    let dossier = dossier();
    let mut noms: Vec<String> = std::fs::read_dir(&dossier)
        .map(|d| {
            d.flatten()
                .filter_map(|e| {
                    let n = e.file_name().to_string_lossy().into_owned();
                    n.strip_suffix(".json").map(str::to_string)
                })
                .collect()
        })
        .unwrap_or_default();
    noms.sort();
    if noms.is_empty() {
        eprintln!(
            "Essai sauté : aucun cas dans {}. Les générer avec `tools/cas-autotilt.py`.",
            dossier.display()
        );
        return;
    }
    let mut en_echec = 0;
    for nom in &noms {
        let json: Value =
            serde_json::from_slice(&std::fs::read(dossier.join(format!("{nom}.json"))).unwrap())
                .unwrap();
        let octets = std::fs::read(dossier.join(format!("{nom}.f32"))).unwrap();
        let ecarts = verifier_cas(nom, &json, &octets);
        if ecarts.is_empty() {
            eprintln!("{nom} : ok");
        } else {
            en_echec += 1;
            eprintln!("{nom} : {} écart(s)", ecarts.len());
            for e in &ecarts {
                eprintln!("    {e}");
            }
        }
    }
    assert!(
        en_echec == 0,
        "{en_echec} cas sur {} avec des écarts",
        noms.len()
    );
}
