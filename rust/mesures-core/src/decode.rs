// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later

//! Décodage de la bande de ciel d'une photo équirectangulaire (JPEG), pour l'inclinaison automatique.
//!
//! Port de `decode_band` de `py/web_worker.py` : luminance seule, réduite dès le décodage par la mise à l'échelle de
//! la DCT (1/2, 1/4 ou 1/8, comme `Image.draft` de Pillow), éventuellement réduite encore en bilinéaire jusqu'à
//! `width` colonnes, puis rognée aux lignes de la bande d'élévation `elev_min..elev_max`.
//!
//! Choix de la crate `jpeg-decoder` : elle sait réduire à la DCT (IDCT 1/2, 1/4, 1/8, donc sans passer par la pleine
//! taille de 12 288 px), ce que `zune-jpeg` 0.5 ne sait pas (il sait en revanche sortir la luminance seule, mais à
//! pleine taille). `jpeg-decoder` ne rend pas la luminance seule d'un JPEG en couleur (`ColorTransform::None` est
//! inutilisable en 4:2:0 : il écrit les plans à plat et déborde) : on décode en RVB à l'échelle réduite, puis on
//! recalcule la luminance BT.601 (celle de la conversion JPEG), à ±1 près de la valeur Y d'origine. Sans la
//! dépendance `rayon` (pas de threads : compilable pour `wasm32-unknown-unknown`).
//!
//! L'équivalence avec Pillow n'est pas au bit près : l'IDCT réduite de `jpeg-decoder` n'est pas celle de libjpeg.

use jpeg_decoder::{Decoder, PixelFormat};

/// Bande décodée : (pixels en float32 ligne par ligne, première ligne `row0`, hauteur `h` et largeur `w` de l'image
/// réduite entière, dont la bande ne garde que les lignes `row0..row1`).
pub type Bande = (Vec<f32>, usize, usize, usize);

/// Photo équirectangulaire en niveaux de gris, réduite à `width` colonnes au plus et rognée à la bande d'élévation
/// `elev_min..elev_max` (degrés). `None` si le JPEG est illisible ou si l'image n'est pas équirectangulaire
/// (`full_w < 2 * full_h - 2`). Rend `(bande, row0, h, w)`.
pub fn decode_band(data: &[u8], width: usize, elev_min: f64, elev_max: f64) -> Option<Bande> {
    let mut decoder = Decoder::new(data);
    decoder.read_info().ok()?;
    let info = decoder.info()?;
    let (src_w, src_h) = (usize::from(info.width), usize::from(info.height));
    // Même demande que `draft` : au moins `min(width, w)` colonnes, hauteur proportionnelle.
    let want_w = width.min(src_w);
    let want_h = (want_w as f64 * src_h as f64 / src_w as f64).round() as usize;
    let (full_w, full_h) = decoder
        .scale(
            u16::try_from(want_w).ok()?,
            u16::try_from(want_h.max(1)).ok()?,
        )
        .ok()
        .map(|(w, h)| (usize::from(w), usize::from(h)))?;
    if full_w < (2 * full_h).saturating_sub(2) {
        return None; // pas une photo équirectangulaire
    }
    let (w, h) = (
        width.min(full_w),
        (width.min(full_w) as f64 * full_h as f64 / full_w as f64).round() as usize,
    );
    let row0 = ((90.0 - elev_max) / 180.0 * h as f64) as usize;
    let row1 = (((90.0 - elev_min) / 180.0 * h as f64) as usize).min(h);
    if row1 <= row0 {
        return None;
    }
    let pixels = decoder.decode().ok()?;
    let n = full_w * full_h;
    let bt601 = |p: &[u8; 3]| -> u8 {
        // Y = 0,299 R + 0,587 G + 0,114 B, en virgule fixe (16 bits), arrondi.
        ((19595 * u32::from(p[0]) + 38470 * u32::from(p[1]) + 7471 * u32::from(p[2]) + 32768) >> 16)
            as u8
    };
    if (w, h) == (full_w, full_h) {
        let bande = match info.pixel_format {
            PixelFormat::L8 if pixels.len() >= n => pixels[row0 * w..row1 * w]
                .iter()
                .map(|&p| f32::from(p))
                .collect(),
            PixelFormat::RGB24 if pixels.len() >= 3 * n => pixels[3 * row0 * w..3 * row1 * w]
                .as_chunks::<3>()
                .0
                .iter()
                .map(|p| f32::from(bt601(p)))
                .collect(),
            _ => return None,
        };
        return Some((bande, row0, h, w));
    }
    let cy = coefficients_plage(full_h, h, row0, row1);
    let src_y0 = cy.iter().map(|(d, _)| *d).min().unwrap_or(0);
    let src_y1 = cy
        .iter()
        .map(|(d, p)| d + p.len())
        .max()
        .unwrap_or(src_y0)
        .min(full_h);
    let src_h_band = src_y1 - src_y0;
    let cx = coefficients_plage(full_w, w, 0, w);
    let mut milieu = vec![0u8; w * src_h_band];
    match info.pixel_format {
        PixelFormat::L8 if pixels.len() >= n => {
            passe_horizontale(
                &pixels[src_y0 * full_w..src_y1 * full_w],
                full_w,
                w,
                &cx,
                &mut milieu,
            );
            drop(pixels);
        }
        PixelFormat::RGB24 if pixels.len() >= 3 * n => {
            let mut ligne_gris = vec![0u8; full_w];
            for local_y in 0..src_h_band {
                let off = 3 * (src_y0 + local_y) * full_w;
                for (dst, p) in ligne_gris
                    .iter_mut()
                    .zip(pixels[off..off + 3 * full_w].as_chunks::<3>().0)
                {
                    *dst = bt601(p);
                }
                passe_horizontale_ligne(
                    &ligne_gris,
                    &cx,
                    &mut milieu[local_y * w..(local_y + 1) * w],
                );
            }
            drop(pixels);
        }
        _ => return None,
    }
    let bande = passe_verticale_bande(&milieu, w, src_y0, &cy)
        .into_iter()
        .map(f32::from)
        .collect();
    Some((bande, row0, h, w))
}

/// Photo RVB 8 bits, réduite dès le décodage à `width` colonnes au plus (mise à l'échelle de la DCT, comme `_open` de
/// `py/web_worker.py` avec `Image.draft`, sans redimensionnement ensuite) : (pixels RVB ligne par ligne, largeur,
/// hauteur). `None` si le JPEG est illisible. Un JPEG en niveaux de gris est étendu en RVB.
pub fn decode_rgb(data: &[u8], width: usize) -> Option<(Vec<u8>, usize, usize)> {
    let mut decoder = Decoder::new(data);
    decoder.read_info().ok()?;
    let info = decoder.info()?;
    let (src_w, src_h) = (usize::from(info.width), usize::from(info.height));
    let want_w = width.min(src_w);
    let want_h = (want_w as f64 * src_h as f64 / src_w as f64).round() as usize;
    let (w, h) = decoder
        .scale(
            u16::try_from(want_w).ok()?,
            u16::try_from(want_h.max(1)).ok()?,
        )
        .ok()
        .map(|(w, h)| (usize::from(w), usize::from(h)))?;
    let mut pixels = decoder.decode().ok()?;
    let n = w * h;
    let rgb = match info.pixel_format {
        PixelFormat::RGB24 if pixels.len() >= 3 * n => {
            pixels.truncate(3 * n);
            pixels
        }
        PixelFormat::L8 if pixels.len() >= n => {
            pixels[..n].iter().flat_map(|&g| [g, g, g]).collect()
        }
        _ => return None,
    };
    Some((rgb, w, h))
}

/// Coefficients d'un filtre triangulaire (bilinéaire de Pillow, avec élargissement à la réduction) :
/// pour les sorties `out0..out1`, `(premier pixel d'entrée, poids normalisés)`.
fn coefficients_plage(
    n_in: usize,
    n_out: usize,
    out0: usize,
    out1: usize,
) -> Vec<(usize, Vec<f32>)> {
    let echelle = n_in as f64 / n_out as f64;
    let filtre = echelle.max(1.0);
    let support = filtre; // rayon du filtre triangulaire : 1 pixel de sortie
    (out0..out1)
        .map(|i| {
            let centre = (i as f64 + 0.5) * echelle;
            let debut = ((centre - support).floor().max(0.0)) as usize;
            let fin = ((centre + support).ceil() as usize).min(n_in);
            let mut poids: Vec<f64> = (debut..fin)
                .map(|j| {
                    let x = ((j as f64 + 0.5 - centre) / filtre).abs();
                    (1.0 - x).max(0.0)
                })
                .collect();
            let somme: f64 = poids.iter().sum();
            if somme > 0.0 {
                poids.iter_mut().for_each(|p| *p /= somme);
            }
            (debut, poids.into_iter().map(|p| p as f32).collect())
        })
        .collect()
}

#[inline]
fn arrondi_u8(v: f32) -> u8 {
    v.round().clamp(0.0, 255.0) as u8
}

fn passe_horizontale_ligne(ligne: &[u8], cx: &[(usize, Vec<f32>)], dst: &mut [u8]) {
    for (out, (debut, poids)) in dst.iter_mut().zip(cx) {
        let s: f32 = poids
            .iter()
            .zip(&ligne[*debut..])
            .map(|(p, &v)| p * f32::from(v))
            .sum();
        *out = arrondi_u8(s);
    }
}

fn passe_horizontale(
    src: &[u8],
    w_in: usize,
    w_out: usize,
    cx: &[(usize, Vec<f32>)],
    milieu: &mut [u8],
) {
    for (ligne, dst) in src.chunks_exact(w_in).zip(milieu.chunks_exact_mut(w_out)) {
        passe_horizontale_ligne(ligne, cx, dst);
    }
}

fn passe_verticale_bande(
    milieu: &[u8],
    w_out: usize,
    src_y0: usize,
    cy: &[(usize, Vec<f32>)],
) -> Vec<u8> {
    let mut sortie = Vec::with_capacity(w_out * cy.len());
    let mut acc = vec![0.0f32; w_out];
    for (debut, poids) in cy {
        acc.fill(0.0);
        for (k, &p) in poids.iter().enumerate() {
            let row = &milieu[(debut - src_y0 + k) * w_out..(debut - src_y0 + k + 1) * w_out];
            for (a, &v) in acc.iter_mut().zip(row) {
                *a += p * f32::from(v);
            }
        }
        sortie.extend(acc.iter().map(|&s| arrondi_u8(s)));
    }
    sortie
}

/// Réduction bilinéaire séparable d'une image 8 bits (horizontale puis verticale, arrondi à l'octet à chaque passe
/// comme Pillow).
#[cfg(test)]
fn redimensionner_bilineaire(
    src: &[u8],
    w_in: usize,
    h_in: usize,
    w_out: usize,
    h_out: usize,
) -> Vec<u8> {
    let cx = coefficients_plage(w_in, w_out, 0, w_out);
    let mut milieu = vec![0u8; w_out * h_in];
    passe_horizontale(src, w_in, w_out, &cx, &mut milieu);
    let cy = coefficients_plage(h_in, h_out, 0, h_out);
    passe_verticale_bande(&milieu, w_out, 0, &cy)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn octets_illisibles() {
        assert!(decode_band(b"pas un jpeg", 6144, -45.0, 3.0).is_none());
        assert!(decode_band(&[], 6144, -45.0, 3.0).is_none());
    }

    #[test]
    fn reduction_conserve_un_aplat() {
        let src = vec![100u8; 40 * 20];
        let r = redimensionner_bilineaire(&src, 40, 20, 16, 8);
        assert_eq!(r.len(), 16 * 8);
        assert!(r.iter().all(|&p| p == 100));
    }

    #[test]
    fn bande_reduite_identique_a_image_entiere() {
        let (w_in, h_in, w_out, h_out) = (64, 32, 48, 24);
        let src: Vec<u8> = (0..w_in * h_in)
            .map(|i| ((i * 37 + 13) % 256) as u8)
            .collect();
        let full = redimensionner_bilineaire(&src, w_in, h_in, w_out, h_out);
        let (row0, row1) = (6, 15);
        let cx = coefficients_plage(w_in, w_out, 0, w_out);
        let cy = coefficients_plage(h_in, h_out, row0, row1);
        let src_y0 = cy.iter().map(|(d, _)| *d).min().unwrap();
        let src_y1 = cy.iter().map(|(d, p)| d + p.len()).max().unwrap();
        let mut milieu = vec![0u8; w_out * (src_y1 - src_y0)];
        passe_horizontale(
            &src[src_y0 * w_in..src_y1 * w_in],
            w_in,
            w_out,
            &cx,
            &mut milieu,
        );
        let band = passe_verticale_bande(&milieu, w_out, src_y0, &cy);
        assert_eq!(band, full[row0 * w_out..row1 * w_out]);
    }
}
