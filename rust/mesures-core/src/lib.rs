// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later

//! Cœur de calcul des mesures Panoramax : Rust pur, sans dépendance au navigateur.
//!
//! Testable par `cargo test` et réutilisable en natif ; la crate `mesures-wasm` l'expose à JavaScript.

pub mod autotilt;
pub mod capture;
pub mod decode;

/// Version de la bibliothèque (celle de l'espace de travail).
pub fn version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn version_non_vide() {
        assert!(!version().is_empty());
        assert_eq!(version().split('.').count(), 3);
    }
}
