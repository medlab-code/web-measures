// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later

//! Capture « virtuelle » Full HD de la vue affichée : calcul de l'image.
//!
//! Port de `capture` de `py/web_worker.py` et de `py/core/capture.py` (`_view_rays`, `_tilted_rays`, `_bilinear`,
//! `render_view`). Photo 360° (équirectangulaire) : projection perspective de la sphère ; photo classique : reprojection
//! de l'image plane selon la vue demandée. Le JPEG de sortie n'est pas encodé ici (le navigateur s'en charge).
//!
//! Fidélité : numpy calcule tout en float32 (les scalaires Python sont « faibles » depuis numpy 2 : ils prennent le type
//! du tableau). Ce port reprend l'ordre des opérations de Python, en `f32`, sans multiplication-addition fusionnée
//! (Rust n'en génère jamais seul). Seules `atan2` et `asin` peuvent différer d'un ulp de la bibliothèque mathématique
//! de numpy (SIMD ou libm).

use crate::decode::decode_rgb;

/// Taille de la vue produite.
pub const OUT_W: usize = 1920;
pub const OUT_H: usize = 1080;
/// Fond (gris) des pixels hors de la photo classique.
pub const BACKGROUND: u8 = 40;
/// Largeur de travail de la photo source (`CAPTURE_WIDTH` de `py/web_worker.py`).
pub const CAPTURE_WIDTH: usize = 6144;

/// Image source RVB 8 bits, ligne par ligne (3 octets par pixel).
pub struct Source<'a> {
    pub rgb: &'a [u8],
    pub w: usize,
    pub h: usize,
}

/// Cadrage demandé (arguments de `render_view`).
pub struct Vue {
    /// Azimut de la photo (centre de l'image), degrés.
    pub azimuth: f64,
    pub is360: bool,
    /// Cap de la vue (0 = nord), degrés.
    pub heading: f64,
    /// Inclinaison (positive vers le haut), degrés.
    pub pitch: f64,
    /// Champ vertical, degrés.
    pub vfov: f64,
    /// Champ horizontal de la photo classique (70° si absent ou nul).
    pub photo_hfov: Option<f64>,
    /// Verticale vraie de la photo (est, nord, haut), pour une vue redressée.
    pub up: Option<[f64; 3]>,
}

/// Rotation de `_tilted_rays`, préparée une fois (constantes converties en f32 comme numpy le fait).
struct Inclinaison {
    kx: f32,
    ky: f32,
    c: f32,
    s: f32,
    un_moins_c: f32,
}

impl Inclinaison {
    fn nouvelle(up: [f64; 3]) -> Option<Self> {
        let [ux, uy, uz] = up;
        let s = ux.hypot(uy);
        if s < 1e-12 {
            return None;
        }
        let (kx, ky) = (-uy / s, ux / s);
        Some(Self {
            kx: kx as f32,
            ky: ky as f32,
            c: uz as f32,
            s: s as f32,
            un_moins_c: (1.0 - uz) as f32,
        })
    }

    /// `_tilted_rays` : (dx, dy, dz) en (re, ru, rn).
    #[inline]
    fn appliquer(&self, dx: f32, dy: f32, dz: f32) -> (f32, f32, f32) {
        let (ve, vn, vu) = (dx, dz, dy);
        let (kx, ky, c, s, omc) = (self.kx, self.ky, self.c, self.s, self.un_moins_c);
        let kv = kx * ve + ky * vn;
        let re = ve * c + (ky * vu) * s + (kx * kv) * omc;
        let rn = vn * c + (-kx * vu) * s + (ky * kv) * omc;
        let ru = vu * c + (kx * vn - ky * ve) * s;
        (re, ru, rn)
    }
}

/// `_bilinear` pour un pixel : interpolation bilinéaire des trois canaux, avec bouclage horizontal (360°) ou
/// pincement aux bords (photo classique).
#[inline]
fn bilineaire(src: &Source, xs: f32, ys: f32, boucle: bool) -> [f32; 3] {
    let (w, h) = (src.w as i32, src.h as i32);
    let x0 = xs.floor() as i32;
    let y0 = ys.floor() as i32;
    // numpy : f32 − int32 passe en float64, puis retour en float32 (exact ici).
    let fx = (f64::from(xs) - f64::from(x0)) as f32;
    let fy = (f64::from(ys) - f64::from(y0)) as f32;
    let (x1, y1) = (x0 + 1, y0 + 1);
    let (x0, x1) = if boucle {
        (x0.rem_euclid(w), x1.rem_euclid(w))
    } else {
        (x0.clamp(0, w - 1), x1.clamp(0, w - 1))
    };
    let (y0, y1) = (y0.clamp(0, h - 1), y1.clamp(0, h - 1));
    let un_fx = 1.0 - fx;
    let un_fy = 1.0 - fy;
    let (w00, w01, w10, w11) = (un_fx * un_fy, fx * un_fy, un_fx * fy, fx * fy);
    let px = |y: i32, x: i32| {
        let i = 3 * (y as usize * src.w + x as usize);
        &src.rgb[i..i + 3]
    };
    let (p00, p01, p10, p11) = (px(y0, x0), px(y0, x1), px(y1, x0), px(y1, x1));
    let mut sortie = [0.0f32; 3];
    for (k, o) in sortie.iter_mut().enumerate() {
        let mut v = f32::from(p00[k]) * w00;
        v += f32::from(p01[k]) * w01;
        v += f32::from(p10[k]) * w10;
        v += f32::from(p11[k]) * w11;
        *o = v;
    }
    sortie
}

/// `np.clip(v, 0, 255).astype(np.uint8)` : borné puis tronqué.
#[inline]
fn en_octet(v: f32) -> u8 {
    v.clamp(0.0, 255.0) as u8
}

/// Calcule la vue `width` × `height` (RVB 8 bits, ligne par ligne) à partir de la photo source : `render_view` de
/// `py/core/capture.py`, sortie bornée à 0..255 et tronquée.
pub fn render_view(src: &Source, vue: &Vue, width: usize, height: usize) -> Vec<u8> {
    render_view_stride::<3>(src, vue, width, height)
}

fn render_view_stride<const STRIDE: usize>(
    src: &Source,
    vue: &Vue,
    width: usize,
    height: usize,
) -> Vec<u8> {
    if width == 0 || height == 0 {
        return Vec::new();
    }
    let total = STRIDE.saturating_mul(width).saturating_mul(height);
    if src.w == 0
        || src.h == 0
        || src.rgb.len() < 3usize.saturating_mul(src.w).saturating_mul(src.h)
        || !vue.vfov.is_finite()
        || vue.vfov <= 0.0
        || vue.vfov >= 180.0
    {
        let mut out = vec![BACKGROUND; total];
        if STRIDE == 4 {
            for px in out.as_chunks_mut::<4>().0 {
                px[3] = 255;
            }
        }
        return out;
    }
    // `_view_rays`
    let f = ((height as f64 / 2.0) / (vue.vfov.to_radians() / 2.0).tan()) as f32;
    let decal_u = (0.5 - width as f64 / 2.0) as f32;
    let decal_v = (height as f64 / 2.0 - 0.5) as f32;
    let u: Vec<f32> = (0..width).map(|i| (i as f32 + decal_u) / f).collect();
    let p = vue.pitch.to_radians();
    let (cp, sp) = (p.cos() as f32, p.sin() as f32);
    let h = vue.heading.to_radians();
    let (ch, sh) = (h.cos() as f32, h.sin() as f32);
    let inclinaison = vue.up.and_then(Inclinaison::nouvelle);
    let a = vue.azimuth.to_radians();
    let (ca, sa) = (a.cos() as f32, a.sin() as f32);

    let (sw, shh) = (src.w, src.h);
    let deux_pi = (2.0 * std::f64::consts::PI) as f32;
    let pi = std::f64::consts::PI as f32;
    let hfov = vue
        .photo_hfov
        .filter(|&h| h.is_finite() && h > 0.0 && h < 180.0)
        .unwrap_or(70.0);
    let fc = ((sw as f64 / 2.0) / (hfov.to_radians() / 2.0).tan()) as f32;
    let (cx, cy) = (
        (sw as f64 / 2.0 - 0.5) as f32,
        (shh as f64 / 2.0 - 0.5) as f32,
    );
    let (xmax, ymax) = ((sw - 1) as f32, (shh - 1) as f32);
    let (swf, shf) = (sw as f32, shh as f32);

    let mut sortie = vec![0u8; total];
    let dir_photo = |x: f32, y2: f32, y2_2: f32, z2_sh: f32, z2_ch: f32| -> (f32, f32, f32) {
        let x3 = x * ch + z2_sh;
        let z3 = -x * sh + z2_ch;
        let n = (x3 * x3 + y2_2 + z3 * z3).sqrt();
        let (mut dx, mut dy, mut dz) = (x3 / n, y2 / n, z3 / n);
        if let Some(inc) = &inclinaison {
            (dx, dy, dz) = inc.appliquer(dx, dy, dz);
        }
        (dx * ca - dz * sa, dy, dx * sa + dz * ca)
    };
    let ecrire = |sortie: &mut [u8], o: usize, valeur: [f32; 3]| {
        for k in 0..3 {
            sortie[o + k] = en_octet(valeur[k]);
        }
        if STRIDE == 4 {
            sortie[o + 3] = 255;
        }
    };
    for j in 0..height {
        let y = (decal_v - j as f32) / f;
        // invariants de la ligne (rotation pitch pour z = 1.0f32 et sous-produits)
        let y2 = y * cp + sp;
        let z2 = -y * sp + cp;
        let y2_2 = y2 * y2;
        let z2_sh = z2 * sh;
        let z2_ch = z2 * ch;
        let row_o = STRIDE * j * width;
        if vue.is360 {
            for (i, &x) in u.iter().enumerate() {
                let (px, py, pz) = dir_photo(x, y2, y2_2, z2_sh, z2_ch);
                let lon = px.atan2(pz);
                let lat = py.clamp(-1.0, 1.0).asin();
                let xs = (lon / deux_pi + 0.5) * swf - 0.5;
                let ys = (0.5 - lat / pi) * shf - 0.5;
                ecrire(
                    &mut sortie,
                    row_o + STRIDE * i,
                    bilineaire(src, xs, ys, true),
                );
            }
        } else {
            for (i, &x) in u.iter().enumerate() {
                let (px, py, pz) = dir_photo(x, y2, y2_2, z2_sh, z2_ch);
                let xs = cx + fc * px / pz;
                let ys = cy - fc * py / pz;
                let valeur = if pz > 1e-6 && xs >= 0.0 && xs <= xmax && ys >= 0.0 && ys <= ymax {
                    bilineaire(src, xs, ys, false)
                } else {
                    [f32::from(BACKGROUND); 3]
                };
                ecrire(&mut sortie, row_o + STRIDE * i, valeur);
            }
        }
    }
    sortie
}

/// Capture HD de la vue (`capture` de `py/web_worker.py`, sans l'encodage JPEG) : décode la photo (réduite à
/// [`CAPTURE_WIDTH`] au décodage), calcule la vue [`OUT_W`] × [`OUT_H`] et la rend en RGBA (alpha 255), prête pour
/// `ImageData`. `None` si la photo est illisible.
#[allow(clippy::too_many_arguments)]
pub fn capture(
    data: &[u8],
    azimuth: f64,
    is360: bool,
    heading: f64,
    pitch: f64,
    vfov: f64,
    photo_hfov: Option<f64>,
    up: Option<[f64; 3]>,
) -> Option<Vec<u8>> {
    let (rgb, w, h) = decode_rgb(data, CAPTURE_WIDTH)?;
    let is360 = is360 || w as f64 >= 1.9 * h as f64;
    let vue = Vue {
        azimuth,
        is360,
        heading,
        pitch,
        vfov,
        photo_hfov: if is360 { None } else { photo_hfov },
        up,
    };
    Some(render_view_stride::<4>(
        &Source { rgb: &rgb, w, h },
        &vue,
        OUT_W,
        OUT_H,
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn octets_illisibles() {
        assert!(capture(b"pas un jpeg", 0.0, true, 0.0, 0.0, 60.0, None, None).is_none());
    }

    #[test]
    fn photo_unie_donne_vue_unie() {
        let rgb = vec![[10u8, 120, 250]; 64 * 32].concat();
        let src = Source {
            rgb: &rgb,
            w: 64,
            h: 32,
        };
        let vue = Vue {
            azimuth: 30.0,
            is360: true,
            heading: 100.0,
            pitch: -10.0,
            vfov: 50.0,
            photo_hfov: None,
            up: Some([0.02, 0.01, 0.9997]),
        };
        let v = render_view(&src, &vue, 16, 9);
        // Les poids ne somment pas exactement 1 en float32 : la troncature peut retirer 1 niveau.
        let attendu = [10u8, 120, 250];
        assert!(
            v.chunks(3)
                .all(|p| p.iter().zip(attendu).all(|(a, b)| a.abs_diff(b) <= 1))
        );
    }

    #[test]
    fn classique_hors_image_en_fond() {
        let rgb = vec![[200u8; 3]; 40 * 30].concat();
        let src = Source {
            rgb: &rgb,
            w: 40,
            h: 30,
        };
        let vue = Vue {
            azimuth: 0.0,
            is360: false,
            heading: 180.0,
            pitch: 0.0,
            vfov: 40.0,
            photo_hfov: Some(60.0),
            up: None,
        };
        let v = render_view(&src, &vue, 8, 6);
        assert!(v.iter().all(|&o| o == BACKGROUND));
    }

    #[test]
    fn sortie_vide_et_source_vide_ou_tronquee() {
        let rgb = vec![120u8; 3 * 8 * 4];
        let vue = Vue {
            azimuth: 0.0,
            is360: true,
            heading: 0.0,
            pitch: 0.0,
            vfov: 50.0,
            photo_hfov: None,
            up: None,
        };
        let valide = Source {
            rgb: &rgb,
            w: 8,
            h: 4,
        };
        assert!(render_view(&valide, &vue, 0, 6).is_empty());
        assert!(render_view(&valide, &vue, 6, 0).is_empty());

        let vide = Source {
            rgb: &[],
            w: 0,
            h: 4,
        };
        assert_eq!(render_view(&vide, &vue, 4, 3), vec![BACKGROUND; 3 * 4 * 3]);

        let tronquee = Source {
            rgb: &rgb[..10],
            w: 8,
            h: 4,
        };
        assert_eq!(
            render_view(&tronquee, &vue, 4, 3),
            vec![BACKGROUND; 3 * 4 * 3]
        );
    }

    #[test]
    fn champ_invalide_protege() {
        let rgb = vec![150u8; 3 * 16 * 12];
        let src = Source {
            rgb: &rgb,
            w: 16,
            h: 12,
        };
        for vfov in [0.0, -20.0, 180.0, f64::NAN] {
            let vue = Vue {
                azimuth: 0.0,
                is360: false,
                heading: 0.0,
                pitch: 0.0,
                vfov,
                photo_hfov: Some(70.0),
                up: None,
            };
            assert_eq!(render_view(&src, &vue, 4, 3), vec![BACKGROUND; 3 * 4 * 3]);
        }
        for photo_hfov in [Some(-10.0), Some(180.0), Some(f64::NAN)] {
            let vue = Vue {
                azimuth: 0.0,
                is360: false,
                heading: 0.0,
                pitch: 0.0,
                vfov: 40.0,
                photo_hfov,
                up: None,
            };
            let v = render_view(&src, &vue, 4, 3);
            assert_eq!(v.len(), 3 * 4 * 3);
            assert!(v.contains(&150));
        }
    }
}
