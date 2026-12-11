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
