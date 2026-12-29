#!/usr/bin/env python3
"""
Revisor de fotos de españabares.es (se ejecuta en GitHub Actions, sin claves de IA ni cupos).

Pide al servidor fichas cuyas fotos no ha mirado nadie y dice de cada una qué es: el local, un plato, gente, una carta, un cartel, un logotipo,
un icono, una captura de pantalla… y cuáles son la misma. El servidor decide: quita lo que no es una foto y pone delante una del local.
Lo mira CLIP (OpenAI, licencia MIT), que se ejecuta aquí mismo. `fotos_clases.npz` lleva las descripciones de cada clase ya convertidas en números.

Secretos: API_URL y API_CLAVE. En los registros de GitHub (públicos) solo salen números.
"""
import base64
import collections
import hashlib
import io
import json
import os
import re
import sys
import time
import urllib.request

import numpy as np
import onnxruntime as ort
from PIL import Image

import agente

URL = re.sub(r"revision_api\.php.*$", "captador_api.php", os.environ.get("API_URL", "").strip())
CLAVE = os.environ.get("API_CLAVE", "").strip()
MINUTOS = float(os.environ.get("MINUTOS", "25"))
LOTE = int(os.environ.get("LOTE", "12"))   # agente.http lee 2 MB como mucho
MODELO = "https://huggingface.co/Xenova/clip-vit-base-patch16/resolve/342fdf2f67aded64d138ff074745fb4a5d2bba5f/onnx/vision_model_quantized.onnx"
SUMA = "44eece4fe5fe4e0359a88268a327adf758633a1aade3917690b952bef1501f96"
RUTA = os.path.expanduser("~/modelo_fotos/v.onnx")
MALAS = ("carta", "cartel", "logo", "icono", "captura", "mapa", "dibujo", "ajena")   # no son fotos, o no tienen que ver con un local (oficinas, deporte, coches, ciudades)
IGUALES = 0.97   # con 0,95 daba por repetidas dos vistas distintas del mismo comedor
MEDIA = np.array([.48145466, .4578275, .40821073])
DESV = np.array([.26862954, .26130258, .27577711])


def log(*a):
    print(*a, flush=True)


def api(datos):
    cod, txt = agente.http(URL, datos, {"X-Revision-Clave": CLAVE}, timeout=150)
    try:
        return cod, json.loads(txt)
    except Exception:
        return cod, {"error": "una página en vez de datos" if "<html" in txt[:300].lower() else txt[:80]}


def modelo():
    if not os.path.exists(RUTA):
        os.makedirs(os.path.dirname(RUTA), exist_ok=True)
        with urllib.request.urlopen(MODELO, timeout=180) as r, open(RUTA, "wb") as f:
            f.write(r.read())
    with open(RUTA, "rb") as f:
        if hashlib.sha256(f.read()).hexdigest() != SUMA:
            os.remove(RUTA)
            raise SystemExit("El modelo no es el esperado: no se usa")
    return ort.InferenceSession(RUTA, providers=["CPUExecutionProvider"])


def mirar(v, fotos):
    """Un vector por foto."""
    x = []
    for b in fotos:
        im = Image.open(io.BytesIO(b)).convert("RGB").resize((224, 224), Image.BICUBIC)
        x.append(((np.asarray(im) / 255. - MEDIA) / DESV).transpose(2, 0, 1).astype(np.float32))
    r = v.run(["image_embeds"], {"pixel_values": np.stack(x)})[0]
    return r / np.linalg.norm(r, axis=1, keepdims=True)


def main():
    if not URL or not CLAVE:
        log("Faltan los secretos API_URL y API_CLAVE")
        sys.exit(1)
    z = np.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fotos_clases.npz"))
    T, clases, bonita = z["textos"], [str(c) for c in z["clases"]], z["bonita"]
    nombres = list(dict.fromkeys(clases))
    v, fin, total, vistas, fallos = modelo(), time.time() + MINUTOS * 60, collections.Counter(), collections.Counter(), 0
    while time.time() < fin - 60:
        cod, r = api({"accion": "fotos_lote", "n": LOTE, "v": 2})
        fichas = r.get("fichas") or []
        if cod != 200:
            log("Sin lote:", cod, str(r.get("error", ""))[:80])
            fallos += 1
            if fallos >= 3:
                break
            time.sleep(60)
            continue
        if not fichas:
            log("No quedan fotos por mirar.")
            break
        fallos, items = 0, []
        for f in fichas:
            try:
                e = mirar(v, [base64.b64decode(x["j"]) for x in f["fotos"]])
            except Exception as ex:
                total["ilegibles " + type(ex).__name__] += 1
                continue
            s = 100 * e @ T.T
            p = np.exp(s - s.max(1, keepdims=True))
            p /= p.sum(1, keepdims=True)
            o = {}
            for i, x in enumerate(f["fotos"]):
                q = {k: float(sum(p[i][j] for j, c in enumerate(clases) if c == k)) for k in nombres}
                c = max(q, key=q.get)
                vistas[c] += 1
                o[x["a"]] = [round(sum(q[k] for k in MALAS), 3), round(q["local"], 3), round(float(100 * e[i] @ bonita), 2), c]
            a = [x["a"] for x in f["fotos"]]
            g = e @ e.T
            items.append({"id": f["id"], "firma": f["firma"], "v": 2, "fotos": o, "iguales": [[a[i], a[j], round(float(g[i][j]), 3)] for i in range(len(a)) for j in range(i + 1, len(a)) if g[i][j] >= IGUALES]})
        cod, r = api({"accion": "fotos", "items": items})
        if cod != 200:
            log("No se ha podido entregar:", cod, str(r.get("error", ""))[:80])
            time.sleep(20)
            continue
        total.update({k: n for k, n in r.items() if isinstance(n, int)})
        time.sleep(1)
    log("TOTAL:", dict(total), "· fotos vistas por clase:", dict(vistas))


if __name__ == "__main__":
    main()
