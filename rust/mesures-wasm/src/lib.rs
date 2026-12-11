// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later

//! Liaison WebAssembly du cœur de calcul : fonctions exportées vers JavaScript par `wasm-bindgen`.

use wasm_bindgen::prelude::wasm_bindgen;

/// Version du cœur de calcul.
#[wasm_bindgen]
pub fn version() -> String {
    mesures_core::version().to_string()
}
