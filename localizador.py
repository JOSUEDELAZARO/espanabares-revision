#!/usr/bin/env python3
"""
Localizador de españabares.es (se ejecuta en GitHub Actions).

Muchas fichas vienen del mapa abierto con su nombre y su punto exacto, pero sin calle, teléfono ni web. Este agente se los pone con
dos fuentes abiertas y gratuitas, sin IA y sin inventar nada:

  1. Overture Maps (datos abiertos, una publicación al mes): el mismo nombre en el mismo sitio -> teléfono, calle, web y si consta cerrado.
  2. CartoCiudad (Instituto Geográfico Nacional): el portal oficial que hay en ese punto -> calle, número, código postal y municipio.

La web solo se entrega si, al abrirla, es la de ese local. Repetidas, cerradas y vetadas las decide el servidor, no este programa.
Secretos: API_URL y API_CLAVE. En los registros (públicos) solo salen recuentos.
"""
import collections
import concurrent.futures as cf
import json
import math
import os
import re
import sys
import time
import unicodedata
import urllib.request

import agente
import captador

VOLCADO = os.environ.get("OVERTURE", "es.ndjson")
MINUTOS = float(os.environ.get("MINUTOS", "25"))
LOTE = int(os.environ.get("LOTE", "200"))
CARTO = "https://www.cartociudad.es/geocoder/api/geocoder/reverseGeocode?lon={}&lat={}"
CUENTA = collections.Counter()
log = captador.log


def llano(s):
    return "".join(c for c in unicodedata.normalize("NFD", (s or "").lower()) if unicodedata.category(c) != "Mn")


# ─────────────────────────────── nombres ───────────────────────────────

GENERICAS = set("bar bares cafe cafes cafeteria restaurante restaurantes restaurant taberna meson pizzeria cerveceria asador hostal hotel heladeria churreria "
                "chiringuito pub tapas snack rte el la los las lo de del d y e i the and sl casa can ca a o os as en al l s es sa ses els les grill burger "
                "kebab doner bocateria bodega tasca sidreria".split())


def trozos(s):
    return re.sub(r"[^a-z0-9 ]+", " ", llano(s).replace("'", " ").replace("’", " ")).split()


def nucleo(s, sitio=()):
    """Las palabras que distinguen el nombre. El pueblo no cuenta: «Döner Kebab Sarria» y «Glass Sarria» son dos locales."""
    return [w for w in trozos(s) if w not in GENERICAS and w not in sitio]


def mismo_nombre(a, na, b, nb):
    """3 = el mismo; 2 = uno dentro del otro con palabras de verdad; 1 = uno dentro del otro por poco; 0 = otro local."""
    if not na or not nb:
        return 3 if a == b else 0
    if na == nb or "".join(na) == "".join(nb):
        return 3
    sa, sb = set(na), set(nb)
    if sa <= sb or sb <= sa:
        return 2 if sum(map(len, sa & sb)) >= 5 else 1
    return 0


def metros(a, b, c, d):
    return 111320 * math.hypot(a - c, (b - d) * math.cos(math.radians(a)))


# ─────────────────────────────── direcciones ───────────────────────────────

VIAS = {"c": "Calle", "c/": "Calle", "cl": "Calle", "cll": "Calle", "calle": "Calle", "carrer": "Carrer", "cr": "Carrer", "av": "Avenida", "avd": "Avenida", "avda": "Avenida",
        "avenida": "Avenida", "avinguda": "Avinguda", "avgda": "Avinguda", "pl": "Plaza", "pza": "Plaza", "plza": "Plaza", "plaza": "Plaza", "plaça": "Plaça", "placa": "Plaça",
        "praza": "Praza", "pº": "Paseo", "paseo": "Paseo", "passeig": "Passeig", "pg": "Passeig", "ctra": "Carretera", "carretera": "Carretera", "rua": "Rúa", "r": "Rúa",
        "ronda": "Ronda", "rda": "Ronda", "camino": "Camino", "cno": "Camino", "cami": "Camí", "camiño": "Camiño", "travesia": "Travesía", "trva": "Travesía", "tra": "Travesía",
        "travessera": "Travessera", "passatge": "Passatge", "pasaje": "Pasaje", "pje": "Pasaje", "callejon": "Callejón", "urbanizacion": "Urbanización", "urb": "Urbanización",
        "poligono": "Polígono", "pol": "Polígono", "barrio": "Barrio", "bo": "Barrio", "rambla": "Rambla", "bulevar": "Bulevar", "gran": "Gran", "glorieta": "Glorieta",
        "cuesta": "Cuesta", "costanilla": "Costanilla", "parque": "Parque", "playa": "Playa", "platja": "Platja", "moll": "Moll", "muelle": "Muelle", "puerto": "Puerto",
        "lugar": "Lugar", "aldea": "Aldea", "autovia": "Autovía", "autopista": "Autopista", "via": "Vía", "explanada": "Explanada", "alameda": "Alameda", "callejuela": "Callejuela",
        "parc": "Parc", "pujada": "Pujada", "baixada": "Baixada", "subida": "Subida", "bajada": "Bajada", "corredera": "Corredera", "carril": "Carril", "carrero": "Carreró"}
GALICIA = {"15", "27", "32", "36"}
CATALAN = {"07", "08", "17", "25", "43"}
EN_CATALAN = {"Calle": "Carrer", "Avenida": "Avinguda", "Plaza": "Plaça", "Paseo": "Passeig", "Camino": "Camí", "Pasaje": "Passatge", "Travesía": "Travessia"}
MENUDAS = set("de del la las los el els les lo y i e en al a o os as da do das dos dels des sa ses es entre con por para na ko s".split())
ROMANO = re.compile(r"^(?:x{0,3})(?:ix|iv|v?i{0,3})$", re.I)
MALA_VIA = re.compile(r"\b(mza|manzana|diseminad[oa]s?|particular|sin nombre|proyecto|prolongacion sn|nucleo|desconocid\w*|paraje|parcela|finca|sector|pta|hnos|u\.?e\.?|ue\d+|pp\d*|via de servicio|acceso)\b", re.I)
FORMAS_VIA = collections.defaultdict(collections.Counter)      # (prov, calle llana) -> cómo se escribe
FORMAS_PAL = collections.defaultdict(collections.Counter)      # (prov o '', palabra llana) -> cómo se escribe


def partir(dir_):
    """«C. Martínez Almagro, 6» -> (tipo, nombre, número, resto)."""
    s = re.sub(r"\s+", " ", (dir_ or "").replace("´", "'").replace("`", "'").replace("’", "'")).strip(" ,.-")
    s = re.sub(r"^calle\s*/\s*(?=kalea)", "", s, flags=re.I)
    s = re.sub(r"^kalea\s+(?=\w)", "Calle ", s, flags=re.I)
    s = re.sub(r"\b(?:n[ºo°]\.?|núm(?:ero)?\.?|num\.)\s*(?=\d)", "", s, flags=re.I)
    m = re.match(r"^(c/|pº|[^\W\d_]+)(?:\.\s*|\s+|(?<=/)\s*)(.+)$", s, re.I)
    tipo = VIAS.get(llano(m.group(1))) or VIAS.get(m.group(1).lower()) if m else None
    if tipo == "Gran" or not m:
        tipo = None
    if tipo:
        s = m.group(2)
    n = re.match(r"^(.*?)[,\s]+(\d{1,4}(?:\s?[a-zA-Z](?![a-zA-Z]))?(?:\s?[-/]\s?\d{1,4})?|s/n|sn)\b[\s,.]*(.*)$", s, re.I)
    if n and len(n.group(1)) > 1:
        return tipo, n.group(1).strip(" ,.-"), re.sub(r"\s", "", n.group(2)).upper().replace("S/N", "s/n").replace("SN", "s/n"), n.group(3).strip(" ,.-")
    return tipo, s, "", ""


def aprender(locales):
    """Cómo se escribe cada calle en su provincia (tildes incluidas), según 400.000 direcciones escritas por los propios negocios."""
    for r in locales:
        d = r.get("d") or {}
        f, cp = d.get("freeform") or "", (d.get("postcode") or "")[:2]
        if not f or not re.search(r"[a-záéíóú]", f) or f == f.lower():
            continue
        _, nom, _, _ = partir(f)
        if 3 <= len(nom) <= 60:
            FORMAS_VIA[(cp, llano(nom))][nom] += 1
            for w in re.findall(r"[^\W\d_]+", nom):
                if len(w) > 2 and w[0].isupper() and not w.isupper():
                    FORMAS_PAL[(cp, llano(w))][w] += 1
                    FORMAS_PAL[("", llano(w))][w] += 1


def mejor(c, tope):
    """La forma más usada; con tilde (o ñ, ç) si se usa bastante: mucha gente se la come, casi nadie la inventa."""
    if not c:
        return ""
    total = sum(c.values())
    con = [(n, f) for f, n in c.items() if f.lower() != llano(f)]
    if con and max(con)[0] >= tope * total:
        return max(con)[1]
    return c.most_common(1)[0][0]


def bonita(nombre, cp):
    """«GOMERA DE LA» -> «de la Gomera»; «MARTINEZ MALDONADO» -> «Martínez Maldonado»."""
    s = re.split(r"\s*/\s*", (nombre or "").replace('"', "'").strip())[0]
    s = re.sub(r"\s+", " ", s).strip(" ,.-")
    p = cp[:2]
    s = re.sub(r"\s+[B-HJ-UW-Z]$", "", s)
    for a, b in (("dr", "Doctor"), ("dra", "Doctora"), ("sta", "Santa"), ("sto", "Santo"), ("ntra", "Nuestra"), ("sra", "Señora"), ("gral", "General"), ("cdad", "Ciudad")):
        s = re.sub(r"\b" + a + r"\b\.?", b, s, flags=re.I)
    m = re.match(r"^(.+?)[\s,(-]+(de la|de los|de las|del|de|la|las|los|el|les|els|l'|d'" + ("|do|da|dos|das|o|a|os|as" if p in GALICIA else "") + r")\)?$", s, re.I)
    if m and len(m.group(1)) > 2:
        s = m.group(2) + ("" if m.group(2).endswith("'") else " ") + m.group(1).strip(" ,-(")
    m = re.match(r"^([^,\d]+), ([^,\d]+)$", s)
    if m:
        s = m.group(2) + " " + m.group(1)                    # «MARTINEZ, ELOY»
    cat = p in CATALAN
    f = mejor(FORMAS_VIA.get((p, llano(s))), 0.35 if cat else 0.15)
    if not f:
        f = s
    pal, n = re.findall(r"[^\W\d_]+|[^\W_]+|[\W_]+", f), 0
    tam = [x for x in pal if re.match(r"\w", x)]
    out = []
    for x in pal:
        if not re.match(r"\w", x):
            out.append(x)
            continue
        n += 1
        ll = llano(x)
        if re.search(r"\d", x):
            out.append(x.upper())
        elif ll in MENUDAS and not (ll == "i" and n == len(tam)) and not (ll in "ea" and n == len(tam)):
            out.append(x.lower())
        elif out and out[-1].endswith("'") is False and ROMANO.match(x) and ll not in ("", "mi") and n > 1:
            out.append(x.upper())
        elif x.lower() in ("d", "l", "s") and re.search(r"(?<![^\W\d_])" + x + "'", f):
            out.append(x.lower())
        else:
            w = mejor(FORMAS_PAL.get((p, ll)), 0.35 if cat else 0.15) or mejor(FORMAS_PAL.get(("", ll)), 0.35 if cat else 0.2) or x
            out.append(w if w != x and not w.isupper() else x.capitalize() if x.isupper() or x.islower() else x)
    r = "".join(out).strip()
    return r


VASCO = {"AUZO", "PLAZATXOA", "BIDE", "AUTOBIDEA", "ZEHARKALEA", "KALEA", "ETORBIDEA", "PLAZA", "IBILBIDE", "IBILBIDEA", "PASEALEKUA", "HIRIBIDEA", "BIDEA", "AUZOA", "ENPARANTZA", "PARKEA", "KARRIKA"}


def componer(tipo, nombre, numero, cp=""):
    numero = "" if numero == "0" else numero
    if not nombre:
        return ""
    v = (tipo or "").strip().upper()
    t = VIAS.get(llano(v)) or (v.capitalize() if v else "")
    if cp[:2] in CATALAN:
        t = EN_CATALAN.get(t, t)
    p1 = llano(nombre).split()[0]
    if t in ("Calle", "Carrer") and p1 in VIAS and len(p1) > 4 and p1 not in ("parque", "puerto", "lugar", "aldea", "barrio", "playa"):
        t = ""                                               # «CALLE CUESTA SAN FRANCISCO» es una cuesta
    if v in VASCO and v != "PLAZA":
        s = nombre if llano(nombre).endswith(llano(v)) else nombre + " " + v.lower()
    elif llano(nombre).startswith(llano(t) + " ") or not t:
        s = nombre[:1].upper() + nombre[1:]
    else:
        s = t + " " + nombre
    return s + (", " + numero if numero else "")


# El prefijo de un fijo dice la provincia: un 952 (Málaga) en un local de Murcia es el teléfono de otro.
PREFIJOS = {"01": "945", "02": "967", "03": "96", "04": "950", "05": "920", "06": "924", "07": "971", "08": "93", "09": "947", "10": "927", "11": "956", "12": "964",
            "13": "926", "14": "957", "15": "981", "16": "969", "17": "972", "18": "958", "19": "949", "20": "943", "21": "959", "22": "974", "23": "953", "24": "987",
            "25": "973", "26": "941", "27": "982", "28": "91", "29": "95", "30": "968", "31": "948", "32": "988", "33": "98", "34": "979", "35": "928", "36": "986",
            "37": "923", "38": "922", "39": "942", "40": "921", "41": "95", "42": "975", "43": "977", "44": "978", "45": "925", "46": "96", "47": "983", "48": "94",
            "49": "980", "50": "976", "51": "956", "52": "95"}


def prefijo_ok(tel, prov):
    p = PREFIJOS.get(prov)
    return not p or tel[1:].startswith(p[1:])


def de_carto(j, d, ciudad=""):
    """La dirección oficial del punto. A más de 15 m el portal puede ser el de al lado: se da la calle sin número."""
    j = {k: v.replace('"', "'") if isinstance(v, str) else v for k, v in j.items()}      # el IGN escribe «Cala d"Or»
    cp = str(j.get("postalCode") or "")
    if not re.fullmatch(r"(0[1-9]|[1-4]\d|5[0-2])\d{3}", cp):
        cp = ""
    o = {"codpos": cp if d <= 120 else "", "muni": j.get("muni") or "", "prov": str(j.get("provinceCode") or cp[:2]), "dist": round(d), "zona": ""}
    via = (j.get("address") or "").strip()
    if d <= 30 and len(via) > 2 and "." not in via and " - " not in via and not MALA_VIA.search(llano(via)) and not MALA_VIA.search(llano(j.get("tip_via") or "")):
        n = int(j.get("portalNumber") or 0)
        ext = str(j.get("extension") or "")
        num = (str(n) + (ext if re.fullmatch(r"[A-F]", ext) else "")) if n and d <= 15 else ""
        o["direccion"] = componer(j.get("tip_via"), bonita(via, cp or o["prov"]), num, cp or o["prov"])
        o["via"] = llano(via)
    pob = (j.get("poblacion") or "").split("/")[0].strip()
    if pob and not set(trozos(pob)) & set(trozos(o["muni"]) + trozos(ciudad)):
        o["zona"] = pob if pob != pob.upper() else bonita(pob, cp)
    return o


def de_negocio(dir_, cp, carto, ciudad):
    """La dirección que ha puesto el propio negocio, ordenada; '' si no está clara."""
    s = (dir_ or "").strip()
    if not s or len(s) > 75 or not re.search(r"[A-Za-z]{3}", s) or re.search(r"\d{5}|[^\x00-ɏ]|http|@|\+34", s):
        return ""
    tipo, nom, num, resto = partir(s)
    if len(nom) < 3 or (not tipo and not num):
        return ""
    if len(nom.split()) > 7 or "," in nom or MALA_VIA.search(llano(nom)):
        return ""
    if ciudad and llano(ciudad) == llano(nom) and not tipo:
        return ""
    b = bonita(nom, cp or (carto or {}).get("codpos", ""))
    igual = bool(carto and carto.get("via") and set(trozos(nom)) & set(trozos(carto["via"])) - GENERICAS - MENUDAS)
    if igual and carto.get("direccion") and (not tipo or tipo in ("Calle", "Avenida", "Plaza")):
        base = re.sub(r", [\dA-Zs/n-]+$", "", carto["direccion"])     # la misma calle: manda el nombre oficial y el número del negocio
        return base + (", " + num if num else re.sub(r"^.*?(, [\dA-Z]+)?$", lambda m: m.group(1) or "", carto["direccion"]))
    if not tipo:
        if not igual and carto and carto.get("direccion"):
            return ""
        return b[:1].upper() + b[1:] + (", " + num if num else "")
    local = re.match(r"^(?:local|loc\.?)\s*(\w{1,4})$", resto, re.I)
    return componer(tipo, b, num, cp or (carto or {}).get("codpos", "")) + (", local " + local.group(1) if local and num else "")


# ─────────────────────────────── los locales de Overture ───────────────────────────────

REJA = collections.defaultdict(list)
POR_CP = collections.defaultdict(list)


def cargar():
    locales = []
    tel = collections.Counter()
    for linea in open(VOLCADO, encoding="utf8"):
        r = json.loads(linea)
        if not r.get("n") or r.get("x") is None:
            continue
        t = [re.sub(r"\D", "", x)[-9:] for x in (r.get("p") or []) if re.sub(r"\D", "", x)[:-9] in ("", "34", "0034")]
        r["p"] = [x for x in t if re.fullmatch(r"[6-9]\d{8}", x) and not re.search(r"(\d)\1{6}", x)]
        tel.update(set(r["p"]))
        locales.append(r)
    aprender(locales)
    for r in locales:
        r["p"] = [x for x in r["p"] if tel[x] <= 3]        # un teléfono en muchos locales es el de una central o una agencia
        f = (r["y"], r["x"], trozos(r["n"]), nucleo(r["n"]), r)
        REJA[(int(r["y"] * 400), int(r["x"] * 400))].append(f)
        cp = ((r.get("d") or {}).get("postcode") or "")
        if len(f[3]):
            POR_CP[(cp, "".join(f[3]))].append(f)
    log("Locales de Overture:", len(locales), "· calles aprendidas:", len(FORMAS_VIA))


LEJOS = {3: 120, 2: 30, 1: 15}


def casar(f):
    """El local de Overture que es ESTE, o None. Con punto: mismo nombre y cerca. Sin punto: mismo nombre y código postal, y que solo haya uno."""
    sitio = set(trozos(f.get("ciudad")) + trozos(f.get("provincia")))
    a, na = trozos(f["nombre"]), nucleo(f["nombre"], sitio)
    la, lo = float(f.get("lat") or 0), float(f.get("lon") or 0)
    if not la:
        c = POR_CP.get((f.get("codpos") or "-", "".join(na)), []) if na else []
        if f.get("direccion"):                               # con calle puesta, además tiene que ser la misma calle
            c = [x for x in c if set(nucleo(f["direccion"])) & set(nucleo((x[4].get("d") or {}).get("freeform") or ""))]
        c = [x for x in c if x[4].get("o") != "permanently_closed"] or c
        return (3, 0, c[0][4]) if len(c) == 1 else None
    i, j, c = int(la * 400), int(lo * 400), []
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            for y, x, b, nb, o in REJA.get((i + di, j + dj), ()):
                q = mismo_nombre(a, na, b, [w for w in nb if w not in sitio])
                if q:
                    d = metros(la, lo, y, x)
                    if d <= (30 if not na else LEJOS[q]) and (o.get("c") or 0) >= 0.4:
                        c.append((q, d, o))
    if not c:
        return None
    c.sort(key=lambda t: (-t[0], t[2].get("o") == "permanently_closed", t[1]))     # si hay uno abierto, manda sobre el cerrado
    return c[0]


def carto(la, lo):
    for z in range(3):
        try:
            req = urllib.request.Request(CARTO.format(lo, la), headers={"User-Agent": captador.UA})
            with urllib.request.urlopen(req, timeout=20) as r:
                t = r.read()
                return json.loads(t) if t.strip() else {}
        except json.JSONDecodeError:
            return {}
        except Exception:
            time.sleep(2 + 4 * z)
    return None


def procesar(f):
    r = {"id": f["id"], "estado": "nada"}
    m = casar(f)
    la, lo = float(f.get("lat") or 0), float(f.get("lon") or 0)
    if not la and m:
        la, lo = m[2]["y"], m[2]["x"]
        r["lat"], r["lon"] = round(la, 6), round(lo, 6)
    c = None
    if la and not (f.get("direccion") and f.get("codpos")):
        j = carto(la, lo)
        if j is None:
            CUENTA["ign_no_contesta"] += 1
            return dict(r, estado="libera")
        if j.get("lat"):
            c = de_carto(j, metros(la, lo, float(j["lat"]), float(j["lng"])), f.get("ciudad") or "")
            for k in ("codpos", "muni", "prov", "zona", "dist"):
                r[k] = c.get(k, "")
            if c.get("direccion"):
                r["direccion"], r["fuente"] = c["direccion"], "Instituto Geográfico Nacional, portal a {} m".format(c["dist"])
    if m:
        q, d, o = m
        dd = o.get("d") or {}
        r["otro"] = {"nombre": o["n"][:120], "igual": q, "dist": round(d)}
        r["cerrado"] = int(o.get("o") == "permanently_closed")
        if not r["cerrado"] and o["p"]:
            pv = (r.get("codpos") or f.get("codpos") or r.get("prov") or "")[:2]
            p = [x for x in o["p"] if x[0] in "67" or x[:2] in ("90", "80") or prefijo_ok(x, pv)]
            if p:
                r["telefono"] = ([x for x in p if x[0] in "89"] or p)[0]
            elif o["p"]:
                CUENTA["telefono_de_otra_provincia"] += 1
        s = de_negocio(dd.get("freeform"), dd.get("postcode") or "", c, f.get("ciudad"))
        if s:
            r["direccion"] = s
            r["fuente"] = "Overture Maps, «{}» a {} m".format(o["n"][:80], round(d))
        if not r.get("codpos") and re.fullmatch(r"(0[1-9]|[1-4]\d|5[0-2])\d{3}", dd.get("postcode") or ""):
            r["codpos"] = dd["postcode"]
        if not r["cerrado"] and not f.get("web"):
            w = next((w for w in (o.get("w") or []) if not captador.PLATAFORMA.search(captador.host(w)) and not agente.FUERA.search(w)), "")
            if w:
                g = dict(f, telefonos=o["p"], direccion=r.get("direccion", ""), codpos=r.get("codpos", ""))
                try:
                    u, t, b = captador.bajar(w)
                    if u and "html" in t and captador.es_suya(g, u, captador.texto_de_bytes(b, t)):
                        r["web"] = u.split("?")[0]
                    else:
                        CUENTA["web_no_comprobada"] += 1
                except Exception:
                    pass
    if any(r.get(k) for k in ("direccion", "telefono", "web", "codpos", "cerrado")):
        r["estado"] = "hecha"
    return r


def api(datos):
    cod, txt = agente.http(captador.URL, datos, {"X-Revision-Clave": captador.CLAVE}, timeout=150)
    try:
        return cod, json.loads(txt)
    except Exception:
        return cod, {"error": txt[:120]}


def main():
    if not captador.URL or not captador.CLAVE:
        log("Faltan los secretos API_URL y API_CLAVE")
        sys.exit(1)
    cod, r = api({"accion": "sitio_lote", "n": 1})
    if cod == 200 and not r.get("fichas"):
        log("No quedan fichas por localizar.")
        return
    if cod == 200:
        api({"accion": "sitio", "items": [{"id": f["id"], "estado": "libera"} for f in r["fichas"]]})
    cargar()
    fin, total, puso = time.time() + MINUTOS * 60, 0, collections.Counter()
    while time.time() < fin:
        cod, r = api({"accion": "sitio_lote", "n": LOTE})
        fichas = r.get("fichas") or []
        if cod != 200 or not fichas:
            log("Sin más fichas" if cod == 200 else "El servidor no da lote: {} {}".format(cod, str(r.get("error", ""))[:80]))
            break
        with cf.ThreadPoolExecutor(6) as ex:
            items = list(ex.map(seguro, fichas))
        for z in range(3):
            cod, r = api({"accion": "sitio", "items": items})
            if cod == 200:
                break
            time.sleep(20)
        total += len(items)
        puso.update(r.get("puso") or {})
        log("Lote de {}: {} · {}".format(len(items), dict(collections.Counter(x["estado"] for x in items)), r.get("puso")))
        if sum(x["estado"] == "libera" for x in items) > len(items) / 2:
            log("CartoCiudad no contesta: se deja para la próxima pasada.")
            break
    log("TOTAL fichas miradas:", total, "·", dict(puso), "·", dict(CUENTA))


def seguro(f):
    try:
        return procesar(f)
    except Exception as e:
        CUENTA["fallo_" + type(e).__name__] += 1
        return {"id": f["id"], "estado": "nada"}


if __name__ == "__main__":
    main()
