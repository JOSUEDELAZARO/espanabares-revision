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
    CADENA += [("gemini", m, c.GEMINI) for m in ("gemini-3.5-flash", "gemini-3.5-flash-lite")]
for k in (c.GROQ, GROQ2):
    if k:
        CADENA += [("groq", "openai/gpt-oss-120b", k)]   # nada de modelos pequeños: escriben con giros que no son de aquí (12/12/2026)
FUERA = set()
CUENTA = collections.Counter()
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
- No pongas teléfonos, correos, direcciones web, precios, horarios, ofertas, fechas, vacantes ni el nombre de artistas o actuaciones de la programación: ya salen en la ficha o caducan.
- Nada de muertes, herencias, traspasos, pleitos ni vida privada.
- No llames «bar» a lo que no lo es: usa su tipo.

CASTELLANO DE ESPAÑA, IMPECABLE (es clave)
- Ortografía y gramática sin una sola falta: tildes, concordancias, régimen de los verbos, puntuación. Solo palabras que existen.
- Léxico de España, rico y preciso, como el de un buen redactor de gastronomía: «zumo», «camarero», «aparcamiento», «cócteles», «para llevar», «a domicilio», «postres caseros», «brasa», «guiso», «vermú». Nada de americanismos ni de inglés si hay palabra española.
- Ni una palabra suelta en catalán, gallego, inglés o italiano que no sea nombre propio o nombre de un plato; si la web está en otro idioma, tradúcelo.
- No cambies de dueño un dato: el año del edificio no es el de la apertura del negocio, ni los premios de la cadena son del local. Si la web no lo dice claro, no lo pongas.
- Oraciones completas, con su verbo, también la primera: nunca un rótulo («Madre Auga, cafetería en Cortegada.»), sino una frase («Madre Auga es una cafetería de Cortegada que…», «En Cortegada, junto al Miño, Madre Auga sirve…»).
- La comida del mediodía es «la comida» (en España «almuerzo» suena a otra cosa).
- Frases naturales, de persona: sin gerundios encadenados («ofreciendo», «destacando», «permitiendo»), sin pasivas de folleto y sin calcos del inglés.

PARA QUE LO ENCUENTREN (Google y los buscadores con IA)
- La PRIMERA FRASE es la que enseñan Google y las IA: sola tiene que decir qué es (su tipo o su cocina), cómo se llama y en qué población está, con lo que más lo distingue. Como mucho 150 caracteres, completa, en mayúscula inicial. «Arranque» dice qué rasgo destacar en ella; no es texto para copiar.
- Usa las palabras con las que la gente busca, si la web las respalda: platos con su nombre, tipo de cocina, barrio o zona, y para qué va la gente (menú del día, terraza, grupos, desayunos, sin gluten, junto a la playa…). Una vez cada cosa: repetir palabras o la población para posicionar está prohibido (la población, dos veces como mucho).
- Frases que se entiendan sueltas, con sujeto claro y datos comprobables: una IA debe poder citar cualquiera para responder «¿dónde comer tal plato en tal sitio?». Nada de frases vacías que no contesten a nada.
- Cada local, distinto: cambia el orden, la construcción y lo que se destaca. Nada de muletillas que salen en todas las fichas («La carta incluye», «El establecimiento cuenta con», «El local dispone de», «La propuesta se centra en», «combina tradición y…»): di el plato o el detalle directamente, con verbos variados. Si es una cadena, habla de ESTE local (su calle, su zona), no de la marca en general.
- «es»: entre 400 y 900 caracteres en dos párrafos (sepáralos con \\n\\n): primero qué es y su cocina; después el sitio, el ambiente y los servicios. «en» y «de»: la misma información, escrita como la buscaría un inglés o un alemán que viaja, natural y no palabra por palabra; los nombres de los platos españoles se dejan y, si hace falta, se explican.
- «suya»: "si" si la web es de ese local (o de su grupo y habla de él) y es de hostelería; "no" si es de OTRO negocio, está en venta o no tiene que ver. Con "no", deja los textos vacíos.
- «hay»: "si" si la web da información concreta suficiente; "no" si apenas dice nada. Con "no", deja los textos vacíos.

LOCALES
{locales}

Responde SOLO este JSON: {{"fichas":[{{"id":123,"suya":"si","hay":"si","es":"…","en":"…","de":"…"}}]}}"""

CORRECTOR = """Eres corrector de textos de un directorio de hostelería de España. Te paso {n} descripciones en castellano («es»), inglés («en») y alemán («de»). Devuélvelas corregidas, listas para publicar.

- Castellano de España impecable, con léxico de aquí (nada de americanismos ni de inglés si hay palabra española) y frases naturales: cambia los gerundios encadenados («ofreciendo», «destacando») por frases normales.
- «avisos» es lo que ha encontrado un corrector automático en ese texto: arréglalos todos, salvo los que sean nombres propios o de platos.
- Corrige TODAS las faltas: ortografía, tildes, concordancia («la discotecas»), palabras que no existen («influyencias»), palabras catalanas, gallegas, portuguesas o italianas sueltas dentro del castellano (salvo nombres propios y de platos: «manteiga» es mantequilla, «untáveis» es untables) y artículos mal puestos («la Carrer de Dalt» es «el Carrer de Dalt»).
- Lee cada frase como la leería un filólogo español y rehaz la que suene traducida, se repita o esté mal construida («su fundadora familia» es «la familia fundadora»; «el menú ofrece menús del día» es «hay menú del día»; «saludable… saludables» en la misma frase).
- Corrige lo que no tiene sentido (un plato salado entre los postres, frases cortadas) quitándolo si no se puede arreglar.
- Cambia las muletillas («La carta incluye», «El establecimiento cuenta con», «El local dispone de», «La propuesta se basa en», «destacando por», «combina tradición y modernidad») por frases directas y variadas, y quita las frases que no dicen nada («el ambiente es informal y centrado en la comida»).
- Toda oración lleva verbo: si la primera es un rótulo («Madre Auga, cafetería en Cortegada.»), conviértela en frase.
- La PRIMERA FRASE se queda diciendo qué es, cómo se llama y en qué población está, en 150 caracteres como mucho.
- NO añadas ningún dato, plato, cifra ni adjetivo que no esté. No acortes lo que está bien. Conserva los dos párrafos (\\n\\n).
- «en» y «de» dicen lo mismo que el «es» ya corregido, en inglés y alemán naturales y sin errores de traducción.

TEXTOS
{textos}

Responde SOLO este JSON: {{"fichas":[{{"id":123,"es":"…","en":"…","de":"…"}}]}}"""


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
    partes = [(m.group(1) + " " if m else "") + limpio(h)[:2600]]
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


def cifras_ajenas(texto, f, fuente):
    s = set(re.findall(r"\d+", fuente + " " + json.dumps(f, ensure_ascii=False)))
    return [x for x in re.findall(r"\d+", texto) if x not in s]


def preguntar(prompt):
    """(ia, json) o None si ya no queda ninguna."""
    for prov, modelo, clave in CADENA:
        k = (prov, modelo, clave)
        if k in FUERA:
            continue
        for intento in range(3):
            if prov == "gemini":
                cod, txt = agente.http("https://generativelanguage.googleapis.com/v1beta/models/" + modelo + ":generateContent",
                                       {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                                        "generationConfig": {"temperature": 0.6, "maxOutputTokens": 24000, "responseMimeType": "application/json"}},
                                       {"x-goog-api-key": clave}, timeout=180)
            else:
                cod, txt = agente.http("https://api.groq.com/openai/v1/chat/completions",
                                       {"model": modelo, "temperature": 0.6, "max_tokens": 7000, "messages": [{"role": "user", "content": prompt}]},
                                       {"Authorization": "Bearer " + clave}, timeout=180)
            if cod == 200:
                try:
                    j = json.loads(txt)
                    t = ("".join(p.get("text", "") for p in j["candidates"][0]["content"]["parts"]) if prov == "gemini" else j["choices"][0]["message"]["content"]) or ""
                except Exception:
                    t = ""
                r = agente.json_de(re.sub(r"(?s)<think>.*?</think>", "", t))
                if r and isinstance(r.get("fichas"), list):
                    CUENTA["preguntas " + modelo] += 1
                    time.sleep(5)
                    return modelo, r["fichas"]
                break
            if cod == 429 and not re.search(r"per ?day|\bTPD\b|\bRPD\b", txt, re.I) and intento < 2:
                time.sleep(35)
                continue
            if cod == 503 and intento < 2:
                time.sleep(15)
                continue
            if cod in (401, 403, 404, 413, 429):
                FUERA.add(k)
                c.log("   fuera por hoy:", prov, modelo, "HTTP", cod)
            break
    return None


def main():
    if not c.URL or not c.CLAVE or not CADENA:
        c.log("Faltan secretos")
        sys.exit(1)
    if not lengua.lista():   # sin corrector no se escribe nada
        c.log("El corrector no arranca: no se escribe")
        sys.exit(1)
    fin = time.time() + MINUTOS * 60
    total = collections.Counter()
    while time.time() < fin - 150 and any(k not in FUERA for k in CADENA):
        cod, r = api({"accion": "textos_lote", "n": LOTE})
        fichas = r.get("fichas") or []
        if cod != 200 or not fichas:
            # Si llega una página en vez de datos es el cortafuegos del alojamiento: se deja y lo intenta la pasada siguiente
            c.log("Sin lote:", cod, "el alojamiento ha respondido con una página" if "<html" in str(r.get("error", "")).lower() else str(r.get("error", ""))[:80])
            break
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
        for i in range(0, len(listas), POR_PREGUNTA):
            g = listas[i:i + POR_PREGUNTA]
            loc = "\n\n".join("── id {} ──\nDatos: {}\nArranque: {}\nSu web dice:\n{}".format(
                f["id"], json.dumps({k: v for k, v in f.items() if k in ("nombre", "tipo", "cocina", "direccion", "zona", "ciudad", "provincia", "servicios") and v}, ensure_ascii=False),
                ARRANQUES[f["id"] % len(ARRANQUES)], f["txt"]) for f in g)
            r = preguntar(ENCARGO.format(n=len(g), locales=loc)) if time.time() < fin + 60 else None
            res = {}
            if r:
                for x in r[1]:
                    if isinstance(x, dict) and str(x.get("id", "")).isdigit():
                        res[int(x["id"])] = x
                # Segunda lectura: un corrector repasa faltas, palabras inventadas y muletillas antes de entregar (12/12/2026)
                webs = {f["id"]: " ".join([f["txt"], f["nombre"], f["direccion"], f["zona"], f["ciudad"], f["provincia"]]) for f in g}
                van = [{"id": i, "es": str(x.get("es", "")), "en": str(x.get("en", "")), "de": str(x.get("de", ""))} for i, x in res.items() if i in webs and len(str(x.get("es", ""))) > 200]
                for v in van:
                    v["avisos"] = {k: lengua.avisos(v[k], k, webs[v["id"]]) for k in ("es", "en", "de") if v[k]}
                    CUENTA["avisos del corrector"] += sum(len(a) for a in v["avisos"].values())
                # Sin avisos firmes no hace falta la segunda lectura: se ahorra cupo para otro local
                limpios = [v for v in van if not any("puede ser un nombre" not in a for l in v["avisos"].values() for a in l)]
                CUENTA["limpias a la primera"] += len(limpios)
                van = [v for v in van if v not in limpios]
                r2 = preguntar(CORRECTOR.format(n=len(van), textos=json.dumps(van, ensure_ascii=False))) if van else None
                bien = {int(x["id"]): x for x in (r2[1] if r2 else []) if isinstance(x, dict) and str(x.get("id", "")).isdigit()}
                for v in van:
                    b = bien.get(v["id"])
                    if b and len(str(b.get("es", ""))) >= 0.6 * len(str(v["es"])):
                        res[v["id"]].update({k: str(b.get(k) or v[k]) for k in ("es", "en", "de")})
                        mal = lengua.faltas(res[v["id"]]["es"], webs[v["id"]])
                        CUENTA["con faltas aún" if mal else "corregidas"] += 1
                        if mal:
                            res[v["id"]]["mal"] = "; ".join(mal)[:150]
                    else:
                        del res[v["id"]]   # sin repasar no se publica
                        CUENTA["sin corregir"] += 1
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
                        items.append({"id": f["id"], "estado": "hecho", "es": es, "en": str(x.get("en", "")), "de": str(x.get("de", "")), "ia": r[0]})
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
