// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Cache LRU borné sur une Map ES (l'ordre d'insertion d'une Map suit l'ordre de récence).

/** Range value sous key dans map en rafraîchissant sa position et en évinçant les plus anciennes au-delà de max. */
export function lruSet(map, key, value, max) {
  map.delete(key);
  map.set(key, value);
  while (map.size > max) map.delete(map.keys().next().value);
  return value;
}

/** Lit key dans map en rafraîchissant sa position (undefined si absent). */
export function lruGet(map, key) {
  if (!map.has(key)) return undefined;
  const value = map.get(key);
  map.delete(key);
  map.set(key, value);
  return value;
}
