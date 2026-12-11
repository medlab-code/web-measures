// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later

//! Liaison WebAssembly du cœur de calcul : fonctions exportées vers JavaScript par `wasm-bindgen`.

use wasm_bindgen::prelude::wasm_bindgen;

/// Version du cœur de calcul.
#[wasm_bindgen]
pub fn version() -> String {
    mesures_core::version().to_string()
}

/// Bande de gris décodée (voir `mesures_core::decode`) : pixels float32 ligne par ligne, première ligne `row0` de
/// l'image réduite de hauteur `h` et de largeur `w`.
#[wasm_bindgen]
pub struct Bande {
    data: Vec<f32>,
    row0: usize,
    h: usize,
    w: usize,
}

#[wasm_bindgen]
impl Bande {
    /// Pixels de la bande (copie dans un `Float32Array`).
    #[wasm_bindgen(getter)]
    pub fn data(&self) -> Vec<f32> {
        self.data.clone()
    }

    /// Première ligne de la bande dans l'image réduite.
    #[wasm_bindgen(getter)]
    pub fn row0(&self) -> usize {
        self.row0
    }

    /// Hauteur de l'image réduite entière.
    #[wasm_bindgen(getter)]
    pub fn h(&self) -> usize {
        self.h
    }

    /// Largeur de l'image réduite (et de la bande).
    #[wasm_bindgen(getter)]
    pub fn w(&self) -> usize {
        self.w
    }
}

/// Décode un JPEG en bande de gris (`undefined` si illisible ou non équirectangulaire).
#[wasm_bindgen]
pub fn decode_band(data: &[u8], width: usize, elev_min: f64, elev_max: f64) -> Option<Bande> {
    mesures_core::decode::decode_band(data, width, elev_min, elev_max)
        .map(|(data, row0, h, w)| Bande { data, row0, h, w })
}

/// Inclinaison automatique sur une bande déjà décodée : texte JSON de `Estimation::to_json`.
#[wasm_bindgen]
pub fn estimate_band(
    band: &[f32],
    row0: usize,
    height: usize,
    width: usize,
    azimuth: f64,
) -> String {
    mesures_core::autotilt::estimate_band(band, row0, height, width, azimuth).to_json()
}

/// Capture HD de la vue (voir `mesures_core::capture`) : pixels RGBA 1920 × 1080 prêts pour `ImageData` (`undefined`
/// si la photo est illisible). `up` : verticale vraie (3 nombres) ou absente ; `photo_hfov` : champ de la photo
/// classique ou absent.
#[allow(clippy::too_many_arguments)]
#[wasm_bindgen]
pub fn capture(
    data: &[u8],
    azimuth: f64,
    is360: bool,
    heading: f64,
    pitch: f64,
    vfov: f64,
    photo_hfov: Option<f64>,
    up: Option<Vec<f64>>,
) -> Option<Vec<u8>> {
    let up = match up {
        Some(v) => Some(<[f64; 3]>::try_from(v).ok()?),
        None => None,
    };
    mesures_core::capture::capture(data, azimuth, is360, heading, pitch, vfov, photo_hfov, up)
}

/// `web_tilt.estimate` de Python (fonction distante de `py/web_host.py`) : décodage de la photo HD puis inclinaison
/// automatique, texte JSON (`{"reason":"photo HD illisible"}` si la photo est illisible).
#[wasm_bindgen]
pub fn web_tilt_estimate(data: &[u8], azimuth: f64) -> String {
    use mesures_core::autotilt::{ELEV_MAX, ELEV_MIN, WIDTH};
    match mesures_core::decode::decode_band(data, WIDTH, ELEV_MIN, ELEV_MAX) {
        Some((band, row0, h, w)) => {
            mesures_core::autotilt::estimate_band(&band, row0, h, w, azimuth).to_json()
        }
        None => "{\"reason\":\"photo HD illisible\"}".to_string(),
    }
}

/// `core.autotilt.estimate` de Python (fonction distante de `py/web_host.py`) : décodage puis `fit` aux seuils
/// standard, texte JSON du résultat (`null` si la photo est illisible ou les verticales refusées).
#[wasm_bindgen]
pub fn autotilt_estimate(data: &[u8], azimuth: f64) -> String {
    use mesures_core::autotilt::{ELEV_MAX, ELEV_MIN, WIDTH};
    match mesures_core::decode::decode_band(data, WIDTH, ELEV_MIN, ELEV_MAX) {
        Some((band, row0, h, w)) => {
            mesures_core::autotilt::estimate_standard_json(&band, row0, h, w, azimuth)
        }
        None => "null".to_string(),
    }
}
