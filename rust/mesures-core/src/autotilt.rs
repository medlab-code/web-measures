// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later

//! Inclinaison d'une photo 360° calculée d'après ses verticales, sans clic.
//!
//! Port de `py/core/autotilt.py` (`segments`, `_refine`, `_clusters`, `_gap`, `fit`) et de la logique de
//! `py/web_tilt.py` (`estimate`, ici [`estimate_band`]), à partir de la bande déjà décodée (niveaux de gris en
//! `f32`, comme la rend `decode_band` de `py/web_worker.py`). Le décodage JPEG n'est pas ici.
//!
//! Fidélité à numpy : les opérations gardent le type et l'ordre de sommation de la version Python.
//! - `einsum("kr,krx->x", …)` de `segments` accumule en `f32`, la pente (k) en boucle extérieure puis la ligne (r),
//!   sans multiplication-addition fusionnée : vérifié bit à bit contre numpy ;
//! - les sommes sur le dernier axe (`sum(axis=…)`) suivent la sommation par paires de numpy (voir [`pairwise_f64`]) ;
//! - `np.round` arrondit au pair le plus proche (`round_ties_even`), `argmax` rend le premier maximum.

/// Bande analysée (degrés au-dessus de l'horizon), voir `ELEV_MIN`, `ELEV_MAX` de Python.
pub const ELEV_MIN: f64 = 3.0;
pub const ELEV_MAX: f64 = 45.0;
/// Hauteur d'une bande d'analyse (degrés).
pub const BAND_DEG: f64 = 2.5;
/// Pente maximale retenue (pixels par pixel).
pub const MAX_SLOPE: f64 = 0.12;
/// Pentes calculées, de part et d'autre.
pub const SLOPE_RANGE: f64 = 0.13;
pub const SLOPES: usize = 131;
/// Largeur de travail (photo HD : 12 288, décodée au demi).
pub const WIDTH: usize = 6144;
pub const MIN_SEGMENTS: usize = 40;
/// Incertitude maximale acceptée (degrés).
pub const MAX_SIGMA: f64 = 0.25;
/// Degrés de cap : segments d'une même arête.
pub const EDGE_BIN: f64 = 0.3;
/// Degrés : pieds dans une même grappe de cette largeur : une même arête.
pub const EDGE_MERGE: f64 = 1.5;
/// Plus grand secteur d'azimut sans arête (degrés) au-delà duquel la photo est « fragile ».
pub const FRAGILE_GAP: f64 = 150.0;
/// Arêtes distinctes en dessous desquelles la photo est « fragile ».
pub const FRAGILE_EDGES: usize = 8;
/// Incertitude par axe (degrés) au-delà de laquelle la photo est « fragile ».
pub const FRAGILE_SIGMA: f64 = 0.15;
/// `calibration.MAX_TILT` : au-delà, l'inclinaison est sûrement fausse.
pub const MAX_TILT: f64 = 10.0;
/// `LOOSE_SIGMA` de `web_tilt.py` : verticales gardées pour la vue du dessus jusqu'à cette incertitude (degrés).
pub const LOOSE_SIGMA: f64 = 0.5;
/// Raison d'échec la plus courante (`FEW_EDGES` de `web_tilt.py`).
pub const FEW_EDGES: &str = "pas assez d'arêtes verticales dans la photo";

/// Dispersion minimale des segments retenus (radians) : `math.radians(0.05)`.
fn floor_rad() -> f64 {
    0.05_f64.to_radians()
}

/// Direction (cap, élévation) en degrés.
pub type Direction = (f64, f64);

/// Segment quasi vertical : direction du bas, direction du haut.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Segment {
    pub bottom: Direction,
    pub top: Direction,
}

// ---------------------------------------------------------------------------------------------------------------
// Sommation par paires de numpy
// ---------------------------------------------------------------------------------------------------------------

/// Définit une somme identique à `np.add.reduce` sur un axe contigu (`pairwise_sum` de numpy) : moins de 8
/// éléments en séquence ; jusqu'à 128, huit accumulateurs puis leur arbre ; au-delà, coupure en deux moitiés.
macro_rules! pairwise {
    ($nom:ident, $t:ty) => {
        fn $nom(a: &[$t]) -> $t {
            let n = a.len();
            if n < 8 {
                let mut res: $t = 0.0;
                for &v in a {
                    res += v;
                }
                res
            } else if n <= 128 {
                let mut r = [0.0 as $t; 8];
                r.copy_from_slice(&a[..8]);
                let fin = n - n % 8;
                let mut i = 8;
                while i < fin {
                    for j in 0..8 {
                        r[j] += a[i + j];
                    }
                    i += 8;
                }
                let mut res = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
                while i < n {
                    res += a[i];
                    i += 1;
                }
                res
            } else {
                let mut n2 = n / 2;
                n2 -= n2 % 8;
                $nom(&a[..n2]) + $nom(&a[n2..])
            }
        }
    };
}
pairwise!(pairwise_f32, f32);
pairwise!(pairwise_f64, f64);

/// `np.median` d'un tableau `f32` (moyenne des deux valeurs centrales si le nombre est pair, en `f32`).
fn median_f32(values: &[f32]) -> f32 {
    let mut buf = values.to_vec();
    let n = buf.len();
    let mid = n / 2;
    let hi = *buf.select_nth_unstable_by(mid, f32::total_cmp).1;
    if n % 2 == 1 {
        hi
    } else {
        let lo = buf[..mid]
            .iter()
            .copied()
            .max_by(f32::total_cmp)
            .unwrap_or(hi);
        (lo + hi) / 2.0
    }
}

// ---------------------------------------------------------------------------------------------------------------
// segments
// ---------------------------------------------------------------------------------------------------------------

/// `np.linspace(-SLOPE_RANGE, SLOPE_RANGE, SLOPES)` (même formule que numpy : `i * pas + début`, fin exacte).
fn slopes() -> Vec<f64> {
    let start = -SLOPE_RANGE;
    let step = (SLOPE_RANGE - start) / (SLOPES - 1) as f64;
    let mut v: Vec<f64> = (0..SLOPES).map(|i| i as f64 * step + start).collect();
    v[SLOPES - 1] = SLOPE_RANGE;
    v
}

/// Décalages et poids d'une pente : la ligne r est lue décalée de `base[r]` (poids `1 − frac[r]`) et de
/// `base[r] + 1` (poids `frac[r]`). `plan` de `segments`.
struct Plan {
    /// Décalage dans la fenêtre élargie (`base − low`) de chaque ligne, pour les deux lectures.
    offset: [Vec<usize>; 2],
    weight: [Vec<f32>; 2],
}

/// Largeur d'un morceau de colonnes traité d'un coup : l'accumulateur reste dans le cache de premier niveau.
const CHUNK: usize = 1024;

/// Segments quasi verticaux de la bande : `((cap, élév.) bas, (cap, élév.) haut)`, directions brutes (cap de la
/// photo `azimuth` ajouté, comme les clics). Port de `segments` de `py/core/autotilt.py`.
///
/// `band` : `rows × width` valeurs en niveaux de gris, ligne par ligne ; `row0` : première ligne de la bande dans
/// la photo entière, de hauteur `height`.
pub fn segments(
    band: &[f32],
    row0: usize,
    height: usize,
    width: usize,
    azimuth: f64,
) -> Vec<Segment> {
    let mut out = Vec::new();
    if width < 3 || height == 0 || band.len() < width {
        return out;
    }
    let total_rows = band.len() / width;
    let deg = 180.0 / height as f64;
    let rows = ((BAND_DEG / deg).round_ties_even() as usize).max(8);

    // Gradient horizontal : gx[:, 1:-1] = band[:, 2:] - band[:, :-2], bords nuls.
    let mut gx = vec![0.0_f32; total_rows * width];
    for (g, b) in gx.chunks_exact_mut(width).zip(band.chunks_exact(width)) {
        for ((out, hi), lo) in g[1..width - 1].iter_mut().zip(&b[2..]).zip(&b[..width - 2]) {
            *out = hi - lo;
        }
    }

    let slopes = slopes();
    let offs: Vec<f64> = (0..rows)
        .map(|r| r as f64 - (rows as f64 - 1.0) / 2.0)
        .collect();
    // Bases entières des décalages (plancher), puis plan de chaque pente.
    let bases: Vec<Vec<i64>> = slopes
        .iter()
        .map(|b| offs.iter().map(|o| (b * o).floor() as i64).collect())
        .collect();
    let low = bases.iter().flatten().copied().min().unwrap_or(0);
    let high = bases.iter().flatten().copied().max().unwrap_or(0) + 1;
    let extra = (high - low) as usize;
    let plans: Vec<Plan> = slopes
        .iter()
        .zip(&bases)
        .map(|(b, base)| {
            let mut plan = Plan {
                offset: [Vec::new(), Vec::new()],
                weight: [Vec::new(), Vec::new()],
            };
            for (r, &bs) in base.iter().enumerate() {
                let frac = (b * offs[r] - bs as f64) as f32;
                plan.offset[0].push((bs - low) as usize);
                plan.offset[1].push((bs + 1 - low) as usize);
                plan.weight[0].push(1.0 - frac);
                plan.weight[1].push(frac);
            }
            plan
        })
        .collect();

    let padded = width + extra;
    let mut pad = vec![0.0_f32; rows * padded]; // fenêtre élargie : pad[r][j] = gx[r][(j + low) mod width]
    let mut acc = vec![0.0_f32; CHUNK];
    let mut peak = vec![0.0_f32; width];
    let mut best = vec![0_u8; width];
    let direction = |px: f64, py: f64, deg: f64| -> Direction {
        (
            ((px + 0.5) / width as f64 * 360.0 - 180.0 + azimuth).rem_euclid(360.0),
            90.0 - (py + 0.5) * deg,
        )
    };

    let left_len = usize::try_from(-low).ok().filter(|&l| l <= width);
    let right_len = left_len.map(|l| padded - l - width).filter(|&r| r <= width);
    let mut top = 0;
    while top + rows <= total_rows {
        let win = &gx[top * width..(top + rows) * width];
        if let (Some(l), Some(r)) = (left_len, right_len) {
            for (p, g) in pad.chunks_exact_mut(padded).zip(win.chunks_exact(width)) {
                p[..l].copy_from_slice(&g[width - l..]);
                p[l..l + width].copy_from_slice(g);
                p[l + width..].copy_from_slice(&g[..r]);
            }
        } else {
            for (p, g) in pad.chunks_exact_mut(padded).zip(win.chunks_exact(width)) {
                for (j, v) in p.iter_mut().enumerate() {
                    *v = g[(j as i64 + low).rem_euclid(width as i64) as usize];
                }
            }
        }
        // Pour chaque pente : somme pondérée des lignes décalées (einsum de Python), valeur absolue, premier maximum.
        peak.fill(f32::NEG_INFINITY);
        best.fill(0);
        let mut x0 = 0;
        while x0 < width {
            let len = CHUNK.min(width - x0);
            for (k, plan) in plans.iter().enumerate() {
                let acc = &mut acc[..len];
                acc.fill(0.0);
                for kk in 0..2 {
                    for r in 0..rows {
                        let start = r * padded + x0 + plan.offset[kk][r];
                        let source = &pad[start..start + len];
                        let w = plan.weight[kk][r];
                        for (a, &s) in acc.iter_mut().zip(source) {
                            *a += w * s;
                        }
                    }
                }
                let peak = &mut peak[x0..x0 + len];
                let best = &mut best[x0..x0 + len];
                for ((p, b), &a) in peak.iter_mut().zip(best.iter_mut()).zip(acc.iter()) {
                    let v = a.abs();
                    let plus_grand = v > *p;
                    *p = if plus_grand { v } else { *p };
                    *b = if plus_grand { k as u8 } else { *b };
                }
            }
            x0 += CHUNK;
        }

        let thr = (5.0 * rows as f64).max(4.0 * median_f32(&peak) as f64);
        let yc = (row0 + top) as f64 + (rows as f64 - 1.0) / 2.0;
        let half = rows as f64 / 2.0;
        // Maxima locaux sur ±4 colonnes (circulaire), au-dessus du seuil, de pente dans la plage cherchée.
        let mut xs = Vec::new();
        let mut xs_slopes = Vec::new();
        let mut gardes = |x: usize, max_voisin: f32| {
            let slope = slopes[best[x] as usize];
            if peak[x] >= max_voisin && f64::from(peak[x]) > thr && slope.abs() <= MAX_SLOPE {
                xs.push(x);
                xs_slopes.push(slope);
            }
        };
        let bord = |xs_range: std::ops::Range<usize>, gardes: &mut dyn FnMut(usize, f32)| {
            for x in xs_range {
                let mut max_voisin = f32::NEG_INFINITY;
                for d in -4_i64..=4 {
                    max_voisin =
                        max_voisin.max(peak[(x as i64 - d).rem_euclid(width as i64) as usize]);
                }
                gardes(x, max_voisin);
            }
        };
        if width <= 8 {
            bord(0..width, &mut gardes);
        } else {
            bord(0..4, &mut gardes);
            for x in 4..width - 4 {
                let mut max_voisin = f32::NEG_INFINITY;
                for &v in &peak[x - 4..=x + 4] {
                    max_voisin = max_voisin.max(v);
                }
                gardes(x, max_voisin);
            }
            bord(width - 4..width, &mut gardes);
        }
        if !xs.is_empty() {
            for (xc, b, ok) in refine(win, width, &xs, &xs_slopes, &offs) {
                if ok {
                    out.push(Segment {
                        bottom: direction(xc + b * half, yc + half, deg),
                        top: direction(xc - b * half, yc - half, deg),
                    });
                }
            }
        }
        top += rows / 2;
    }
    out
}

/// Position et pente précises des arêtes détectées aux colonnes `xs` avec les pentes approchées `slopes` : centre du
/// gradient sur chaque ligne (autour de la droite approchée), puis droite des moindres carrés. Port de `_refine` de
/// `py/core/autotilt.py`, arête par arête (numpy les traite toutes d'un coup, avec les mêmes opérations).
/// Rend `(x au milieu de la bande, pente, ok)` ; `ok` faux si l'arête n'est pas rectiligne ou pas continue sur toute
/// la bande.
fn refine(
    win: &[f32],
    width: usize,
    xs: &[usize],
    slopes: &[f64],
    offs: &[f64],
) -> Vec<(f64, f64, bool)> {
    const REACH: i64 = 5;
    const SPAN: usize = (2 * REACH + 1) as usize;
    let rows = offs.len();
    let mut res_out = Vec::with_capacity(xs.len());
    let mut cols = vec![[0_i64; SPAN]; rows];
    let mut wts = vec![[0.0_f32; SPAN]; rows];
    let mut total = vec![0.0_f32; rows];
    let mut strong = vec![false; rows];
    let mut centre = vec![0.0_f64; rows];
    let mut m = vec![0.0_f64; rows];
    let mut tmp = vec![0.0_f64; rows];
    let mut tmp2 = vec![0.0_f64; rows];
    let mut around = Vec::with_capacity(rows * SPAN);
    let mut residual = vec![0.0_f64; rows];
    for (&x, &slope) in xs.iter().zip(slopes) {
        let (mut a, mut b) = (x as f64, slope);
        let mut ok = true;
        let mut count = 1.0;
        for _ in 0..3 {
            // Recentrée sur la droite trouvée : moins d'effet de la grille des pixels.
            around.clear();
            for line in 0..rows {
                let c0 = (a + b * offs[line]).round_ties_even() as i64;
                for (j, col) in cols[line].iter_mut().enumerate() {
                    *col = c0 + j as i64 - REACH;
                    around.push(win[line * width + col.rem_euclid(width as i64) as usize]);
                }
            }
            let sign: f32 = if pairwise_f32(&around) >= 0.0 {
                1.0
            } else {
                -1.0
            };
            for line in 0..rows {
                for (j, w) in wts[line].iter_mut().enumerate() {
                    *w = (sign * around[line * SPAN + j]).max(0.0);
                }
                total[line] = pairwise_f32(&wts[line]);
            }
            let any = total.iter().any(|&t| t > 0.0);
            let limit = 0.3_f32 * median_f32(&total);
            for line in 0..rows {
                strong[line] = if any {
                    total[line] > limit
                } else {
                    total[line] > 0.0
                };
            }
            let n_strong = strong.iter().filter(|&&s| s).count();
            ok &= n_strong as f64 / rows as f64 >= 0.8; // sinon arête interrompue
            if !ok {
                break;
            }
            for line in 0..rows {
                let mut produits = [0.0_f64; SPAN];
                for (p, (&w, &c)) in produits.iter_mut().zip(wts[line].iter().zip(&cols[line])) {
                    *p = f64::from(w) * c as f64;
                }
                let div = if strong[line] {
                    f64::from(total[line])
                } else {
                    1.0
                };
                centre[line] = pairwise_f64(&produits) / div;
                m[line] = if strong[line] { 1.0 } else { 0.0 };
            }
            // Droite des moindres carrés sur les lignes nettes (m), écrite directement.
            count = pairwise_f64(&m).max(1.0);
            for line in 0..rows {
                tmp[line] = m[line] * offs[line];
            }
            let om = pairwise_f64(&tmp) / count;
            for line in 0..rows {
                tmp[line] = m[line] * centre[line];
            }
            let cm = pairwise_f64(&tmp) / count;
            for line in 0..rows {
                tmp2[line] = (offs[line] - om) * m[line]; // do
                tmp[line] = tmp2[line] * tmp2[line];
            }
            let den = pairwise_f64(&tmp);
            for line in 0..rows {
                tmp[line] = tmp2[line] * (centre[line] - cm);
            }
            let numerator = pairwise_f64(&tmp);
            b = numerator / if den > 0.0 { den } else { 1.0 };
            a = cm - b * om;
        }
        if !ok {
            res_out.push((a, b, false));
            continue;
        }
        // Résidus de la droite finale sur les lignes nettes : pas rectiligne si l'écart-type dépasse 0,4 pixel.
        for line in 0..rows {
            residual[line] = centre[line] - (a + b * offs[line]);
            tmp[line] = m[line] * residual[line];
        }
        let mean = pairwise_f64(&tmp) / count;
        for line in 0..rows {
            let d = residual[line] - mean;
            tmp[line] = m[line] * (d * d);
        }
        ok &= (pairwise_f64(&tmp) / count).sqrt() <= 0.4;
        res_out.push((a, b, ok));
    }
    res_out
}

// ---------------------------------------------------------------------------------------------------------------
// fit
// ---------------------------------------------------------------------------------------------------------------

/// Vecteur unitaire (est, nord, haut) d'une direction : `calibration.vector`.
fn vector(yaw: f64, elev: f64) -> [f64; 3] {
    let (y, e) = (yaw.to_radians(), elev.to_radians());
    [y.sin() * e.cos(), y.cos() * e.cos(), e.sin()]
}

fn cross(a: [f64; 3], b: [f64; 3]) -> [f64; 3] {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}

fn dot(a: [f64; 3], b: [f64; 3]) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

fn unit(v: [f64; 3]) -> [f64; 3] {
    let n = dot(v, v).sqrt();
    [v[0] / n, v[1] / n, v[2] / n]
}

/// Positions (degrés, médiane) des arêtes distinctes : azimuts de pied triés sur le cercle, regroupés en grappes de
/// largeur au plus `EDGE_MERGE`. Port de `_clusters` de `py/core/autotilt.py`.
fn clusters(yaws: &[f64]) -> Vec<f64> {
    let mut az: Vec<f64> = yaws
        .iter()
        .map(|a| {
            let m = a.rem_euclid(360.0);
            if m >= 360.0 { 0.0 } else { m }
        })
        .collect();
    az.sort_by(|a, b| a.total_cmp(b));
    let n = az.len();
    if n == 0 {
        return Vec::new();
    }
    // Coupe au plus grand vide (le premier en cas d'égalité, comme `max` de Python).
    let mut cut = 0;
    let mut cut_key = f64::NEG_INFINITY;
    for i in 0..n {
        let key = if i + 1 < n {
            az[i + 1] - az[i]
        } else {
            az[0] + 360.0 - az[i]
        };
        if key > cut_key {
            cut_key = key;
            cut = i;
        }
    }
    let mut rotated: Vec<f64> = az[cut + 1..].to_vec();
    rotated.extend(az[..=cut].iter().map(|a| a + 360.0));
    let mut groups: Vec<Vec<f64>> = vec![vec![rotated[0]]];
    for &a in &rotated[1..] {
        if a - groups.last().unwrap()[0] <= EDGE_MERGE {
            groups.last_mut().unwrap().push(a);
        } else {
            groups.push(vec![a]);
        }
    }
    groups.iter().map(|g| g[g.len() / 2]).collect()
}

/// Plus grand secteur d'azimut (degrés) sans arête, sur le cercle ; 360 pour une seule arête. Port de `_gap`.
fn gap(positions: &[f64]) -> f64 {
    if positions.len() < 2 {
        return 360.0;
    }
    let mut best = f64::NEG_INFINITY;
    for (i, &a) in positions.iter().enumerate() {
        let b = if i + 1 < positions.len() {
            positions[i + 1]
        } else {
            positions[0] + 360.0
        };
        best = best.max(b - a);
    }
    best
}

/// Verticale vraie trouvée, avec ses indicateurs de qualité (`dict` rendu par `autotilt.fit`).
#[derive(Clone, Debug, PartialEq)]
pub struct Vertical {
    /// Verticale vraie vue de la caméra [est, nord, haut].
    pub up: [f64; 3],
    /// Inclinaison (degrés).
    pub tilt: f64,
    /// Cap vers lequel la caméra penche (degrés).
    pub toward: f64,
    /// Dispersion des segments retenus (degrés).
    pub residual: f64,
    /// Segments retenus.
    pub count: usize,
    /// Incertitude (degrés).
    pub sigma: f64,
    /// Arêtes distinctes (regroupées à `EDGE_MERGE` près).
    pub edges: usize,
    /// Plus grand secteur d'azimut sans arête (degrés).
    pub gap: f64,
    pub sigma_pitch: Option<f64>,
    pub sigma_roll: Option<f64>,
    pub fragile: bool,
    pub fragile_reason: Option<&'static str>,
}

/// Seuils de [`fit`] (`min_segments`, `max_sigma`, `max_tilt` de Python ; `heading` : cap de la photo).
#[derive(Clone, Copy, Debug)]
pub struct FitLimits {
    pub heading: Option<f64>,
    pub min_segments: usize,
    pub max_sigma: f64,
    pub max_tilt: f64,
}

impl FitLimits {
    /// Seuils par défaut de `autotilt.fit` avec le cap de la photo.
    pub fn standard(heading: f64) -> Self {
        Self {
            heading: Some(heading),
            min_segments: MIN_SEGMENTS,
            max_sigma: MAX_SIGMA,
            max_tilt: MAX_TILT,
        }
    }
}

/// Verticale vraie d'après des segments, avec rejet itératif des segments qui s'en écartent. Port de `fit` de
/// `py/core/autotilt.py` ; `None` si les segments sont trop peu nombreux ou mal répartis.
pub fn fit(pairs: &[Segment], limits: &FitLimits) -> Option<Vertical> {
    let mut normals: Vec<[f64; 3]> = Vec::new();
    let mut yaws: Vec<f64> = Vec::new();
    for s in pairs {
        let n = cross(vector(s.bottom.0, s.bottom.1), vector(s.top.0, s.top.1));
        let norm = dot(n, n).sqrt();
        if norm > 0.0 {
            normals.push([n[0] / norm, n[1] / norm, n[2] / norm]);
            yaws.push(s.bottom.0);
        }
    }
    let mut keep: Vec<usize> = (0..normals.len()).collect();
    let mut up = [0.0, 0.0, 1.0];
    let (mut a11, mut a12, mut a22) = (0.0, 0.0, 0.0);
    let mut sigma = 0.0;
    for it in 0..8 {
        if keep.len() < 3 {
            return None;
        }
        (a11, a12, a22) = (0.0, 0.0, 0.0);
        let (mut r1, mut r2) = (0.0, 0.0);
        for &i in &keep {
            let [nx, ny, nz] = normals[i];
            a11 += nx * nx;
            a12 += nx * ny;
            a22 += ny * ny;
            r1 -= nx * nz;
            r2 -= ny * nz;
        }
        let det = a11 * a22 - a12 * a12;
        if det <= 0.0 {
            return None;
        }
        let (a, b) = ((a22 * r1 - a12 * r2) / det, (a11 * r2 - a12 * r1) / det);
        up = unit([a, b, 1.0]);
        let res: Vec<f64> = normals.iter().map(|&n| dot(n, up)).collect();
        let mut kept: Vec<f64> = keep.iter().map(|&i| res[i].abs()).collect();
        kept.sort_by(|a, b| a.total_cmp(b));
        sigma = (1.4826 * kept[kept.len() / 2]).max(floor_rad());
        let new: Vec<usize> = (0..normals.len())
            .filter(|&i| res[i].abs() < 3.0 * sigma)
            .collect();
        if new == keep || it == 7 {
            break;
        }
        keep = new;
    }
    if keep.len() < limits.min_segments {
        return None;
    }
    // Incertitude : écart-type des segments sur l'information apportée, dans la direction la moins contrainte.
    // Une arête donne un segment par bande qu'elle traverse : on compte les arêtes distinctes (cap à EDGE_BIN° près).
    let lam = (a11 + a22) / 2.0 - (((a11 - a22) / 2.0).powi(2) + a12 * a12).sqrt();
    let mut bins: Vec<i64> = keep
        .iter()
        .map(|&i| (yaws[i] / EDGE_BIN).round_ties_even() as i64)
        .collect();
    bins.sort_unstable();
    bins.dedup();
    let edges = bins.len();
    let base_sigma_deg = (sigma / lam.max(1e-12).sqrt()).to_degrees();
    let sigma_deg = base_sigma_deg * (keep.len() as f64 / edges.max(1) as f64).sqrt();
    if sigma_deg > limits.max_sigma {
        return None;
    }
    let scale = sigma_deg / base_sigma_deg.max(1e-12); // √(segments/arêtes)
    let (mut sigma_pitch, mut sigma_roll) = (None, None);
    if let Some(heading) = limits.heading {
        let det = a11 * a22 - a12 * a12;
        let inv = (a22 / det, -a12 / det, a11 / det); // A⁻¹ : (xx, xy, yy)
        let h = heading.to_radians();
        let axis = |ux: f64, uy: f64| {
            (sigma
                * scale
                * (inv.0 * ux * ux + 2.0 * inv.1 * ux * uy + inv.2 * uy * uy)
                    .max(0.0)
                    .sqrt())
            .to_degrees()
        };
        sigma_pitch = Some(axis(h.sin(), h.cos()));
        sigma_roll = Some(axis(h.cos(), -h.sin()));
    }
    let positions = clusters(&keep.iter().map(|&i| yaws[i]).collect::<Vec<_>>());
    let edge_count = positions.len();
    let largest_gap = gap(&positions);
    let reason = if largest_gap > FRAGILE_GAP {
        Some("verticales d'un seul côté")
    } else if edge_count < FRAGILE_EDGES {
        Some("peu d'arêtes distinctes")
    } else if let (Some(p), Some(r)) = (sigma_pitch, sigma_roll) {
        if p.max(r) > FRAGILE_SIGMA {
            Some(if p >= r {
                "incertitude élevée sur le tangage"
            } else {
                "incertitude élevée sur le roulis"
            })
        } else {
            None
        }
    } else {
        None
    };
    let tilt = up[2].min(1.0).acos().to_degrees();
    if tilt > limits.max_tilt {
        return None;
    }
    Some(Vertical {
        up,
        tilt,
        toward: up[0].atan2(up[1]).to_degrees().rem_euclid(360.0),
        residual: sigma.to_degrees(),
        count: keep.len(),
        sigma: sigma_deg,
        edges: edge_count,
        gap: largest_gap,
        sigma_pitch,
        sigma_roll,
        fragile: reason.is_some(),
        fragile_reason: reason,
    })
}

// ---------------------------------------------------------------------------------------------------------------
// estimate (logique de web_tilt.py)
// ---------------------------------------------------------------------------------------------------------------

/// Résultat de [`estimate_band`] : `web_tilt.estimate` sans le décodage.
#[derive(Clone, Debug, PartialEq)]
pub enum Estimation {
    /// Verticales acceptées (le `dict` de `fit`).
    Found(Vertical),
    /// Échec : raison, et verticales « lâches » (`loose`) si elles passent à `LOOSE_SIGMA` près.
    Failed {
        reason: &'static str,
        loose: Option<Vertical>,
    },
}

/// Comme `autotilt.estimate`, mais un échec donne sa raison, avec `loose` si les verticales passent à `LOOSE_SIGMA`
/// près (vue du dessus seulement). Port de `estimate` de `py/web_tilt.py`, sur la bande déjà décodée.
pub fn estimate_band(
    band: &[f32],
    row0: usize,
    height: usize,
    width: usize,
    azimuth: f64,
) -> Estimation {
    if width == 0 || height == 0 || band.is_empty() || !band.len().is_multiple_of(width) {
        return Estimation::Failed {
            reason: "photo HD illisible",
            loose: None,
        };
    }
    let pairs = segments(band, row0, height, width, azimuth);
    estimate_pairs(&pairs, azimuth)
}

/// `autotilt.estimate` de Python sur la bande déjà décodée : texte JSON du `dict` de `fit` (seuils standard), ou
/// `null` si les verticales sont refusées.
pub fn estimate_standard_json(
    band: &[f32],
    row0: usize,
    height: usize,
    width: usize,
    azimuth: f64,
) -> String {
    if width == 0 || height == 0 || band.is_empty() || !band.len().is_multiple_of(width) {
        return "null".to_string();
    }
    let pairs = segments(band, row0, height, width, azimuth);
    fit(&pairs, &FitLimits::standard(azimuth)).map_or_else(|| "null".to_string(), |v| v.json_full())
}

/// Fin de [`estimate_band`] : de la liste de segments au résultat (seuils élargis puis tri des refus).
pub fn estimate_pairs(pairs: &[Segment], azimuth: f64) -> Estimation {
    let limits = FitLimits {
        heading: Some(azimuth),
        min_segments: 3,
        max_sigma: f64::INFINITY,
        max_tilt: 90.0,
    };
    let Some(loose) = fit(pairs, &limits) else {
        return Estimation::Failed {
            reason: FEW_EDGES,
            loose: None,
        };
    };
    // Dans l'ordre des refus de `autotilt.fit` ; arêtes trop peu nombreuses ou trop imprécises : même texte
    // pour l'utilisateur.
    if loose.count >= MIN_SEGMENTS && loose.sigma <= MAX_SIGMA {
        if loose.tilt <= MAX_TILT {
            return Estimation::Found(loose);
        }
        return Estimation::Failed {
            reason: "inclinaison trouvée trop forte",
            loose: None,
        };
    }
    if loose.count >= MIN_SEGMENTS && loose.sigma <= LOOSE_SIGMA && loose.tilt <= MAX_TILT {
        return Estimation::Failed {
            reason: FEW_EDGES,
            loose: Some(loose),
        };
    }
    Estimation::Failed {
        reason: FEW_EDGES,
        loose: None,
    }
}

// ---------------------------------------------------------------------------------------------------------------
// JSON (mêmes clés que web_worker.call)
// ---------------------------------------------------------------------------------------------------------------

fn json_number(v: f64) -> String {
    if v.is_finite() {
        format!("{v}")
    } else {
        "null".to_string()
    }
}

fn json_option(v: Option<f64>) -> String {
    v.map_or_else(|| "null".to_string(), json_number)
}

fn json_text(v: Option<&str>) -> String {
    // Les textes sont des constantes du module : ni guillemet ni barre oblique inverse à échapper.
    v.map_or_else(|| "null".to_string(), |t| format!("\"{t}\""))
}

impl Vertical {
    /// Clés de qualité (`QUALITY` de Python) : edges, gap, sigma_pitch, sigma_roll, fragile, fragile_reason.
    fn json_quality(&self) -> String {
        format!(
            "\"edges\":{},\"gap\":{},\"sigma_pitch\":{},\"sigma_roll\":{},\"fragile\":{},\"fragile_reason\":{}",
            self.edges,
            json_number(self.gap),
            json_option(self.sigma_pitch),
            json_option(self.sigma_roll),
            self.fragile,
            json_text(self.fragile_reason)
        )
    }

    fn json_up(&self) -> String {
        format!(
            "[{},{},{}]",
            json_number(self.up[0]),
            json_number(self.up[1]),
            json_number(self.up[2])
        )
    }

    /// Le `dict` complet de `autotilt.fit`.
    fn json_full(&self) -> String {
        format!(
            "{{\"up\":{},\"tilt\":{},\"toward\":{},\"residual\":{},\"partial\":false,\"count\":{},\"sigma\":{},\"auto\":true,{}}}",
            self.json_up(),
            json_number(self.tilt),
            json_number(self.toward),
            json_number(self.residual),
            self.count,
            json_number(self.sigma),
            self.json_quality()
        )
    }

    /// Le `dict` de `loose` (`up`, `sigma`, `count` et les clés de qualité).
    fn json_loose(&self) -> String {
        format!(
            "{{\"up\":{},\"count\":{},\"sigma\":{},{}}}",
            self.json_up(),
            self.count,
            json_number(self.sigma),
            self.json_quality()
        )
    }
}

impl Estimation {
    /// Texte JSON identique à celui de `web_worker.call(« web_tilt », « estimate », …)`.
    pub fn to_json(&self) -> String {
        match self {
            Estimation::Found(v) => v.json_full(),
            Estimation::Failed {
                reason,
                loose: None,
            } => format!("{{\"reason\":{}}}", json_text(Some(reason))),
            Estimation::Failed {
                reason,
                loose: Some(v),
            } => {
                format!(
                    "{{\"reason\":{},\"loose\":{}}}",
                    json_text(Some(reason)),
                    v.json_loose()
                )
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn clusters_doublons_azimut() {
        assert_eq!(clusters(&[0.0, 0.0, 1.0]).len(), 1);
        assert_eq!(clusters(&[45.0, 45.0]).len(), 1);
        assert_eq!(clusters(&[359.5, 0.0, 0.0, 0.5]).len(), 1);
        let c = clusters(&[10.0, 10.0, 200.0]);
        assert_eq!(c.len(), 2);
        assert!((gap(&c) - 190.0).abs() < 1e-9);
        assert_eq!(clusters(&[-1e-17, 0.0, 200.0]).len(), 2);
    }

    #[test]
    fn fit_garde_keep_synchronise_huitieme_iteration() {
        fn res_of(d: f64) -> f64 {
            let n = cross(vector(0.0, 5.0), vector(d, 25.0));
            n[2].abs() / dot(n, n).sqrt()
        }
        fn d_for_res(target: f64) -> f64 {
            let (mut lo, mut hi) = (0.0, 20.0);
            for _ in 0..60 {
                let mid = 0.5 * (lo + hi);
                if res_of(mid) < target {
                    lo = mid;
                } else {
                    hi = mid;
                }
            }
            0.5 * (lo + hi)
        }
        let mut cur: Vec<Segment> = Vec::new();
        for i in 0..24 {
            let az = (i % 2) as f64 * 90.0 + i as f64 * 3.7;
            let d = 0.02 + 0.02 * i as f64;
            cur.push(Segment {
                bottom: (az, 5.0),
                top: (az + d, 25.0),
            });
            cur.push(Segment {
                bottom: (az + 180.0, 5.0),
                top: (az + 180.0 + d, 25.0),
            });
        }
        let batch4 = |d: f64, off: f64| -> Vec<Segment> {
            (0..4)
                .map(|q| {
                    let az = q as f64 * 90.0 + off;
                    Segment {
                        bottom: (az, 5.0),
                        top: (az + d, 25.0),
                    }
                })
                .collect()
        };
        let mut test = cur.clone();
        let mut cuts = Vec::new();
        for _ in 0..9 {
            let mut rs: Vec<f64> = test
                .iter()
                .map(|s| res_of((s.top.0 - s.bottom.0).abs()))
                .collect();
            rs.sort_by(|a, b| a.total_cmp(b));
            let sig = (1.4826 * rs[rs.len() / 2]).max(floor_rad());
            cuts.push(3.0 * sig);
            test.extend(batch4(10.0, 0.0));
        }
        let mut pairs = cur;
        for s in 1..9 {
            let r_target = if s < 8 {
                0.5 * (cuts[s] + cuts[s + 1])
            } else {
                cuts[8] * 1.15
            };
            pairs.extend(batch4(d_for_res(r_target), 15.0 + s as f64 * 7.0));
        }
        let limits = FitLimits {
            heading: Some(0.0),
            min_segments: MIN_SEGMENTS,
            max_sigma: 5.0,
            max_tilt: MAX_TILT,
        };
        let got = fit(&pairs, &limits).unwrap();
        assert_eq!(got.count, 52);
        let yaws_52: Vec<f64> = pairs[..52].iter().map(|s| s.bottom.0).collect();
        assert_eq!(got.edges, clusters(&yaws_52).len());
    }

    #[test]
    fn median_f32_impair_et_pair() {
        assert_eq!(median_f32(&[5.0, 1.0, 3.0]), 3.0);
        assert_eq!(median_f32(&[10.0, 2.0, 8.0, 4.0]), 6.0);
        assert_eq!(median_f32(&[7.0]), 7.0);
    }
}
