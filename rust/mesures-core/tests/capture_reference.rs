// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later

//! Compare la capture Rust (`capture::render_view` et `capture::capture`) à celle de Python (`py/core/capture.py`,
//! numpy float32). Cas écrits par `tools/cas-capture.py` dans `~/.cache/web-measures/cas-rust/capture/` (hors du dépôt) :
//! sources RVB brutes, paramètres, sortie de `render_view` à source égale (`.egal.rgb`) et sortie de bout en bout de
//! `capture` de `py/web_worker.py` avant l'encodage JPEG (`.bout.rgb`, photos HD).
//!
//! Commande : `cargo test --release -p mesures-core --test capture_reference -- --nocapture`
//!
//! (a) À source égale : le calcul est le même en float32, dans le même ordre ; mesuré le 11/12/2026 : identique bit à
//! bit sur les 16 cas (`atan2` et `asin` de la libm du système rendent les mêmes float32 que numpy ici). On exige donc
//! l'égalité (un écart d'un ulp d'une autre libm, par exemple sur une autre machine, ferait basculer de 1 niveau de
//! rares pixels : on revoirait alors le seuil en le justifiant).
//! (b) De bout en bout : le décodeur Rust (`jpeg-decoder`) diffère de Pillow (libjpeg-turbo) d'environ 1 niveau en
//! moyenne à la réduction 1/2 (étape 2a), et davantage aux pixels à fort contraste ; mesuré : écart moyen de 0,6 à
//! 1,6, maximal 70. On affiche l'écart et on ne borne que la moyenne ([`MOYENNE_MAX_BOUT`]).

use mesures_core::capture::{OUT_H, OUT_W, Source, Vue, capture, render_view};
use serde_json::Value;
use std::path::PathBuf;
use std::time::Instant;

/// Écart moyen maximal (niveaux) de bout en bout : 1,62 mesuré au pire (décodeur différent), avec une marge de moitié.
const MOYENNE_MAX_BOUT: f64 = 2.5;

fn dossier() -> PathBuf {
    PathBuf::from(std::env::var("HOME").unwrap_or_default())
        .join(".cache/web-measures/cas-rust/capture")
}

/// (écart maximal, écart moyen, % de valeurs différentes).
fn ecart(a: &[u8], b: &[u8]) -> (u8, f64, f64) {
    assert_eq!(a.len(), b.len(), "tailles différentes");
    let (mut max, mut somme, mut diff) = (0u8, 0u64, 0usize);
    for (x, y) in a.iter().zip(b) {
        let d = x.abs_diff(*y);
        max = max.max(d);
        somme += u64::from(d);
        diff += usize::from(d > 0);
    }
    let n = a.len() as f64;
    (max, somme as f64 / n, 100.0 * diff as f64 / n)
}

fn vue(meta: &Value) -> Vue {
    let nombre = |c: &str| meta[c].as_f64().unwrap();
    Vue {
        azimuth: nombre("azimuth"),
        is360: meta["is360"].as_bool().unwrap(),
        heading: nombre("heading"),
        pitch: nombre("pitch"),
        vfov: nombre("vfov"),
        photo_hfov: meta["photo_hfov"].as_f64(),
        up: meta["up"].as_array().map(|a| {
            [
                a[0].as_f64().unwrap(),
                a[1].as_f64().unwrap(),
                a[2].as_f64().unwrap(),
            ]
        }),
    }
}

#[test]
fn capture_conforme_a_python() {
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
            "Essai sauté : aucun cas dans {}. Les générer avec `tools/cas-capture.py`.",
            dossier.display()
        );
        return;
    }
    eprintln!(
        "{:<24} {:>4} {:>8} {:>8} | {:>4} {:>8} {:>8} {:>8} {:>8}",
        "cas", "max", "moy", "diff %", "max", "moy", "diff %", "rendu", "capture"
    );
    let mut sources: std::collections::HashMap<String, Vec<u8>> = Default::default();
    let mut hors_seuil = 0;
    for nom in &noms {
        let meta: Value =
            serde_json::from_slice(&std::fs::read(dossier.join(format!("{nom}.json"))).unwrap())
                .unwrap();
        let source = meta["source"].as_str().unwrap().to_string();
        let (sw, sh) = (
            meta["src_w"].as_u64().unwrap() as usize,
            meta["src_h"].as_u64().unwrap() as usize,
        );
        let rgb = sources
            .entry(source.clone())
            .or_insert_with(|| std::fs::read(dossier.join(format!("src-{source}.rgb"))).unwrap());
        let v = vue(&meta);

        // (a) à source égale
        let debut = Instant::now();
        let sortie = render_view(&Source { rgb, w: sw, h: sh }, &v, OUT_W, OUT_H);
        let t_rendu = debut.elapsed().as_secs_f64();
        let attendu = std::fs::read(dossier.join(format!("{nom}.egal.rgb"))).unwrap();
        let (max, moy, part) = ecart(&sortie, &attendu);
        let mut ligne = format!("{nom:<24} {max:>4} {moy:>8.5} {part:>8.4} |");
        if max > 0 {
            eprintln!("    {nom} : écart à source égale (égalité exigée)");
            hors_seuil += 1;
        }

        // (b) de bout en bout, pour les photos HD
        if let Some(jpeg) = meta["jpeg"].as_str() {
            let data = std::fs::read(jpeg).unwrap();
            let debut = Instant::now();
            let rgba = capture(
                &data,
                v.azimuth,
                v.is360,
                v.heading,
                v.pitch,
                v.vfov,
                v.photo_hfov,
                v.up,
            )
            .expect("photo HD lisible");
            let t_capture = debut.elapsed().as_secs_f64();
            let rvb: Vec<u8> = rgba
                .as_chunks::<4>()
                .0
                .iter()
                .flat_map(|p| [p[0], p[1], p[2]])
                .collect();
            assert!(rgba.as_chunks::<4>().0.iter().all(|p| p[3] == 255));
            let attendu = std::fs::read(dossier.join(format!("{nom}.bout.rgb"))).unwrap();
            let (max, moy, part) = ecart(&rvb, &attendu);
            ligne += &format!(" {max:>4} {moy:>8.4} {part:>8.2} {t_rendu:>7.3}s {t_capture:>7.3}s");
            if moy > MOYENNE_MAX_BOUT {
                eprintln!("    {nom} : écart moyen de bout en bout hors seuil");
                hors_seuil += 1;
            }
        } else {
            ligne += &format!(" {:>4} {:>8} {:>8} {t_rendu:>7.3}s", "-", "-", "-");
        }
        eprintln!("{ligne}");
    }
    assert!(hors_seuil == 0, "{hors_seuil} cas hors seuil");
}
