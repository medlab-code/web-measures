// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Bus d'événements DOM (EventTarget) et hub de contexte partagé : découple le câblage circulaire
// entre les modules de la page (src/app.js) sans recourir à des dizaines d'accesseurs différés.

let target = new EventTarget();

/** Bus d'événements transversaux fondé sur EventTarget. */
const Bus = {
  /** Abonne `fn(detail, event)` à l'événement `type` ; retourne la fonction de désabonnement. */
  on(type, fn, options) {
    const listener = (event) => fn(event.detail, event);
    target.addEventListener(type, listener, options);
    return () => target.removeEventListener(type, listener, options);
  },
  /** Abonne `fn(detail, event)` pour un seul déclenchement. */
  once(type, fn) {
    return this.on(type, fn, { once: true });
  },
  /** Émet l'événement `type` avec la charge `detail`. */
  emit(type, detail) {
    target.dispatchEvent(new CustomEvent(type, { detail }));
  },
  notice(text, options) { this.emit("notice", { text, options }); },
  status(text, kind, options) { this.emit("status", { text, kind, options }); },
  refresh(state) { this.emit("refresh", state); },
  /** Réinitialise le bus (utile pour les tests). */
  reset() {
    target = new EventTarget();
  },
};

/**
 * Crée un hub de contexte vivant partagé entre les modules :
 * - `hub.provide(exports)` enregistre les symboles d'un module sur le hub et les retourne ;
 * - `hub.extend(overrides)` crée une vue dérivée qui délègue par prototype au hub vivant et
 *   préserve les accesseurs (`get`) sans les évaluer prématurément.
 */
function createHub(initial = {}) {
  const hub = {
    ...initial,
    bus: Bus,
    provide(exports) {
      if (exports) Object.assign(hub, exports);
      return exports;
    },
    extend(overrides) {
      return Object.defineProperties(Object.create(hub), Object.getOwnPropertyDescriptors(overrides));
    },
  };
  return hub;
}

export { Bus, createHub };
