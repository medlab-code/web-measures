// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
/**
 * Bande de gris décodée (voir `mesures_core::decode`) : pixels float32 ligne par ligne, première ligne `row0` de
 * l'image réduite de hauteur `h` et de largeur `w`.
 */
export class Bande {
    static __wrap(ptr) {
        const obj = Object.create(Bande.prototype);
        obj.__wbg_ptr = ptr;
        BandeFinalization.register(obj, obj.__wbg_ptr, obj);
        return obj;
    }
    __destroy_into_raw() {
        const ptr = this.__wbg_ptr;
        this.__wbg_ptr = 0;
        BandeFinalization.unregister(this);
        return ptr;
    }
    free() {
        const ptr = this.__destroy_into_raw();
        wasm.__wbg_bande_free(ptr, 0);
    }
    /**
     * Pixels de la bande (copie dans un `Float32Array`).
     * @returns {Float32Array}
     */
    get data() {
        const ret = wasm.bande_data(this.__wbg_ptr);
        var v1 = getArrayF32FromWasm0(ret[0], ret[1]).slice();
        wasm.__wbindgen_free(ret[0], ret[1] * 4, 4);
        return v1;
    }
    /**
     * Hauteur de l'image réduite entière.
     * @returns {number}
     */
    get h() {
        const ret = wasm.bande_h(this.__wbg_ptr);
        return ret >>> 0;
    }
    /**
     * Première ligne de la bande dans l'image réduite.
     * @returns {number}
     */
    get row0() {
        const ret = wasm.bande_row0(this.__wbg_ptr);
        return ret >>> 0;
    }
    /**
     * Largeur de l'image réduite (et de la bande).
     * @returns {number}
     */
    get w() {
        const ret = wasm.bande_w(this.__wbg_ptr);
        return ret >>> 0;
    }
}
if (Symbol.dispose) Bande.prototype[Symbol.dispose] = Bande.prototype.free;

/**
 * `core.autotilt.estimate` de Python (fonction distante de `py/web_host.py`) : décodage puis `fit` aux seuils
 * standard, texte JSON du résultat (`null` si la photo est illisible ou les verticales refusées).
 * @param {Uint8Array | number[]} data
 * @param {number} azimuth
 * @returns {string}
 */
export function autotilt_estimate(data, azimuth) {
    let deferred3_0;
    let deferred3_1;
    try {
        const val2 = +azimuth;
        const ptr0 = passArray8ToWasm0(data, wasm.__wbindgen_malloc);
        const len0 = WASM_VECTOR_LEN;
        const ret = wasm.autotilt_estimate(ptr0, len0, val2);
        deferred3_0 = ret[0];
        deferred3_1 = ret[1];
        return getStringFromWasm0(ret[0], ret[1]);
    } finally {
        wasm.__wbindgen_free(deferred3_0, deferred3_1, 1);
    }
}

/**
 * Capture HD de la vue (voir `mesures_core::capture`) : pixels RGBA 1920 × 1080 prêts pour `ImageData` (`undefined`
 * si la photo est illisible). `up` : verticale vraie (3 nombres) ou absente ; `photo_hfov` : champ de la photo
 * classique ou absent.
 * @param {Uint8Array | number[]} data
 * @param {number} azimuth
 * @param {boolean} is360
 * @param {number} heading
 * @param {number} pitch
 * @param {number} vfov
 * @param {number | null} [photo_hfov]
 * @param {Float64Array | number[] | null} [up]
 * @returns {Uint8Array | undefined}
 */
export function capture(data, azimuth, is360, heading, pitch, vfov, photo_hfov, up) {
    const val3 = +azimuth;
    const val4 = +is360;
    const val5 = +heading;
    const val6 = +pitch;
    const val7 = +vfov;
    const val8 = +(isLikeNone(photo_hfov) ? 0 : photo_hfov);
    let ptr0, len0, ptr1, len1;
    try {
        ptr0 = passArray8ToWasm0(data, wasm.__wbindgen_malloc);
        len0 = WASM_VECTOR_LEN;
        ptr1 = isLikeNone(up) ? 0 : passArrayF64ToWasm0(up, wasm.__wbindgen_malloc);
        len1 = WASM_VECTOR_LEN;
    } catch (e) {
        if (ptr1) { wasm.__wbindgen_free(ptr1, len1 * 8, 8); }
        if (ptr0) { wasm.__wbindgen_free(ptr0, len0 * 1, 1); }
        throw e;
    }
    const ret = wasm.capture(ptr0, len0, val3, val4, val5, val6, val7, !isLikeNone(photo_hfov), val8, ptr1, len1);
    let v9;
    if (ret[0] !== 0) {
        v9 = getArrayU8FromWasm0(ret[0], ret[1]).slice();
        wasm.__wbindgen_free(ret[0], ret[1] * 1, 1);
    }
    return v9;
}

/**
 * Décode un JPEG en bande de gris (`undefined` si illisible ou non équirectangulaire).
 * @param {Uint8Array | number[]} data
 * @param {number} width
 * @param {number} elev_min
 * @param {number} elev_max
 * @returns {Bande | undefined}
 */
export function decode_band(data, width, elev_min, elev_max) {
    const val2 = +width;
    const val3 = +elev_min;
    const val4 = +elev_max;
    const ptr0 = passArray8ToWasm0(data, wasm.__wbindgen_malloc);
    const len0 = WASM_VECTOR_LEN;
    const ret = wasm.decode_band(ptr0, len0, val2, val3, val4);
    return ret === 0 ? undefined : Bande.__wrap(ret);
}

/**
 * Inclinaison automatique sur une bande déjà décodée : texte JSON de `Estimation::to_json`.
 * @param {Float32Array | number[]} band
 * @param {number} row0
 * @param {number} height
 * @param {number} width
 * @param {number} azimuth
 * @returns {string}
 */
export function estimate_band(band, row0, height, width, azimuth) {
    let deferred6_0;
    let deferred6_1;
    try {
        const val2 = +row0;
        const val3 = +height;
        const val4 = +width;
        const val5 = +azimuth;
        const ptr0 = passArrayF32ToWasm0(band, wasm.__wbindgen_malloc);
        const len0 = WASM_VECTOR_LEN;
        const ret = wasm.estimate_band(ptr0, len0, val2, val3, val4, val5);
        deferred6_0 = ret[0];
        deferred6_1 = ret[1];
        return getStringFromWasm0(ret[0], ret[1]);
    } finally {
        wasm.__wbindgen_free(deferred6_0, deferred6_1, 1);
    }
}

/**
 * Version du cœur de calcul.
 * @returns {string}
 */
export function version() {
    let deferred1_0;
    let deferred1_1;
    try {
        const ret = wasm.version();
        deferred1_0 = ret[0];
        deferred1_1 = ret[1];
        return getStringFromWasm0(ret[0], ret[1]);
    } finally {
        wasm.__wbindgen_free(deferred1_0, deferred1_1, 1);
    }
}

/**
 * `web_tilt.estimate` de Python (fonction distante de `py/web_host.py`) : décodage de la photo HD puis inclinaison
 * automatique, texte JSON (`{"reason":"photo HD illisible"}` si la photo est illisible).
 * @param {Uint8Array | number[]} data
 * @param {number} azimuth
 * @returns {string}
 */
export function web_tilt_estimate(data, azimuth) {
    let deferred3_0;
    let deferred3_1;
    try {
        const val2 = +azimuth;
        const ptr0 = passArray8ToWasm0(data, wasm.__wbindgen_malloc);
        const len0 = WASM_VECTOR_LEN;
        const ret = wasm.web_tilt_estimate(ptr0, len0, val2);
        deferred3_0 = ret[0];
        deferred3_1 = ret[1];
        return getStringFromWasm0(ret[0], ret[1]);
    } finally {
        wasm.__wbindgen_free(deferred3_0, deferred3_1, 1);
    }
}
function __wbg_get_imports() {
    const import0 = {
        __proto__: null,
        __wbg___wbindgen_throw_4c88d8bf264fd984: function(arg0, arg1) {
            throw new Error(getStringFromWasm0(arg0, arg1));
        },
        __wbindgen_init_externref_table: function() {
            const table = wasm.__wbindgen_externrefs;
            table.set(0, undefined);
            table.set(1024, undefined);
            table.set(1025, null);
            table.set(1026, true);
            table.set(1027, false);
        },
    };
    return {
        __proto__: null,
        "./mesures_wasm_bg.js": import0,
    };
}

const BandeFinalization = (typeof FinalizationRegistry === 'undefined')
    ? { register: () => {}, unregister: () => {} }
    : new FinalizationRegistry(ptr => wasm.__wbg_bande_free(ptr, 1));

function getArrayF32FromWasm0(ptr, len) {
    ptr = ptr >>> 0;
    return getFloat32ArrayMemory0().subarray(ptr / 4, ptr / 4 + len);
}

function getArrayU8FromWasm0(ptr, len) {
    ptr = ptr >>> 0;
    return getUint8ArrayMemory0().subarray(ptr / 1, ptr / 1 + len);
}

let cachedFloat32ArrayMemory0 = null;
function getFloat32ArrayMemory0() {
    if (cachedFloat32ArrayMemory0 === null || cachedFloat32ArrayMemory0.byteLength === 0) {
        cachedFloat32ArrayMemory0 = new Float32Array(wasm.memory.buffer);
    }
    return cachedFloat32ArrayMemory0;
}

let cachedFloat64ArrayMemory0 = null;
function getFloat64ArrayMemory0() {
    if (cachedFloat64ArrayMemory0 === null || cachedFloat64ArrayMemory0.byteLength === 0) {
        cachedFloat64ArrayMemory0 = new Float64Array(wasm.memory.buffer);
    }
    return cachedFloat64ArrayMemory0;
}

function getStringFromWasm0(ptr, len) {
    ptr = ptr >>> 0;
    return decodeText(getUint8ArrayMemory0().subarray(ptr, ptr + len));
}

let cachedUint8ArrayMemory0 = null;
function getUint8ArrayMemory0() {
    if (cachedUint8ArrayMemory0 === null || cachedUint8ArrayMemory0.byteLength === 0) {
        cachedUint8ArrayMemory0 = new Uint8Array(wasm.memory.buffer);
    }
    return cachedUint8ArrayMemory0;
}

function isLikeNone(x) {
    return x === undefined || x === null;
}

function passArray8ToWasm0(arg, malloc) {
    const ptr = malloc(arg.length * 1, 1) >>> 0;
    getUint8ArrayMemory0().set(arg, ptr / 1);
    WASM_VECTOR_LEN = arg.length;
    return ptr;
}

function passArrayF32ToWasm0(arg, malloc) {
    const ptr = malloc(arg.length * 4, 4) >>> 0;
    getFloat32ArrayMemory0().set(arg, ptr / 4);
    WASM_VECTOR_LEN = arg.length;
    return ptr;
}

function passArrayF64ToWasm0(arg, malloc) {
    const ptr = malloc(arg.length * 8, 8) >>> 0;
    getFloat64ArrayMemory0().set(arg, ptr / 8);
    WASM_VECTOR_LEN = arg.length;
    return ptr;
}

let cachedTextDecoder = new TextDecoder('utf-8', { ignoreBOM: true });
cachedTextDecoder.decode();
const MAX_SAFARI_DECODE_BYTES = 2146435072;
let numBytesDecoded = 0;
function decodeText(bytes) {
    numBytesDecoded += bytes.length;
    if (numBytesDecoded >= MAX_SAFARI_DECODE_BYTES) {
        cachedTextDecoder = new TextDecoder('utf-8', { ignoreBOM: true });
        cachedTextDecoder.decode();
        numBytesDecoded = bytes.length;
    }
    return cachedTextDecoder.decode(bytes);
}

let WASM_VECTOR_LEN = 0;

let wasmModule, wasmInstance, wasm;
function __wbg_finalize_init(instance, module) {
    wasmInstance = instance;
    wasm = instance.exports;
    wasmModule = module;
    cachedFloat32ArrayMemory0 = null;
    cachedFloat64ArrayMemory0 = null;
    cachedUint8ArrayMemory0 = null;
    wasm.__wbindgen_start();
    return wasm;
}

async function __wbg_load(module, imports) {
    if (typeof Response === 'function' && module instanceof Response) {
        if (!module.ok) {
            throw new Error(`failed to fetch Wasm: ${module.status} ${module.statusText} fetching '${module.url}'`);
        }

        if (typeof WebAssembly.instantiateStreaming === 'function') {
            try {
                return await WebAssembly.instantiateStreaming(module, imports);
            } catch (e) {
                const validResponse = expectedResponseType(module.type);

                if (validResponse && module.headers.get('Content-Type') !== 'application/wasm') {
                    console.warn("`WebAssembly.instantiateStreaming` failed because your server does not serve Wasm with `application/wasm` MIME type. Falling back to `WebAssembly.instantiate` which is slower. Original error:\n", e);

                } else { throw e; }
            }
        }

        const bytes = await module.arrayBuffer();
        return await WebAssembly.instantiate(bytes, imports);
    } else {
        const instance = await WebAssembly.instantiate(module, imports);

        if (instance instanceof WebAssembly.Instance) {
            return { instance, module };
        } else {
            return instance;
        }
    }

    function expectedResponseType(type) {
        switch (type) {
            case 'basic': case 'cors': case 'default': return true;
        }
        return false;
    }
}

function initSync(module) {
    if (wasm !== undefined) return wasm;


    if (module !== undefined) {
        if (Object.getPrototypeOf(module) === Object.prototype) {
            ({module} = module)
        } else {
            console.warn('using deprecated parameters for `initSync()`; pass a single object instead')
        }
    }

    const imports = __wbg_get_imports();
    if (!(module instanceof WebAssembly.Module)) {
        module = new WebAssembly.Module(module);
    }
    const instance = new WebAssembly.Instance(module, imports);
    return __wbg_finalize_init(instance, module);
}

let __wbg_init_promise;
async function __wbg_init(module_or_path) {
    if (wasm !== undefined) return wasm;
    if (__wbg_init_promise === undefined) {
        __wbg_init_promise = __wbg_init_once(module_or_path);
        __wbg_init_promise.catch(() => { __wbg_init_promise = undefined; });
    }
    return __wbg_init_promise;
}

async function __wbg_init_once(module_or_path) {

    if (module_or_path !== undefined) {
        if (Object.getPrototypeOf(module_or_path) === Object.prototype) {
            ({module_or_path} = module_or_path)
        } else {
            console.warn('using deprecated parameters for the initialization function; pass a single object instead')
        }
    }

    if (module_or_path === undefined) {
        module_or_path = new URL('mesures_wasm_bg.wasm', import.meta.url);
    }
    const imports = __wbg_get_imports();

    if (typeof module_or_path === 'string' || (typeof Request === 'function' && module_or_path instanceof Request) || (typeof URL === 'function' && module_or_path instanceof URL)) {
        module_or_path = fetch(module_or_path);
    }

    const { instance, module } = await __wbg_load(await module_or_path, imports);

    return __wbg_finalize_init(instance, module);
}

export { initSync, __wbg_init as default };
