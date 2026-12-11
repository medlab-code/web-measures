// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later

//! Compare le décodage Rust (`decode::decode_band`) à celui de Pillow, sur des photos HD réelles, et l'effet sur
//! l'inclinaison trouvée. Cas écrits par `tools/cas-decodage.py` : JPEG dans `~/.cache/web-measures/cas-rust/hd/`,
//! bande de Pillow et résultat Python dans `~/.cache/web-measures/cas-rust/decodage/` (hors du dépôt).
//!
//! Commande : `cargo test --release -p mesures-core --test decode_reference -- --nocapture`
//! Échoue sur des dimensions différentes, un résultat de famille différente (succès, échec, échec avec verticales
//! « lâches ») ou un haut (`up`) à plus de [`ECART_MAX_DEG`] de celui de Python. Pas d'égalité au pixel près :
//! la réduction 1/2 au décodage (IDCT 4×4) de `jpeg-decoder` diffère de celle de libjpeg-turbo (écart moyen ≈ 1
//! niveau de gris), et ni l'une ni l'autre ne fait foi (`docs/COEUR-RUST.md`, étape 2a).

use mesures_core::autotilt::{ELEV_MAX, ELEV_MIN, WIDTH, estimate_band};
use mesures_core::decode::decode_band;
use serde_json::Value;
use std::path::PathBuf;
use std::time::Instant;

/// Écart toléré entre les hauts trouvés sur la bande Rust et sur la bande Pillow (degrés) : 0,02 à 0,11° mesurés
/// sur les 6 photos (11/12/2026), sous l'incertitude propre des photos (0,12 à 0,37°).
const ECART_MAX_DEG: f64 = 0.15;

fn racine() -> PathBuf {
    PathBuf::from(std::env::var("HOME").unwrap_or_default()).join(".cache/web-measures/cas-rust")
}

/// Famille, haut (`up`), sigma et nombre d'arêtes d'un résultat, `loose` compris.
fn resume(v: &Value) -> (String, Option<[f64; 3]>, Option<f64>, Option<u64>) {
    let (donnees, famille) = match v.get("reason") {
        None => (Some(v), "succès".to_string()),
        Some(r) => (
            v.get("loose"),
            format!("échec ({})", r.as_str().unwrap_or("?")),
        ),
    };
    let up = donnees.and_then(|d| {
        let a = d.get("up")?.as_array()?;
        Some([a[0].as_f64()?, a[1].as_f64()?, a[2].as_f64()?])
    });
    let sigma = donnees.and_then(|d| d.get("sigma")?.as_f64());
    let count = donnees.and_then(|d| d.get("count")?.as_u64());
    (famille, up, sigma, count)
}

fn angle_deg(a: [f64; 3], b: [f64; 3]) -> f64 {
    let cos = (a[0] * b[0] + a[1] * b[1] + a[2] * b[2]) / (norme(a) * norme(b));
    cos.clamp(-1.0, 1.0).acos().to_degrees()
}

fn norme(a: [f64; 3]) -> f64 {
    (a[0] * a[0] + a[1] * a[1] + a[2] * a[2]).sqrt()
}

#[test]
fn decodage_conforme_a_pillow() {
    let dossier = racine().join("decodage");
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
            "Essai sauté : aucun cas dans {}. Les générer avec `tools/cas-decodage.py`.",
            dossier.display()
        );
        return;
    }
    eprintln!(
        "{:<36} {:>5} {:>7} {:>7} {:>7} {:>7} {:>8} {:>7} {:>9} {:>9} {:>8} {:>8}",
        "photo",
        "max",
        "moy",
        "diff %",
        "°",
        "famille",
        "σ Py",
        "σ Rs",
        "n Py",
        "n Rs",
        "Pillow",
        "Rust"
    );
    let mut dimensions_differentes = 0;
    let mut hors_tolerance = 0;
    for nom in &noms {
        let json: Value =
            serde_json::from_slice(&std::fs::read(dossier.join(format!("{nom}.json"))).unwrap())
                .unwrap();
        let entier = |c: &str| json[c].as_u64().unwrap() as usize;
        let (row0, height, width, rows) = (
            entier("row0"),
            entier("height"),
            entier("width"),
            entier("rows"),
        );
        let azimuth = json["azimuth"].as_f64().unwrap();
        let pillow: Vec<f32> = std::fs::read(dossier.join(format!("{nom}.f32")))
            .unwrap()
            .as_chunks::<4>()
            .0
            .iter()
            .map(|b| f32::from_le_bytes(*b))
            .collect();
        let jpeg = std::fs::read(racine().join(format!("hd/{nom}.jpg"))).unwrap();

        // Décodage Rust : meilleur de 3 temps.
        let mut meilleur = f64::INFINITY;
        let mut lu = None;
        for _ in 0..3 {
            let debut = Instant::now();
            lu = decode_band(&jpeg, WIDTH, ELEV_MIN, ELEV_MAX);
            meilleur = meilleur.min(debut.elapsed().as_secs_f64());
        }
        let Some((bande, r_row0, r_h, r_w)) = lu else {
            eprintln!("{nom} : décodage Rust refusé");
            dimensions_differentes += 1;
            continue;
        };
        if (r_row0, r_h, r_w, bande.len()) != (row0, height, width, rows * width) {
            eprintln!(
                "{nom} : dimensions différentes, Pillow row0 {row0} h {height} w {width} lignes {rows}, Rust row0 {r_row0} h {r_h} w {r_w} lignes {}",
                bande.len() / r_w.max(1)
            );
            dimensions_differentes += 1;
            continue;
        }
        let (mut max, mut somme, mut diff) = (0.0f32, 0.0f64, 0usize);
        for (a, b) in pillow.iter().zip(&bande) {
            let d = (a - b).abs();
            max = max.max(d);
            somme += f64::from(d);
            diff += usize::from(d > 0.0);
        }
        let n = bande.len() as f64;

        let rs: Value =
            serde_json::from_str(&estimate_band(&bande, r_row0, r_h, r_w, azimuth).to_json())
                .unwrap();
        let (fam_py, up_py, sig_py, cnt_py) = resume(&json["resultat"]);
        let (fam_rs, up_rs, sig_rs, cnt_rs) = resume(&rs);
        let angle = match (up_py, up_rs) {
            (Some(a), Some(b)) => Some(angle_deg(a, b)),
            _ => None,
        };
        let ecart = angle.map_or("-".into(), |a| format!("{a:.4}"));
        let fam = if fam_py == fam_rs {
            fam_py.chars().take(7).collect::<String>()
        } else {
            format!("{fam_py} / {fam_rs}")
        };
        eprintln!(
            "{:<36} {:>5.0} {:>7.3} {:>7.1} {:>7} {:>7} {:>8} {:>7} {:>9} {:>9} {:>7.3}s {:>7.3}s",
            nom,
            max,
            somme / n,
            100.0 * diff as f64 / n,
            ecart,
            fam,
            sig_py.map_or("-".into(), |s| format!("{s:.4}")),
            sig_rs.map_or("-".into(), |s| format!("{s:.4}")),
            cnt_py.map_or("-".into(), |c| c.to_string()),
            cnt_rs.map_or("-".into(), |c| c.to_string()),
            json["temps_pillow"].as_f64().unwrap(),
            meilleur
        );
        if fam_py != fam_rs || up_py.is_some() != up_rs.is_some() {
            eprintln!("    familles différentes : Python {fam_py}, Rust {fam_rs}");
            hors_tolerance += 1;
        } else if angle.is_some_and(|a| a > ECART_MAX_DEG) {
            eprintln!("    haut à {ecart}° de Python (tolérance {ECART_MAX_DEG}°)");
            hors_tolerance += 1;
        }
    }
    assert!(
        dimensions_differentes == 0,
        "{dimensions_differentes} cas avec des dimensions différentes"
    );
    assert!(hors_tolerance == 0, "{hors_tolerance} cas hors tolérance");
}
