#!/usr/bin/env python3
"""
Revisor final de españabares.es (se ejecuta en GitHub Actions). Ningún agente da por bueno su propio trabajo: lo lee este.

Pide al servidor fichas publicadas y mira cada una entera: el texto en los tres idiomas (faltas, léxico de España, opiniones, frases vacías),
si cada frase tiene respaldo en la web del local, si el inglés y el alemán dicen lo mismo, la foto principal, el horario y el enlace a la carta.
Lo inventado y la foto que no vale los tienen que ver dos IA distintas, y ninguna puede ser la que escribió el texto. El servidor decide qué se hace.

Secretos: API_URL, API_CLAVE, CAPTA_GEMINI_API_KEY y, opcionales, CAPTA_GROQ_API_KEY y GROQ_API_KEY. En los registros (públicos) solo salen números.
"""
import collections
import json
import os
import re
import socket
import sys
import time
import urllib.parse

import agente
import captador as c
import escritor as e
import lengua

MINUTOS = float(os.environ.get("MINUTOS", "25"))
LOTE = int(os.environ.get("LOTE", "4"))
CUENTA = collections.Counter()
c.SERVIDOR_PRIMERO = True
FUERA = set()
MODELOS = ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3-flash-preview", "gemini-3.5-flash"]   # al revés que el escritor: así no se quitan el cupo
OTRAS = [(n, u, k) for n, u, k in (("groq-1", "https://api.groq.com/openai/v1/chat/completions", c.GROQ), ("cerebras", "https://api.cerebras.ai/v1/chat/completions", agente.CEREBRAS_KEY),
                                   ("groq-2", "https://api.groq.com/openai/v1/chat/completions", e.GROQ2)) if k]
CLAVES = {n: (u, k) for n, u, k in OTRAS}
CUENTAS = [k for k in (c.GEMINI, agente.GEMINI_KEY) if k]   # la segunda es la del revisor de datos: así no depende solo de la del escritor


ENCARGO = """Eres el revisor de españabares.es, un directorio de hostelería de España. Tu trabajo es encontrar fallos en una ficha ya escrita por otro antes de darla por buena. No la mejores ni la reescribas: di qué está mal.

DATOS DE LA FICHA (comprobados)
{datos}

LO QUE DICE LA WEB DEL LOCAL
{web}

TEXTO EN CASTELLANO, FRASE A FRASE
{frases}

TEXTO EN INGLÉS
{en}

TEXTO EN ALEMÁN
{de}

QUÉ TIENES QUE MIRAR
1. «frases»: una entrada por cada frase numerada, con «respaldo»:
   - "si": todo lo que afirma está en los datos o en la web, aunque sea con otras palabras o se deduzca sin duda.
   - "no": afirma un hecho concreto (plato, producto, forma de cocinar, terraza, vistas, año, dueños, premio, ambiente, servicio, público) que NO está ni en los datos ni en la web. En «que» copia las palabras exactas que no tienen respaldo.
   Lo general que se sabe de la población o de la calle no cuenta como inventado. No supongas: busca las palabras antes de decir "no".
2. «ingles» y «aleman»: "igual" si cuentan lo mismo que el castellano y están enteros en su idioma; "distinto" si falta o sobra información; "otro_idioma" si hay frases en castellano o en otro idioma que no toca (los nombres de platos y de sitios no cuentan).
3. «pobre»: "si" si el texto valdría para cualquier otro local porque no dice nada concreto de este; "no" si dice algo suyo.
4. «lenguaje»: fallos de un castellano de España culto: faltas, concordancias, palabras inventadas o traducidas a medias, americanismos, publicidad vacía, opiniones, o llamar «bar» a lo que no lo es. Copia las palabras exactas y di qué pasa. Lista vacía si está bien. No pongas gustos tuyos.
5. «ajeno»: "si" si el texto o la web hablan de OTRO negocio, o de uno que no es de hostelería; "no" si es este.
6. «horario»: compara el horario de los datos con el que dé la web: "igual", "otro" o "no_sale". Si es "otro", en «horario_web» copia las palabras exactas de la web.
7. «cerrado»: "si" solo si la web dice que el local ha cerrado para siempre; si no, "no".
9. «tipo»: compara el tipo de los datos con lo que el local dice de sí mismo en su web. "otro" SOLO si la web lo llama claramente otra cosa incompatible (los datos dicen "Restaurante" y la web se presenta como comida para llevar, heladería o discoteca; los datos dicen "Pub" y la web se presenta como restaurante). "igual" si coincide, si es varias cosas a la vez o si una incluye a la otra (bar y restaurante, taberna y restaurante, asador y restaurante). "no_sale" si no lo dice. Si es "otro", en «tipo_web» pon uno de esta lista: {tipos}; y en «tipo_prueba» copia las palabras exactas con las que la web lo dice.
{foto}
Responde SOLO el JSON."""

TIPOS = ["Restaurante", "Bar", "Cafetería", "Pub - Bar de copas", "Comida para llevar", "Heladería", "Pizzería", "Asador", "Cervecería", "Hamburguesería", "Chiringuito", "Sidrería", "Vinoteca", "Coctelería", "Panadería - Pastelería", "Tetería", "Discoteca - Sala"]
PALABRA = {"Restaurante": "restaura|restobar|gastrobar|bistro", "Bar": "bar", "Cafetería": "caf", "Pub - Bar de copas": "pub|copas", "Comida para llevar": "llevar|take ?away|a domicilio|platos preparados", "Heladería": "helad|gelat", "Pizzería": "pizz",
           "Asador": "asador|parrilla|brasa", "Cervecería": "cervec|cervez", "Hamburguesería": "hamburgues|burger", "Chiringuito": "chiringuito|beach", "Sidrería": "sidrer|llagar", "Vinoteca": "vinoteca|vinos", "Coctelería": "cocktail|coctel",
           "Panadería - Pastelería": "panader|pasteler|obrador|confiter", "Tetería": "teter", "Discoteca - Sala": "discoteca|sala|club"}

FOTO = """8. La imagen es la foto principal de la ficha. «foto_que»: "local" (interior, terraza, fachada), "plato", "gente", "habitacion", "logo", "cartel", "captura", "paisaje", "producto" u "otro". «foto_vale»: "si" si es una fotografía de un sitio de comer o beber o de su comida; "no" si es un logotipo, un cartel, una captura, un dibujo, una habitación de hotel, un hospital, una oficina, una playa o un paisaje sin el local, una imagen de catálogo que valdría para cualquiera (una hamburguesa o un helado recortados, un camión de comida vacío), una foto casi negra, borrosa o estropeada con rayas, o cualquier cosa que no sea de hostelería. «foto_ia»: "si" SOLO si ves fallos claros de imagen generada por ordenador (letras sin sentido, manos o cubiertos deformes, objetos que se funden, sillas imposibles); que sea bonita, retocada o de estudio no es motivo; si no, "no". En «foto_motivo», qué has visto, en pocas palabras.
"""

FORMA = {"type": "OBJECT", "required": ["frases", "ingles", "aleman", "pobre", "lenguaje", "ajeno", "horario", "cerrado", "tipo"], "properties": {
    "frases": {"type": "ARRAY", "items": {"type": "OBJECT", "required": ["n", "respaldo"], "properties": {"n": {"type": "INTEGER"}, "respaldo": {"type": "STRING", "enum": ["si", "no"]}, "que": {"type": "STRING"}}}},
    "ingles": {"type": "STRING", "enum": ["igual", "distinto", "otro_idioma"]}, "aleman": {"type": "STRING", "enum": ["igual", "distinto", "otro_idioma"]},
    "pobre": {"type": "STRING", "enum": ["si", "no"]}, "lenguaje": {"type": "ARRAY", "items": {"type": "OBJECT", "required": ["que", "pasa"], "properties": {"que": {"type": "STRING"}, "pasa": {"type": "STRING"}}}},
    "ajeno": {"type": "STRING", "enum": ["si", "no"]}, "horario": {"type": "STRING", "enum": ["igual", "otro", "no_sale"]}, "horario_web": {"type": "STRING"}, "cerrado": {"type": "STRING", "enum": ["si", "no"]},
    "tipo": {"type": "STRING", "enum": ["igual", "otro", "no_sale"]}, "tipo_web": {"type": "STRING"}, "tipo_prueba": {"type": "STRING"},
    "foto_que": {"type": "STRING"}, "foto_vale": {"type": "STRING", "enum": ["si", "no"]}, "foto_ia": {"type": "STRING", "enum": ["si", "no"]}, "foto_motivo": {"type": "STRING"}}}


def otra(m, prompt, forma):
    """gpt-oss-120b en Groq o Cerebras: de otra casa que las de Google, así que opina de verdad aparte. No ve fotos."""
    casa, clave = CLAVES[m]
    k = [x for x, v in forma["properties"].items() if not x.startswith("foto")]
    pide = "\n\nEl JSON lleva exactamente estas claves: " + ", ".join(k) + ". " + ("«frases» es una lista de objetos {\"n\": número, \"respaldo\": \"si\" o \"no\", \"que\": \"…\"}. " if "frases" in k else "") + ("«lenguaje» es una lista de objetos {\"que\": \"…\", \"pasa\": \"…\"}." if "lenguaje" in k else "")
    for intento in range(3):
        cod, txt = agente.http(casa, {"model": "openai/gpt-oss-120b" if "groq" in casa else "gpt-oss-120b", "temperature": 0, "max_tokens": 2600, "reasoning_effort": "low", "response_format": {"type": "json_object"},
                                      "messages": [{"role": "user", "content": prompt + pide}]}, {"Authorization": "Bearer " + clave}, timeout=120)
        if cod == 200:
            try:
                ch = json.loads(txt)["choices"][0]
                r = json.loads(ch["message"]["content"] or "{}", strict=False)
                CUENTA["{} fin={} faltan={}".format(m, ch.get("finish_reason"), ",".join(x for x in forma["required"] if not x.startswith("foto") and x not in r) or "-")] += 1
                if all(x in r for x in forma["required"] if not x.startswith("foto")):
                    CUENTA["preguntas " + m] += 1
                    return r
            except Exception as ex:
                CUENTA["{} {}".format(m, type(ex).__name__)] += 1
            CUENTA["respuesta que no vale " + m] += 1
            return None
        CUENTA["HTTP {} {}".format(cod, m)] += 1
        if cod == 429 and not re.search(r"per ?day|\bTPD\b|\bRPD\b", txt, re.I) and intento < 2:
            time.sleep(40)
            continue
        if cod in (401, 403, 404, 429):   # el 413 es que esta ficha no le cabe: la siguiente, quizá sí
            FUERA.add(m)
        return None


def preguntar(prompt, foto="", no=(), forma=None):
    """(modelo, json) o None. `no`: los modelos que no pueden contestar esta vez (el que escribió el texto, el que ya ha opinado)."""
    for m, n in [(m, n) for n in range(len(CUENTAS)) for m in MODELOS] + ([] if foto else [(g[0], 0) for g in OTRAS]):
        if (m, n) in FUERA or m in FUERA or m in no or (m in CLAVES and any(x in CLAVES or x.startswith("openai") for x in no if x)):   # las tres últimas son el mismo modelo: no se dan la razón entre ellas
            continue
        if m in CLAVES:
            x = otra(m, prompt, forma or FORMA)
            if x:
                return m, x
            continue
        partes = [{"text": prompt}] + ([{"inlineData": {"mimeType": "image/jpeg", "data": foto}}] if foto else [])
        for intento in range(2):
            cod, txt = agente.http("https://generativelanguage.googleapis.com/v1beta/models/" + m + ":generateContent",
                                   {"contents": [{"role": "user", "parts": partes}], "generationConfig": {"temperature": 0, "maxOutputTokens": 12000, "responseMimeType": "application/json", "responseSchema": forma or FORMA}},
                                   {"x-goog-api-key": CUENTAS[n]}, timeout=150)
            if cod == 200:
                try:
                    j = json.loads(txt)
                    r = json.loads("".join(p.get("text", "") for p in j["candidates"][0]["content"]["parts"]), strict=False)
                    CUENTA["preguntas " + m] += 1
                    time.sleep(4)
                    return m, r
                except Exception:
                    CUENTA["respuesta que no vale " + m] += 1
                    break
            CUENTA["HTTP {} {}".format(cod, m)] += 1
            for q in re.findall(r'"quotaId":\s*"(\w+)"[^}]*?"quotaValue":\s*"(\d+)"', txt, re.S) + [(a, b) for b, a in re.findall(r'"quotaValue":\s*"(\d+)"[^}]*?"quotaId":\s*"(\w+)"', txt, re.S)]:
                CUENTA["cupo {} {}".format("dia" if "PerDay" in q[0] else "minuto", m)] = int(q[1])
            if cod == 429 and not re.search(r"per ?day|RPD", txt, re.I) and not intento:
                time.sleep(35)
                continue
            if cod in (401, 403, 404, 429):
                FUERA.add((m, n))
            break
    return None


def frases_de(t):
    return [x.strip() for x in re.split(r"(?<=[.!?…])\s+(?=[A-ZÁÉÍÓÚÑ¿¡«\"0-9])|\n+", t or "") if x.strip()]


CASTELLANO = re.compile(r"(?i)\b(el|los|las|una|con|para|que|del|también|donde|su|sus|está|sirve|cocina|carta)\b")


def en_castellano(t):
    """Frases enteras sin traducir dentro del inglés o del alemán."""
    return [x for x in frases_de(t) if len(x.split()) >= 6 and len(CASTELLANO.findall(x)) / len(x.split()) > 0.30]


def segundo(f, dudosas, web, no):
    """Otra IA mira solo las frases que la primera ha señalado. Devuelve las que también a ella le parecen sin respaldo, o None si no contesta nadie."""
    r = preguntar("""Comprueba si estas afirmaciones sobre el local «{}» tienen respaldo. Para cada una, busca en los datos y en la web las palabras que la sostienen, aunque estén dichas de otra manera, en otro idioma o se deduzcan sin duda.
«respaldo»: "si" (y en «que» copia las palabras que la sostienen) o "no" (no hay nada que la sostenga).

DATOS
{}

WEB
{}

AFIRMACIONES
{}

Responde SOLO el JSON.""".format(f["nombre"], datos(f), web, "\n".join("{}. {} (se duda de: «{}»)".format(n, x, q) for n, x, q in dudosas)), no=no,
                  forma={"type": "OBJECT", "required": ["frases"], "properties": {"frases": FORMA["properties"]["frases"]}})
    if not r:
        return None
    return {int(x["n"]) for x in r[1].get("frases") or [] if isinstance(x, dict) and x.get("respaldo") == "no"}


def segunda_foto(f, no):
    r = preguntar("Mira esta imagen: es la foto principal de «{}» ({}) en un directorio de hostelería.\n{}\nResponde SOLO el JSON.".format(f["nombre"], f["tipo"], FOTO), f["foto"], no,
                  {"type": "OBJECT", "required": ["foto_que", "foto_vale", "foto_ia", "foto_motivo"], "properties": {k: FORMA["properties"][k] for k in ("foto_que", "foto_vale", "foto_ia", "foto_motivo")}})
    return r[1] if r else None


def titulo_otro(f, web):
    """27/12/2026 · El título de su web nombra otro tipo de local y no el de la ficha: «Comidas para llevar en Valladolid» puesto como «Restaurante». La IA rápida contestaba «igual» sin fijarse."""
    m = re.match(r"TÍTULO DE SU WEB: (.*)", web)
    ti, act = e.llano(m.group(1)) if m else "", f.get("tipo") or ""
    ti = ti.replace(e.llano(f["nombre"]), " ")
    if not ti or act not in PALABRA or re.search(PALABRA[act], ti):
        return False
    return any(re.search(r"\b(" + PALABRA[t] + ")", ti) for t in TIPOS if t not in (act, "Discoteca - Sala")) or bool(re.search(r"\b(restobar|gastrobar|bistro)", ti))


def tipo_malo(f, j, web, no):
    """El tipo que dice su web cuando no es el de la ficha: con las palabras delante, y si lo ve igual otra IA que no conoce la primera respuesta. '' si no hay nada que cambiar."""
    t, p = str(j.get("tipo_web") or "").strip(), str(j.get("tipo_prueba") or "").strip()
    ciega = titulo_otro(f, web)   # se pregunta aunque la primera haya dicho «igual»
    if not ciega and (j.get("tipo") != "otro" or t not in TIPOS or t == f.get("tipo") or len(p) < 4 or e.llano(p) not in e.llano(web) or not re.search(PALABRA[t], e.llano(p))):
        return ""
    CUENTA["tipos dudosos"] += 1
    r = preguntar("""¿Qué es este negocio, según lo que cuenta su propia web? Elige UNO de la lista en «tipo_web», el que mejor lo describa entero, no por un plato ni por un servicio que además ofrece. En «tipo_prueba», copia las palabras de la web que lo dicen.
LISTA: {}

NOMBRE: {}
WEB
{}

Responde SOLO el JSON.""".format(", ".join(TIPOS), f["nombre"], web), no=no,
                  forma={"type": "OBJECT", "required": ["tipo_web", "tipo_prueba"], "properties": {"tipo_web": {"type": "STRING", "enum": TIPOS}, "tipo_prueba": {"type": "STRING"}}})
    if not r:
        return ""
    if ciega:
        t, p = str(r[1].get("tipo_web") or ""), str(r[1].get("tipo_prueba") or "").strip()
        if t not in TIPOS or t == f.get("tipo") or len(p) < 4 or e.llano(p) not in e.llano(web) or not re.search(PALABRA[t], e.llano(p)):
            return ""
        j["tipo_prueba"] = p
    elif r[1].get("tipo_web") != t:
        return ""
    CUENTA["tipos cambiados"] += 1
    return t


def datos(f):
    return json.dumps({k: f[k] for k in ("nombre", "tipo", "cocina", "direccion", "zona", "ciudad", "provincia", "horario", "servicios", "platos") if f.get(k)}, ensure_ascii=False)


def revisar(f, leer=None):
    """El veredicto de una ficha, listo para el servidor."""
    o = {"id": f["id"], "firma": f["firma"], "fallos": {}, "foto": "", "carta": "", "horario": ""}
    web, est = "", "sin_web"
    if f.get("web"):
        est, web = (leer or e.leer)(f)
    propio = f.get("propio")
    if propio:
        for k in ("en", "de"):
            x = en_castellano(f[k])
            if x:
                o["fallos"]["idioma_" + k] = x[0][:80]
        if o["fallos"]:
            return dict(o, ia="reglas")
    if propio and est != "ok":
        return dict(o, sin_prueba=1)
    todo = " ".join([web, datos(f)])
    if propio:
        # 1 · Lo que no necesita IA
        mal = lengua.faltas(f["es"], todo)
        op = [x for x in mal if x.endswith("(opinión)")]
        lx = [x for x in mal if x.endswith("(léxico)")]
        fa = [x for x in mal if x not in op and x not in lx]
        for k, v in (("faltas", fa), ("vocabulario", lx), ("opinion", op)):
            if v:
                o["fallos"][k] = "; ".join(v)[:120]
        cf = e.cifras_ajenas(f["es"], f, web)
        if cf:
            o["fallos"]["inventado"] = "cifra sin respaldo: " + ", ".join(cf)[:60]
        if e.copia(f["es"], web) > 0.15:
            o["fallos"]["copiado"] = "frases de su web"
        if set(o["fallos"]) - {"faltas"}:   # las faltas solas no bastan: el texto de otro local también da palabras raras, y eso lo ve la IA. Ya se sabe que está mal: no se gasta IA, vuelve cuando esté reescrita
            return dict(o, ia="reglas")
    if not propio and not f.get("foto") and not (f.get("horario") and web):
        return o
    # 2 · La IA, que no puede ser la que lo escribió
    fr = frases_de(f["es"]) if propio else []
    escribio = (f.get("ia") or "").strip()
    r = preguntar(ENCARGO.format(datos=datos(f), web=web or "(sin web)", frases="\n".join("{}. {}".format(i + 1, x) for i, x in enumerate(fr)) or "(la ficha no tiene texto propio: deja «frases» y «lenguaje» vacías)",
                                 en=f["en"] if propio else "(nada)", de=f["de"] if propio else "(nada)", tipos=", ".join(TIPOS), foto=FOTO if f.get("foto") else ""), f.get("foto") or "", (escribio,))
    if not r:
        return {"id": f["id"], "firma": f["firma"], "libera": 1}
    m, j = r
    o["ia"] = m
    if propio:
        dud = [(int(x["n"]), fr[int(x["n"]) - 1], str(x.get("que") or "")) for x in j.get("frases") or [] if isinstance(x, dict) and x.get("respaldo") == "no" and 1 <= int(x.get("n") or 0) <= len(fr)]
        if dud:
            s = segundo(f, dud, web, (escribio, m))
            if s is None:
                return {"id": f["id"], "firma": f["firma"], "libera": 1}
            CUENTA["dudas"] += len(dud)
            CUENTA["dudas confirmadas"] += len([1 for d in dud if d[0] in s])
            x = [q or t[:60] for n, t, q in dud if n in s]
            o["frases_mal"] = sorted(s)
            if x:
                o["fallos"]["inventado"] = "; ".join(x)[:160]
        for k, v in (("en", j.get("ingles")), ("de", j.get("aleman"))):
            if v == "otro_idioma" and (en_castellano(f[k]) or len(CASTELLANO.findall(f[k])) > 8):
                o["fallos"].setdefault("idioma_" + k, "no está entero en su idioma")
            elif v in ("distinto", "otro_idioma"):
                o["fallos"].setdefault("distinto_" + k, "no cuenta lo mismo que el castellano")
        if j.get("pobre") == "si":
            o["fallos"]["pobre"] = "no dice nada propio del local"
        if j.get("ajeno") == "si":
            o["fallos"]["ajeno"] = "habla de otro negocio"
        # Lo que dice la IA del lenguaje solo cuenta si las palabras están de verdad en el texto
        lg = [x for x in j.get("lenguaje") or [] if isinstance(x, dict) and len(str(x.get("que") or "")) > 2 and str(x["que"]).strip("«»\"' .") in f["es"]]
        if len(lg) >= 2 and "faltas" not in o["fallos"]:
            o["fallos"]["faltas"] = "; ".join("«{}»: {}".format(x["que"], x.get("pasa")) for x in lg)[:160]
    if f.get("foto") and (j.get("foto_vale") == "no" or j.get("foto_ia") == "si"):
        s = segunda_foto(f, (m,))
        if s is None:
            return {"id": f["id"], "firma": f["firma"], "libera": 1}
        if (j.get("foto_vale") == "no" and s.get("foto_vale") == "no") or (j.get("foto_ia") == "si" and s.get("foto_ia") == "si"):
            o["foto"], o["foto_motivo"] = "no", ("hecha por ordenador: " if j.get("foto_ia") == "si" and s.get("foto_ia") == "si" else str(s.get("foto_que")) + ": ") + str(s.get("foto_motivo") or "")[:90]
        CUENTA["fotos dudosas"] += 1
    hw = str(j.get("horario_web") or "")
    if f.get("horario") and j.get("horario") == "otro" and len(re.findall(r"\d", hw)) >= 2 and e.llano(hw) and e.llano(hw) in e.llano(web):
        o["horario"] = "otro"
    if j.get("cerrado") == "si":
        o["cerrado"] = 1
    if web:
        t = tipo_malo(f, j, web, (escribio, m))
        if t:
            o["tipo"], o["tipo_prueba"] = t, str(j["tipo_prueba"])[:80]
    return o


def carta(u):
    """ok | muerta | '' si no se sabe."""
    if not u:
        return ""
    fin, tipo, b = c.bajar(u)
    if fin:
        return "ok"
    cod, _ = agente.http(u, None, {"Range": "bytes=0-2000"}, timeout=20)
    return "muerta" if cod in (404, 410) else ""


def llega():
    """El alojamiento no deja entrar a algunas máquinas de GitHub (26/12: 12 minutos perdidos y la pasada en verde). Se mira antes de empezar."""
    u = urllib.parse.urlparse(c.URL)
    for z in range(3):
        try:
            socket.create_connection((u.hostname, u.port or 443), timeout=12).close()
            return True
        except OSError:
            time.sleep(8)
    return False


def main():
    if not c.URL or not c.CLAVE or not CUENTAS:
        c.log("Faltan secretos")
        sys.exit(1)
    if not llega():
        c.log("SIN PASADA: el alojamiento no contesta a esta máquina. Lo intenta la siguiente.")
        return
    if not lengua.lista():
        c.log("El corrector no arranca: no se revisa")
        sys.exit(1)
    fin, total, motivos, fallos = time.time() + MINUTOS * 60, collections.Counter(), collections.Counter(), 0
    while time.time() < fin - 150 and len({m for m in MODELOS for n in range(len(CUENTAS)) if (m, n) not in FUERA} | ({"oss"} if [m for m in CLAVES if m not in FUERA] else set())) >= 2:   # con uno solo no hay segunda opinión
        cod, r = e.api({"accion": "revisor_lote", "n": LOTE})
        fichas = r.get("fichas") or []
        if cod != 200 or not fichas:
            x = str(r.get("error", ""))
            c.log("Sin lote:", cod, "el servidor dice que no queda ninguna" if "fichas" in r else "el alojamiento ha respondido con una página" if "<html" in x.lower() or "<!doc" in x.lower() else "respuesta ilegible de {} letras".format(len(x)) if cod == 200 else x[:60])
            fallos += 1
            if cod == 200 or fallos > 3:
                break
            time.sleep(60)
            continue
        items = []
        for f in fichas:
            try:
                x = revisar(f) if time.time() < fin else {"id": f["id"], "firma": f["firma"], "libera": 1}
                if not x.get("libera"):
                    x["carta"] = carta(f.get("carta"))
            except Exception as ex:
                CUENTA["error " + type(ex).__name__] += 1
                x = {"id": f["id"], "firma": f["firma"], "libera": 1}
            motivos.update((x.get("fallos") or {}).keys())
            items.append(x)
        cod, r = e.api({"accion": "revisor", "items": items})
        total.update(r.get("hecho") or {} if cod == 200 else {"sin entregar": len(items)})
        if all(x.get("libera") for x in items):   # nadie contesta: se deja para la pasada siguiente
            break
    c.log("TOTAL:", dict(total), "· fallos:", dict(motivos), "·", dict(CUENTA))
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
