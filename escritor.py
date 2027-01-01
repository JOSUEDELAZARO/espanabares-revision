#!/usr/bin/env python3
"""
Escritor de españabares.es (se ejecuta en GitHub Actions). Escribe el texto de cada ficha con palabras propias.

Pide al servidor fichas que tienen web, lee esa web (portada y hasta tres páginas: carta, historia, el local) y una IA redacta la
descripción en castellano, inglés y alemán. No usa buscadores. Antes de entregarla se comprueba aquí que no copie frases de la web
y que no salga ninguna cifra que no esté en lo leído; el servidor hace después sus propias comprobaciones y decide si entra.

Secretos: API_URL, API_CLAVE, CAPTA_GEMINI_API_KEY y, opcionales, CAPTA_GROQ_API_KEY y GROQ_API_KEY.
En los registros de GitHub (públicos) solo salen números.
"""
import collections
import concurrent.futures as cf
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse

import agente
import captador as c
import lengua

MINUTOS = float(os.environ.get("MINUTOS", "25"))
LOTE = int(os.environ.get("LOTE", "12"))
POR_PREGUNTA = 3
GROQ2 = os.environ.get("GROQ_API_KEY", "").strip()
CADENA = []
if c.GEMINI:
    CADENA += [("gemini", m, c.GEMINI) for m in ("gemini-3.5-flash", "gemini-3-flash-preview", "gemini-3.1-flash-lite", "gemini-3.5-flash-lite")]   # 25/12/2026 · cada uno tiene su cupo gratuito; probados con el encargo real
for k in (c.GROQ, GROQ2):
    if k:
        CADENA += [("groq", "openai/gpt-oss-120b", k)]   # nada de modelos pequeños: escriben con giros que no son de aquí (12/12/2026)
FUERA = set()
CUENTA = collections.Counter()
c.SERVIDOR_PRIMERO = True
MALAS = [0]   # respuestas que gastaron cupo y no valían
INTERIOR = re.compile(r"(nosotros|quienes|qui[eé]n|historia|sobre|about|local|restaurante|cocina|carta|men[uú]|especialidad|filosof|conocenos|con[oó]cenos|el-bar|espacio)", re.I)
NO_INTERIOR = re.compile(r"(cookie|privac|legal|aviso|reserv|contact|blog|noticia|tienda|shop|cart|login|cuenta|empleo|trabaja|politica|terminos|condiciones|\.(jpe?g|png|webp|pdf|zip)$)", re.I)
ARRANQUES = ["lo que se come allí (un plato o producto concreto)", "la calle, el barrio o el entorno donde está", "el tipo de cocina y cómo la trabajan",
             "cómo es el local por dentro o su terraza", "para qué momento del día sirve", "su origen o quién lo lleva, si la web lo cuenta",
             "el nombre del local y lo que lo distingue", "la población y qué aporta el local allí"]
ENCARGO = """Eres redactor de españabares.es, un directorio de hostelería de España. Escribe la descripción de {n} locales, cada una a partir SOLO de sus datos y de lo que dice su propia web.

REGLAS
- Con tus palabras: no copies frases de la web ni las retoques. Quien escribe es un directorio que habla del local en tercera persona: prohibido «nosotros», «nuestro», «ofrecemos», «contamos con», «te esperamos», «descubre», «ven a».
- NO INVENTES nada. Si un dato no está en los datos ni en la web, no se pone.
- Di lo concreto de ESE local: platos con su nombre, productos, forma de cocinar, cómo es el sitio, origen, barrio, para qué sirve. Un texto que valdría para otro local no vale.
- Prohibidas las frases hechas y la publicidad («lugar ideal», «experiencia única», «delicioso», «inigualable», «para todos los gustos», «experiencia gastronómica», «lugar perfecto», «paladar», «para disfrutar», «en el corazón de»), las opiniones de clientes, puntuaciones y premios que no diga su web.
- No pongas teléfonos, correos, direcciones web, precios, horarios, cuántos días abre, ofertas, fechas, vacantes ni el nombre de artistas o actuaciones de la programación: ya salen en la ficha o caducan.
- No cuentes lo que falta ni de dónde sale: prohibido «sin mencionar precios», «no se especifica» o «según su web». Lo que no se sabe, se calla.
- Nada de muertes, herencias, traspasos, pleitos ni vida privada.
- No llames «bar» a lo que no lo es: usa su tipo. Si la web deja claro que es otra cosa (en los datos pone «Cafetería» y es una hamburguesería), manda la web: dilo así en el texto y ponlo en «tipo».
- «tipo»: qué es, según su web, con UNA de estas palabras: restaurante, cafetería, pizzería, hamburguesería, heladería, cervecería, taberna, mesón, asador, sidrería, chiringuito, gastrobar, vinoteca. Vacío si coincide con el de los datos o si hay la menor duda.

CASTELLANO DE ESPAÑA, IMPECABLE (es clave)
- Ortografía y gramática sin una sola falta: tildes, concordancias, régimen de los verbos, puntuación. Solo palabras que existen.
- Léxico de España, rico y preciso, como el de un buen redactor de gastronomía: «zumo», «camarero», «aparcamiento», «cócteles», «para llevar», «a domicilio», «postres caseros», «brasa», «guiso», «vermú». Nada de americanismos ni de inglés si hay palabra española.
- Ni una palabra suelta en catalán, gallego, inglés o italiano que no sea nombre propio o nombre de un plato; si la web está en otro idioma, tradúcelo.
- No cambies de dueño un dato: el año del edificio no es el de la apertura del negocio, ni los premios de la cadena son del local. Si la web no lo dice claro, no lo pongas.
- Oraciones completas, con su verbo, también la primera: nunca un rótulo («Madre Auga, cafetería en Cortegada.»), sino una frase («Madre Auga es una cafetería de Cortegada que…», «En Cortegada, junto al Miño, Madre Auga sirve…»).
- La comida del mediodía es «la comida» (en España «almuerzo» suena a otra cosa).
- Frases naturales, de persona: sin gerundios encadenados («ofreciendo», «destacando», «permitiendo»), sin pasivas de folleto y sin calcos del inglés.

PARA QUE LO ENCUENTREN (Google y los buscadores con IA)
- La PRIMERA FRASE es la que enseñan Google y las IA: sola tiene que decir qué es (su tipo o su cocina), cómo se llama y en qué población está, con lo que más lo distingue. Como mucho 150 caracteres, completa, en mayúscula inicial: si sale más larga, pártela en dos. «Arranque» dice qué rasgo destacar en ella; no es texto para copiar.
- Usa las palabras con las que la gente busca, si la web las respalda: platos con su nombre, tipo de cocina, barrio o zona, y para qué va la gente (menú del día, terraza, grupos, desayunos, sin gluten, junto a la playa…). Una vez cada cosa: repetir palabras o la población para posicionar está prohibido (la población, dos veces como mucho).
- Frases que se entiendan sueltas, con sujeto claro y datos comprobables: una IA debe poder citar cualquiera para responder «¿dónde comer tal plato en tal sitio?». Nada de frases vacías que no contesten a nada.
- El texto no puede empezar así, porque ya lo hacen demasiadas fichas (# es el nombre del local): {gastados}.
- Cada local, distinto: cambia el orden, la construcción y lo que se destaca. Nada de muletillas que salen en todas las fichas («La carta incluye», «El establecimiento cuenta con», «El local dispone de», «La propuesta se centra en», «combina tradición y…»): di el plato o el detalle directamente, con verbos variados. Si es una cadena, habla de ESTE local (su calle, su zona), no de la marca en general.
- «es»: entre 400 y 900 caracteres en dos párrafos (sepáralos con \\n\\n): primero qué es y su cocina; después el sitio, el ambiente y los servicios. «en» y «de»: la misma información, escrita como la buscaría un inglés o un alemán que viaja, natural y no palabra por palabra; los nombres de los platos españoles se dejan y, si hace falta, se explican. Las tres versiones, completas y acabadas en punto, cada una en su clave y en su idioma; el texto alemán no puede terminar en una partícula suelta («… an.»). En alemán, los verbos separables van separados («bereitet Tapas zu», nunca «zubereitet Tapas») y las palabras españolas se traducen.
- «platos»: entre tres y seis platos o productos de comida que la web nombra como suyos, primero los que destaca o llama especialidad. En «es», el nombre TAL COMO lo escribe la web (sin precio, sin descripción, 60 caracteres como mucho); en «en» y «de», cómo se dice para que lo entienda un viajero. Nada de bebidas, menús del día, categorías («carnes», «postres») ni platos que no estén en la web: si no nombra ninguno, la lista vacía.
- «suya»: "si" si la web es de ese local (o de su grupo y habla de él) y es de hostelería; "no" si es de OTRO negocio, está en venta, no tiene que ver o el negocio NO es un local donde el público entra a comer o beber: bancos, seguros, oficinas, comedores de empresa, locutorios, tiendas, gasolineras, gimnasios, clubes de pádel sin restaurante, agencias de viajes o de despedidas, alojamientos sin restaurante. Con "no", deja los textos vacíos.
- «hay»: "si" si la web da información concreta suficiente; "no" si apenas dice nada. Con "no", deja los textos vacíos.

LOCALES
{locales}

Responde SOLO este JSON: {{"fichas":[{{"id":123,"suya":"si","hay":"si","tipo":"","es":"…","en":"…","de":"…","platos":[{{"es":"…","en":"…","de":"…"}}]}}]}}"""

CORRECTOR = lengua.CORRECTOR

# 25/12/2026 · Dos de cada cinco rechazos eran «arranque muy visto»: el texto estaba bien y se tiraba entero. Ahora se cambia solo la primera frase.
OTRA_FRASE = """Rehaz SOLO la primera frase de estas descripciones de locales de hostelería de España. Di lo mismo, sin añadir ningún dato: qué es el local, cómo se llama y en qué población está, con lo que más lo distingue. En castellano de España impecable, una oración completa con su verbo y 150 caracteres como mucho.
No puede empezar así (# es el nombre del local): {gastados}.
Empieza por el rasgo que se indica en «empieza», y que cada una arranque de forma distinta.

FRASES
{frases}

Responde SOLO este JSON: {{"fichas":[{{"id":123,"es":"…","en":"","de":""}}]}}"""


ALARGA = """Estas descripciones de locales de hostelería de España se han quedado cortas. Complétalas con más datos de lo que dice su propia web («web»): qué se come o se bebe, cómo es el sitio, qué servicios da. SOLO lo que esté en «web»: nada inventado, ni opiniones, ni relleno, ni precios, ni cifras que no salgan ahí. Si en «web» no hay más que contar, devuelve la misma sin tocar.
«es» debe quedar entre 300 y 600 caracteres, en castellano de España impecable y con el principio igual que está. «en» y «de» dicen lo mismo en inglés y alemán naturales, sin palabras de otro idioma.

{textos}

Responde SOLO este JSON: {{"fichas":[{{"id":123,"es":"…","en":"…","de":"…"}}]}}"""


def tres(texto, nombre):
    """Las tres primeras palabras, sin el nombre: lo mismo que mira el servidor (esTres)."""
    t = re.sub(re.escape(nombre), "#", texto.strip(), flags=re.I) if nombre else texto.strip()
    return " ".join(t.split()[:3]).lower()


TIPOS = ("restaurante", "cafetería", "pizzería", "hamburguesería", "heladería", "cervecería", "taberna", "mesón", "asador", "sidrería", "chiringuito", "gastrobar", "vinoteca")


def tipo_de(x, f):
    """El tipo que dice su web, solo si es del catálogo, distinto del de la ficha y la web lo escribe (01/01/2027)."""
    t = str(x.get("tipo") or "").strip().lower()
    return t if t in TIPOS and llano(t) not in llano(f.get("tipo") or "") and llano(t) in llano(f["txt"]) else ""


def adelanta(frase, nombre, ciudad):
    """«Casa Pepe es un restaurante en Ávila con…» → «En Ávila, Casa Pepe es un restaurante con…». Si la IA no sabe cambiar un arranque gastado, se hace a mano: no se tira el texto (27/12/2026)."""
    m = re.search(r",? en " + re.escape(ciudad) + r"(?![\w-])", frase) if ciudad else None
    if not m or not frase.lower().startswith(nombre.lower()) or frase.count(ciudad) != 1:
        return ""
    if frase[m.end():m.end() + 2] == " (":   # la provincia entre paréntesis va con la ciudad
        return ""
    resto = frase[:m.start()] + frase[m.end():]
    return "En " + ciudad + ", " + resto if len(resto) > 35 and re.match(re.escape(nombre) + r" es una? \w+", resto, re.I) else ""


def mal_inicio(f, es):
    """El servidor rechaza el texto si el principio no dice cómo se llama o dónde está, o si la primera frase no cabe en Google (404 textos tirados, 27/12/2026)."""
    ini = " " + llano(es[:230]) + " "
    for x in (f["nombre"], (f.get("ciudad") or "") + " " + (f.get("zona") or "")):
        w = [p for p in llano(x).split() if len(p) > 3 and p not in ("restaurante", "cafeteria", "santa", "sant", "playa", "calle")]
        if w and not any(" " + p + " " in ini for p in w):
            return True
    return len(re.split(r"(?<=[.!?])\s", es.strip(), maxsplit=1)[0]) > 220


def api(datos):
    cod, txt = agente.http(c.URL, datos, {"X-Revision-Clave": c.CLAVE}, timeout=150)
    try:
        return cod, json.loads(txt)
    except Exception:
        return cod, {"error": txt[:120]}


def limpio(h):
    h = re.sub(r"(?is)<(nav|footer|header|form|aside)\b[^>]*>.*?</\1>", " ", h)
    return c.llano_html(h)


def leer(f):
    """(estado, texto de su web)."""
    web = f["web"] if re.match(r"https?://", f["web"], re.I) else "https://" + f["web"]
    if re.search(r"(facebook|instagram|tripadvisor|thefork|linktr|google)\.", web, re.I):
        return "sin_web", ""
    fin, tipo, b = c.bajar(web)
    if not fin or "html" not in tipo or len(b) < 300:
        return "sin_web", ""
    base = "{0.scheme}://{0.netloc}".format(urllib.parse.urlparse(fin))
    rp = c.robots(base)
    if not rp.can_fetch(c.UA, fin):
        return "sin_web", ""
    h = c.texto_de_bytes(b, tipo)
    m = re.search(r"(?is)<meta[^>]+name=[\"']description[\"'][^>]+content=[\"']([^\"']{30,400})", h)
    ti = re.search(r"(?is)<title[^>]*>(.*?)</title>", h)
    ti = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", ti.group(1)))).strip()[:140] if ti else ""
    partes = [("TÍTULO DE SU WEB: " + ti + "\n" if ti else "") + (m.group(1) + " " if m else "") + limpio(h)[:2600]]
    mio, vistos = c.host(fin), {fin.rstrip("/")}
    for u, t in c.enlaces(h, fin):
        u = u.split("#")[0]
        if len(partes) >= 4:
            break
        ruta = urllib.parse.unquote(urllib.parse.urlparse(u).path)
        if c.host(u) != mio or u.rstrip("/") in vistos or NO_INTERIOR.search(ruta + " " + t) or not INTERIOR.search(ruta + " " + t) or not rp.can_fetch(c.UA, u):
            continue
        vistos.add(u.rstrip("/"))
        fu, tt, bb = c.bajar(u)
        if fu and "html" in tt:
            x = limpio(c.texto_de_bytes(bb, tt))
            if len(x) > 200:
                partes.append(x[:1800])
    texto = "\n".join(partes)
    return ("ok", texto[:6500]) if len(texto) >= 350 else ("sin_web", "")


def llano(t):
    t = unicodedata.normalize("NFD", t.lower())
    return re.sub(r"[^a-z0-9]+", " ", "".join(x for x in t if unicodedata.category(x) != "Mn")).strip()


def copia(texto, fuente):
    """Parte del texto que son series de 7 palabras que ya están en la web."""
    p, src = llano(texto).split(), " " + llano(fuente) + " "
    if len(p) < 12:
        return 0.0
    g = [" ".join(p[i:i + 7]) for i in range(len(p) - 6)]
    return sum(1 for x in g if " " + x + " " in src) / len(g)


GENERICO = re.compile(r"^(carnes?|pescados?|postres?|entrantes?|ensaladas?|tapas|raciones|bebidas?|vinos?|cafes?|cervezas?|cocteles?|desayunos?|menus?|menu .*|platos?.*|bocadillos|hamburguesas|pizzas|pastas?|arroces|mariscos?|sushi|comida.*|cocina.*|especialidad.*|carta.*|cenas?|almuerzos?|meriendas?|aperitivos?|copas?|zumos?|vermu|cava)$")


def platos_de(x, fuente):
    """Los platos que de verdad están escritos en su web, con ese nombre."""
    src, out = " " + llano(fuente) + " ", []
    for p in x.get("platos") or []:
        if not isinstance(p, dict):
            continue
        es, en, de = (re.sub(r"\s+", " ", str(p.get(k) or "")).strip(" .,:;-·") for k in ("es", "en", "de"))
        n = llano(es)
        if not (4 <= len(es) <= 70) or re.search(r"[€$<>{}\[\]@]|\d{3}|https?:", es + en + de) or " " + n + " " not in src or GENERICO.match(n) or n in [llano(o["es"]) for o in out]:
            continue
        # Las webs los ponen en mayúsculas o en minúsculas: solo la primera letra en mayúscula.
        es = es.lower() if es.isupper() else es
        es = es[0].upper() + es[1:]
        out.append({"es": es, "en": (en[:1].upper() + en[1:])[:90] or es, "de": (de[:1].upper() + de[1:])[:90] or es})
    return out[:6] if len(out) >= 2 else []


def cifras_ajenas(texto, f, fuente):
    s = set(re.findall(r"\d+", fuente + " " + json.dumps(f, ensure_ascii=False)))
    return [x for x in re.findall(r"\d+", texto) if x not in s]


# La forma exacta de la respuesta: sin esto, flash-lite mandaba a ratos listas sueltas o saltos de línea sin escapar (13/12/2026)
FORMA = {"type": "OBJECT", "required": ["fichas"], "properties": {"fichas": {"type": "ARRAY", "items": {"type": "OBJECT", "required": ["id", "es", "en", "de"],
         "properties": dict({k: {"type": "INTEGER" if k == "id" else "STRING"} for k in ("id", "suya", "hay", "es", "en", "de")},
                               platos={"type": "ARRAY", "items": {"type": "OBJECT", "required": ["es", "en", "de"], "properties": {k: {"type": "STRING"} for k in ("es", "en", "de")}}})}}}}


def fichas_de(t):
    """La lista de fichas de la respuesta, venga como venga: {"fichas": […]}, la lista suelta o una sola ficha."""
    t = re.sub(r"(?m)^```(?:json)?|```$", "", re.sub(r"(?s)<think>.*?</think>", "", t or "")).strip()
    for a in (t.find("{"), t.find("[")):
        if a < 0:
            continue
        try:
            j = json.JSONDecoder(strict=False).raw_decode(t[a:])[0]
        except Exception:
            continue
        if isinstance(j, dict) and isinstance(j.get("fichas"), list):
            return j["fichas"]
        if isinstance(j, list) and j and isinstance(j[0], dict):
            return j
        if isinstance(j, dict) and "id" in j and "es" in j and t[:1] != "[":
            return [j]
    return None


def preguntar(prompt, uno=False):
    """(ia, json) o None si ninguna contesta. Groq solo entra con un local: su cupo por minuto (8.000) no da para más."""
    for prov, modelo, clave in CADENA:
        k = (prov, modelo, clave)
        if k in FUERA or (prov == "groq" and not uno):
            continue
        for intento in range(3):
            if prov == "gemini":
                cod, txt = agente.http("https://generativelanguage.googleapis.com/v1beta/models/" + modelo + ":generateContent",
                                       {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                                        "generationConfig": {"temperature": 0.6, "maxOutputTokens": 24000, "responseMimeType": "application/json", "responseSchema": FORMA}},
                                       {"x-goog-api-key": clave}, timeout=180)
            else:
                cod, txt = agente.http("https://api.groq.com/openai/v1/chat/completions",
                                       {"model": modelo, "temperature": 0.6, "max_tokens": 3000, "reasoning_effort": "low", "messages": [{"role": "user", "content": prompt}]},
                                       {"Authorization": "Bearer " + clave}, timeout=180)
            if cod == 200:
                try:
                    j = json.loads(txt)
                    t = ("".join(p.get("text", "") for p in j["candidates"][0]["content"]["parts"]) if prov == "gemini" else j["choices"][0]["message"]["content"]) or ""
                except Exception:
                    t = ""
                r = fichas_de(t)
                if r:
                    CUENTA["preguntas " + modelo] += 1
                    time.sleep(5)
                    return modelo, r
                CUENTA["respuesta que no vale " + modelo] += 1
                MALAS[0] += 1
                fr = re.search(r'"finish_?[rR]eason":\s*"(\w+)"', txt)
                c.log("   respuesta que no vale: {} · {} caracteres · fin {} · empieza por {}".format(modelo, len(t), fr.group(1) if fr else "?", "llave" if t[:1] == "{" else "corchete" if t[:1] == "[" else "nada" if not t else "texto"))
                break
            CUENTA["HTTP {} {}".format(cod, modelo)] += 1
            if cod == 429 and not re.search(r"per ?day|\bTPD\b|\bRPD\b", txt, re.I) and intento < 2:
                time.sleep(35)
                continue
            if cod == 503 and prov == "groq" and intento < 2:   # con Google ocupado se pasa al modelo siguiente sin esperar; si lo están todos, espera insistir() (25/12/2026)
                time.sleep(15)
                continue
            if cod in (401, 403, 404, 413, 429):
                FUERA.add(k)
                c.log("   fuera por hoy:", prov, modelo, "HTTP", cod)
            break
    return None


def insistir(prompt, fin, uno=False):
    """Google contesta «ocupado» (503) a ratos: se espera con el mismo encargo en vez de soltar la ficha (13/12/2026)."""
    malas = MALAS[0]
    while True:
        r = preguntar(prompt, uno)
        if r or MALAS[0] >= malas + 2 or time.time() > fin - 60 or not any(k not in FUERA and (uno or k[0] == "gemini") for k in CADENA):
            return r
        time.sleep(45)


def main():
    if not c.URL or not c.CLAVE or not CADENA:
        c.log("Faltan secretos")
        sys.exit(1)
    if not lengua.lista():   # sin corrector no se escribe nada
        c.log("El corrector no arranca: no se escribe")
        sys.exit(1)
    fin = time.time() + MINUTOS * 60
    total = collections.Counter()
    fallos, vistos = 0, []
    while time.time() < fin - 150 and any(k not in FUERA for k in CADENA):
        cod, r = api({"accion": "textos_lote", "n": LOTE})
        fichas = r.get("fichas") or []
        if cod != 200 or not fichas:
            # Si llega una página en vez de datos es el cortafuegos del alojamiento: se deja y lo intenta la pasada siguiente
            c.log("Sin lote:", cod, "el alojamiento ha respondido con una página" if "<html" in str(r.get("error", "")).lower() else str(r.get("error", ""))[:80])
            fallos += 1
            if cod == 0 and fallos < 4:   # el servidor no ha contestado a tiempo: se espera y se vuelve a pedir
                time.sleep(90)
                continue
            break
        fallos = 0
        vistos = [str(x) for x in r.get("vistos") or vistos]
        gastados = " / ".join("«" + x + "…»" for x in vistos) or "ninguno"
        por = POR_PREGUNTA if any(k[0] == "gemini" and k not in FUERA for k in CADENA) else 1
        ex = cf.ThreadPoolExecutor(12)
        fut = {ex.submit(leer, f): f for f in fichas}
        items, listas = [], []
        try:
            for x in cf.as_completed(fut, timeout=100):
                f = fut[x]
                f["visto"] = 1
                try:
                    est, txt = x.result()
                except Exception:
                    est, txt = "sin_web", ""
                if est == "ok":
                    f["txt"] = txt
                    listas.append(f)
                else:
                    items.append({"id": f["id"], "estado": "sin_web"})
        except cf.TimeoutError:
            pass
        ex.shutdown(wait=False, cancel_futures=True)
        items += [{"id": f["id"], "estado": "sin_web", "motivo": "no contesta"} for f in fichas if not f.get("visto")]
        for i in range(0, len(listas), por):
            g = listas[i:i + por]
            loc = "\n\n".join("── id {} ──\nDatos: {}\nArranque: {}\nSu web dice:\n{}".format(
                f["id"], json.dumps({k: v for k, v in f.items() if k in ("nombre", "tipo", "cocina", "direccion", "zona", "ciudad", "provincia", "servicios") and v}, ensure_ascii=False),
                ARRANQUES[f["id"] % len(ARRANQUES)], f["txt"] if por > 1 else f["txt"][:3500]) for f in g)
            r = insistir(ENCARGO.format(n=len(g), locales=loc, gastados=gastados), fin, len(g) == 1) if time.time() < fin + 60 else None
            res = {}
            if r:
                for x in r[1]:
                    if isinstance(x, dict) and str(x.get("id", "")).isdigit():
                        res[int(x["id"])] = x
                # Segunda lectura: un corrector repasa faltas, palabras inventadas y muletillas antes de entregar (12/12/2026)
                webs = {f["id"]: " ".join([f["txt"], f["nombre"], f["direccion"], f["zona"], f["ciudad"], f["provincia"]]) for f in g}
                van = [{"id": i, "es": str(x.get("es", "")), "en": str(x.get("en", "")), "de": str(x.get("de", ""))} for i, x in res.items() if i in webs and len(str(x.get("es", ""))) > 200]
                for v in van:
                    v["es"] = lengua.arregla(v["es"])
                    v["en"], v["de"] = (re.sub(r"\s*(?:\\n)+\s*", "\n\n", v[k]) for k in ("en", "de"))
                    res[v["id"]].update({k: v[k] for k in ("es", "en", "de")})
                    v["avisos"] = {k: lengua.avisos(v[k], k, webs[v["id"]]) for k in ("es", "en", "de") if v[k]}
                    CUENTA["avisos del corrector"] += sum(len(a) for a in v["avisos"].values())
                # Sin avisos firmes no hace falta la segunda lectura: se ahorra cupo para otro local. En inglés y alemán el corrector
                # marca muchos platos españoles: solo cuentan si son varios.
                firmes = lambda v, k: sum("puede ser un nombre" not in a for a in v["avisos"].get(k, []))
                limpios = [v for v in van if not lengua.faltas(v["es"], webs[v["id"]]) and not firmes(v, "es") and firmes(v, "en") < 4 and firmes(v, "de") < 4
                           and not lengua.mezcla(v["en"], "en") and not lengua.mezcla(v["de"], "de")]
                CUENTA["limpias a la primera"] += len(limpios)
                van = [v for v in van if v not in limpios]
                r2 = insistir(CORRECTOR.format(n=len(van), textos=json.dumps(van, ensure_ascii=False)), fin, len(van) == 1) if van else None
                bien = {int(x["id"]): x for x in (r2[1] if r2 else []) if isinstance(x, dict) and str(x.get("id", "")).isdigit()}
                for v in van:
                    b = bien.get(v["id"])
                    if b and len(str(b.get("es", ""))) >= 0.6 * len(str(v["es"])):
                        res[v["id"]].update({k: re.sub(r"\s*(?:\\n)+\s*", "\n\n", str(b.get(k) or v[k])) for k in ("es", "en", "de")})
                        res[v["id"]]["es"] = lengua.arregla(res[v["id"]]["es"])
                        mal = lengua.faltas(res[v["id"]]["es"], webs[v["id"]])
                        CUENTA["con faltas aún" if mal else "corregidas"] += 1
                        if mal:
                            res[v["id"]]["mal"] = "; ".join(mal)[:150]
                    elif not lengua.faltas(v["es"], webs[v["id"]]):
                        CUENTA["sin segunda lectura, pero sin faltas"] += 1
                    else:
                        del res[v["id"]]   # con faltas y sin repasar no se publica
                        CUENTA["sin corregir"] += 1
                # 27/12/2026 · Lo corto se rechazaba al llegar (280 en castellano, 220 en los otros): se completa antes con lo que diga su web
                cortas = [f for f in g if f["id"] in res and not res[f["id"]].get("mal") and not str(res[f["id"]].get("suya", "si")).lower().startswith("no")
                          and len(f["txt"]) > 500 and (len(str(res[f["id"]].get("es", ""))) < 285 or min(len(str(res[f["id"]].get(k, ""))) for k in ("en", "de")) < 225)]
                if cortas and time.time() < fin + 60:
                    r4 = insistir(ALARGA.format(textos=json.dumps([{"id": f["id"], "nombre": f["nombre"], "es": str(res[f["id"]].get("es", "")), "web": f["txt"][:3000]} for f in cortas], ensure_ascii=False)), fin, len(cortas) == 1)
                    for x in (r4[1] if r4 else []):
                        i = int(x["id"]) if isinstance(x, dict) and str(x.get("id", "")).isdigit() else 0
                        if not any(f["id"] == i for f in cortas):
                            continue
                        n = lengua.arregla(str(x.get("es", "")))
                        if len(n) >= 285 and all(len(str(x.get(k, ""))) >= 225 for k in ("en", "de")) and not lengua.faltas(n, webs[i]):
                            res[i].update({"es": n, "en": str(x["en"]), "de": str(x["de"])})
                            CUENTA["cortas completadas"] += 1
                        else:
                            CUENTA["cortas que siguen cortas"] += 1
                cambiar = [f for f in g if f["id"] in res and not res[f["id"]].get("mal") and
                           (tres(str(res[f["id"]].get("es", "")), f["nombre"]) in vistos or mal_inicio(f, str(res[f["id"]].get("es", ""))))]
                if cambiar:
                    fr = {f["id"]: re.split(r"(?<=[.!?])\s", str(res[f["id"]]["es"]).strip(), maxsplit=1) for f in cambiar}
                    r3 = insistir(OTRA_FRASE.format(gastados=gastados, frases=json.dumps([{"id": f["id"], "nombre": f["nombre"], "poblacion": f.get("ciudad") or "", "frase": fr[f["id"]][0], "empieza": ARRANQUES[(f["id"] + 3) % len(ARRANQUES)]} for f in cambiar], ensure_ascii=False)), fin, len(cambiar) == 1)
                    for x in (r3[1] if r3 else []):
                        i = int(x["id"]) if isinstance(x, dict) and str(x.get("id", "")).isdigit() else 0
                        f = next((q for q in cambiar if q["id"] == i), None)
                        n = str((x or {}).get("es", "")).strip() if f else ""
                        if f and 40 <= len(n) <= 220 and tres(n, f["nombre"]) not in vistos and not mal_inicio(f, n) and not lengua.faltas(n, webs[i]):
                            corte = re.match(r"(?s)[^.!?]*[.!?]+(\s*)", str(res[i]["es"]).strip())
                            res[i]["es"] = n + ("\n\n" if corte and "\n" in corte.group(1) else " ") + (fr[i][1] if len(fr[i]) > 1 else "")
                            CUENTA["primera frase cambiada"] += 1
                        else:
                            CUENTA["primera frase igual"] += 1
                    for f in cambiar:   # lo que siga gastado, con la población delante
                        i = f["id"]
                        if tres(str(res[i]["es"]), f["nombre"]) not in vistos:
                            continue
                        n = adelanta(fr[i][0], f["nombre"], f.get("ciudad") or "")
                        if n and tres(n, f["nombre"]) not in vistos and not lengua.faltas(n, webs[i]):
                            res[i]["es"] = n + str(res[i]["es"]).strip()[len(fr[i][0]):]
                            CUENTA["primera frase con la población delante"] += 1
            for f in g:
                x = res.get(f["id"])
                if not r:
                    items.append({"id": f["id"], "estado": "libera"})
                elif not x:
                    items.append({"id": f["id"], "estado": "libera"})
                elif x.get("mal"):
                    items.append({"id": f["id"], "estado": "rechazado", "motivo": "falta: " + x["mal"], "ia": r[0]})
                elif str(x.get("suya", "si")).lower().startswith("no"):
                    # Solo se da por ajena si además ni su teléfono ni su nombre están en lo leído
                    t = re.sub(r"\D", "", f["txt"])
                    suyo = any(re.sub(r"\D", "", n)[-9:] in t for n in f["telefonos"] if len(re.sub(r"\D", "", n)) >= 9) or llano(f["nombre"]) in llano(f["txt"])
                    items.append({"id": f["id"], "estado": "rechazado" if suyo else "ajena", "motivo": "la web parece de otro negocio", "ia": r[0]})
                elif str(x.get("hay", "si")).lower().startswith("no"):
                    items.append({"id": f["id"], "estado": "sin_web", "motivo": "su web no cuenta nada", "ia": r[0]})
                else:
                    es = str(x.get("es", ""))
                    cp, aj = copia(es, f["txt"]), cifras_ajenas(es, f, f["txt"])
                    if cp > 0.15 or aj:
                        items.append({"id": f["id"], "estado": "rechazado", "motivo": "copia de su web" if cp > 0.15 else "cifra que no está en la web", "ia": r[0]})
                    else:
                        items.append({"id": f["id"], "estado": "hecho", "es": es, "en": str(x.get("en", "")), "de": str(x.get("de", "")), "platos": platos_de(x, f["txt"]), "tipo": tipo_de(x, f), "ia": r[0]})
                        CUENTA["con especialidades"] += bool(items[-1]["platos"])
        cod, r = api({"accion": "textos", "items": items})
        e = collections.Counter((r.get("estados") or {}).values()) if cod == 200 else {"sin entregar": len(items)}
        total.update(e)
        mot = collections.Counter(re.sub(r"«.*?»", "", m) for m in (r.get("motivos") or {}).values()) if isinstance(r.get("motivos"), dict) else {}
        c.log("Lote de {}: {} {}".format(len(fichas), dict(e), dict(mot) or ""))
        if cod != 200:
            c.log("   HTTP", cod, str(r.get("error", ""))[:80])
            time.sleep(20)
    c.log("TOTAL:", dict(total), "·", dict(CUENTA))
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
