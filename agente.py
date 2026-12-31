#!/usr/bin/env python3
"""
Agentes de revisión de fichas de españabares.es (se ejecuta en GitHub Actions).

Tres papeles que se encadenan, sin depender de uno solo:

  1. BUSCADOR  -> busca cada ficha en varios buscadores; si uno corta, pasa al siguiente. Si cortan todos, busca con la
                  herramienta de búsqueda de Groq (browser_search), que es un servicio previsto para esto y entra en la cuenta gratis.
  2. LECTOR    -> una IA lee las páginas y devuelve la ficha corregida. Cadena de IA gratuitas:
                  Gemini (dos modelos) -> Groq -> Cerebras. Si una agota el cupo del día, sigue la siguiente.
  3. REVISOR   -> solo antes de BORRAR o CERRAR una ficha: otra IA, de OTRA empresa, tiene que confirmarlo.

El servidor del sitio (revision_api.php) reparte las fichas, construye el encargo y decide qué se escribe:
aquí no se toca la base de datos ni se aplica nada. Solo librería estándar de Python.

Secretos del repositorio:  API_URL, API_CLAVE, GEMINI_API_KEY  y, opcionales, GROQ_API_KEY y CEREBRAS_API_KEY.
En los registros públicos de GitHub solo se escribe el número de ficha y lo que pasó: nada de datos ni claves.
"""
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

import lengua

API_URL = os.environ.get("API_URL", "").strip()
API_CLAVE = os.environ.get("API_CLAVE", "").strip()
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GROQ_KEY = os.environ.get("GROQ_API_KEY", "").strip()
CEREBRAS_KEY = os.environ.get("CEREBRAS_API_KEY", "").strip()
MINUTOS = float(os.environ.get("MINUTOS", "25"))
LOTE = int(os.environ.get("LOTE", "5"))

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"

# Cadena de IA: (proveedor, modelo). Cada modelo de Gemini tiene su propio cupo diario.
CADENA = []
if GEMINI_KEY:
    for m in os.environ.get("GEMINI_MODELOS", "gemini-3.5-flash,gemini-3.5-flash-lite").split(","):
        if m.strip():
            CADENA.append(("gemini", m.strip()))
if GROQ_KEY:
    for m in os.environ.get("GROQ_MODELOS", "qwen/qwen3.8-27b,openai/gpt-oss-120b").split(","):
        if m.strip():
            CADENA.append(("groq", m.strip()))
if CEREBRAS_KEY:
    for m in os.environ.get("CEREBRAS_MODELOS", "gpt-oss-120b,llama-3.3-70b").split(","):
        if m.strip():
            CADENA.append(("cerebras", m.strip()))

# Modelos de Groq que traen buscador propio. El 20b primero: no gasta el cupo del 120b, que hace falta para leer.
BUSCADORES_IA = [m.strip() for m in os.environ.get("GROQ_BUSCADORES", "openai/gpt-oss-20b").split(",") if m.strip()] if GROQ_KEY else []

# Reparto del 13/12/2026: el 120b de Groq es del escritor, aquí solo confirma bajas. Los modelos pequeños corrigen datos, no escriben textos.
SOLO_CONFIRMA = {("groq", "openai/gpt-oss-120b")}
ESCRIBEN = ("gemini",)
TEXTOS = ("Texto ES", "Texto EN", "Texto DE")
CORRECTOR = False  # lo pone main() si LanguageTool arranca

AGOTADOS = set()  # (proveedor, modelo) que han dicho «se acabó el cupo» en esta ejecución


def log(*a):
    print(*a, flush=True)


# ─────────────────────────────── red ───────────────────────────────

def http(url, datos=None, cabeceras=None, timeout=60, metodo=None):
    """Devuelve (código, texto). Nunca lanza por un error HTTP."""
    cab = {"User-Agent": UA}
    cab.update(cabeceras or {})
    cuerpo = None
    if datos is not None:
        cuerpo = json.dumps(datos, ensure_ascii=False).encode("utf-8")
        cab.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=cuerpo, headers=cab, method=metodo)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(2_000_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        try:
            return e.code, e.read(200_000).decode("utf-8", "replace")
        except Exception:
            return e.code, ""
    except Exception as e:
        return 0, str(e)


def api(datos):
    cod, txt = http(API_URL, datos, {"Authorization": "Bearer " + API_CLAVE, "X-Revision-Clave": API_CLAVE}, timeout=120)
    try:
        return cod, json.loads(txt)
    except Exception:
        return cod, {"error": txt[:200]}


# ─────────────────────────────── 1. BUSCADOR ───────────────────────────────

FUERA = re.compile(
    r"(brave\.(com|app)|duckduckgo\.|bing\.(com|net)|mojeek\.|microsoft\.|msn\.com|google\.|gstatic|googleapis|"
    r"youtube\.com|wikipedia\.org|wikimedia|hackerone|mastodon\.|buttondown\.|substack\.com|"
    r"apple\.com|play\.google|w3\.org|schema\.org|"
    r"glovo|justeat|just-eat|ubereats|deliveroo|"
    r"\.(png|jpe?g|webp|gif|svg|css|js|ico|woff2?)(\?|$))", re.I)
ADMIN = re.compile(
    r"(\.gob\.es|\.gva\.es|\.gencat\.cat|\.xunta\.(gal|es)|juntadeandalucia\.es|\.jcyl\.es|\.carm\.es|\.caib\.es|"
    r"\.euskadi\.eus|\.navarra\.es|\.aragon\.es|larioja\.org|\.asturias\.es|\.cantabria\.es|\.madrid\.org|"
    r"castillalamancha\.es|juntaex\.es|gobiernodecanarias\.org|ayuntamiento|ayto|ajuntament|concello|udala|"
    r"cabildo|diputacion|diputacio|mancomunidad)", re.I)


def _enlaces(h):
    urls = []
    # DuckDuckGo esconde el destino en uddg=
    for m in re.finditer(r"uddg=([^&\"']+)", h):
        urls.append(urllib.parse.unquote(m.group(1)))
    for m in re.finditer(r"(?:href=|url:)\"(https?://[^\"\s]+)\"", h, re.I):
        urls.append(html.unescape(m.group(1)))
    return urls


def _filtrar(urls, maximo=8):
    vistos, out = set(), []
    for u in urls:
        if FUERA.search(u) or ADMIN.search(u):
            continue
        host = urllib.parse.urlparse(u).netloc.lower()
        if not host or "espaabares" in host or "españabares" in host:
            continue
        # tripadvisor.es, .fr y .com son la misma página: cuenta el nombre, no el país
        partes = [x for x in host.split(".") if x not in ("www", "es", "com", "net", "org", "co", "uk", "fr", "de", "it", "au", "za", "en")]
        marca = partes[-1] if partes else host
        if marca in vistos:
            continue
        vistos.add(marca)
        out.append(u)
        if len(out) >= maximo:
            break
    return out


MOTORES = [
    ("brave", lambda q: "https://search.brave.com/search?source=web&q=" + urllib.parse.quote(q)),
    ("duckduckgo", lambda q: "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote(q)),
    ("bing", lambda q: "https://www.bing.com/search?setlang=es&cc=ES&q=" + urllib.parse.quote(q)),
    ("mojeek", lambda q: "https://www.mojeek.com/search?q=" + urllib.parse.quote(q)),
]
CORTADOS = {}  # motor -> hora hasta la que no se usa


def buscar_ia(f):
    """Búsqueda con Groq. Devuelve (urls, notas, fiable). Las direcciones salen de los resultados de la herramienta, no de lo
    que escribe el modelo: las páginas se leen después aquí, como con cualquier otro buscador."""
    q = ("Busca en internet este negocio español: «{}», {} {} {}. Teléfono {}. Dime qué es, si es un local de hostelería, si sigue "
         "abierto, y las direcciones (URL) de su web, sus redes y las páginas donde aparece. Solo lo que veas en las páginas y solo "
         "de ESE local (misma calie, población o teléfono); si hay otro negocio con el mismo nombre en otro sitio, dilo aparte. Máximo 150 palabras."
         ).replace("calie", "calle").format(f["nombre"], f["direccion"], f["ciudad"], f["provincia"], " ".join(f.get("telefonos", [])) or "desconocido")
    for modelo in BUSCADORES_IA:
        if ("busca", modelo) in AGOTADOS:
            continue
        cuerpo = {"model": modelo, "messages": [{"role": "user", "content": q}], "tools": [{"type": "browser_search"}],
                  "tool_choice": "required", "reasoning_effort": "low", "temperature": 0.2, "max_completion_tokens": 1200}
        for intento in (1, 2):
            cod, txt = http("https://api.groq.com/openai/v1/chat/completions", cuerpo, {"Authorization": "Bearer " + GROQ_KEY}, timeout=120)
            if cod == 429 and intento == 1 and re.search(r"per minute|TPM|RPM", txt):
                time.sleep(45)
                continue
            break
        if cod == 429:
            AGOTADOS.add(("busca", modelo))
            log("   búsqueda de Groq sin cupo:", modelo)
            continue
        if cod != 200:
            log("   búsqueda de Groq", modelo, "HTTP", cod, motivo_error(txt))
            continue
        m = ((json.loads(txt).get("choices") or [{}])[0].get("message") or {})
        crudo = json.dumps(m.get("executed_tools") or [], ensure_ascii=False)
        urls = _filtrar([u.rstrip(".,;)]\\") for u in re.findall(r"https?://[^\s\"'<>\\【】]+", crudo)])
        return urls, (m.get("content") or "")[:1800], bool(m.get("executed_tools"))
    return [], "", False


def motivo_error(txt):
    """El tipo de error de una IA, sin datos (los registros de GitHub son públicos)."""
    try:
        e = json.loads(txt).get("error") or {}
        return str(e.get("code") or e.get("status") or e.get("type") or "")[:60]
    except Exception:
        return ""


class BuscadorCortado(Exception):
    """Los buscadores no contestan: no es lo mismo que «no hay nada en internet»."""


RED = re.compile(r"^https?://(?:[a-z0-9-]+\.)*(facebook|instagram)\.com/", re.I)
REDES = {}   # lo último que ha devuelto el buscador: dirección de la red -> su título y su resumen


def _redes(h):
    """Los Facebook e Instagram de una página de resultados, con el texto que los acompaña: la red no se deja leer, pero su título dice de quién es."""
    marcas = [(m.start(), html.unescape(urllib.parse.unquote(m.group(1) or m.group(2)))) for m in
              re.finditer(r"uddg=([^&\"']+)|href=\"(https?://[^\"\s]+)\"", h, re.I)]
    out = {}
    for i, (p, u) in enumerate(marcas):
        if not RED.match(u):
            continue
        fin = next((q for q, v in marcas[i + 1:] if v != u and urllib.parse.urlparse(v).netloc != urllib.parse.urlparse(u).netloc), p + 3000)
        t = re.sub(r"(?is)<(script|style|svg)[^>]*>.*?</\1>", " ", h[p:min(fin, p + 3000)])
        t = re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)^[^>]*>|<[^>]+>|<[^>]*$", " ", t))).strip()
        if len(t) > len(out.get(u, "")):
            out[u] = t[:600]
    return out


def buscar(q):
    """Prueba los buscadores por turno. Devuelve (motor, [urls], fiable). «fiable» dice si Brave o DuckDuckGo han
    contestado de verdad: sin eso, una lista vacía solo significa que nos han cortado (Bing y Mojeek responden 200
    con una página de captcha)."""
    fiable = False
    for nombre, hacer in MOTORES:
        if CORTADOS.get(nombre, 0) > time.time():
            continue
        cod, h = http(hacer(q), cabeceras={"Accept-Language": "es-ES,es;q=0.9"}, timeout=20)
        if cod in (403, 429, 202) or cod == 0:
            CORTADOS[nombre] = time.time() + 300  # cinco minutos de descanso para ese buscador
            continue
        if cod != 200:
            continue
        # 31/12/2026 · La página de bloqueo de Mojeek trae sus propios enlaces (su blog, su boletín) y se tomaban por resultados: la búsqueda
        # quedaba como «hecha, no hay nada» y la ficha se daba por perdida (Gato Bar, Kodiak y miles más). Un bloqueo no es una respuesta.
        if nombre not in ("brave", "duckduckgo") and re.search(r"captcha|complete this challenge|unusual traffic", h, re.I):
            CORTADOS[nombre] = time.time() + 300
            continue
        res = _filtrar(_enlaces(h))
        REDES.clear()
        REDES.update(_redes(h))
        if res:
            time.sleep(15)  # sin prisa: a ráfagas nos cortan
            return nombre, res, True
        if re.search(r"captcha|unusual traffic|are you (a )?human|anomaly", h, re.I):
            CORTADOS[nombre] = time.time() + 300  # pide una comprobación: no es «no hay nada», es que hay que parar
            continue
        if nombre in ("brave", "duckduckgo"):
            fiable = True
    return "", [], fiable


def esperar_buscador(fin):
    """Duerme hasta que vuelva el primer buscador (o hasta que se acabe la vuelta)."""
    vuelve = min(CORTADOS.get(n, 0) for n in ("brave", "duckduckgo"))
    seg = max(20, min(vuelve, fin) - time.time())
    log("   buscadores cortados: espero {} s".format(int(seg)))
    time.sleep(seg)


# ─────────────────────────────── lectura de páginas ───────────────────────────────

def leer(url, maximo=2500):
    cod, h = http(url, cabeceras={"Accept-Language": "es-ES,es;q=0.9"}, timeout=15)
    if cod != 200 or not h:
        return ""
    h = re.sub(r"(?is)<(script|style|noscript|svg|head)[^>]*>.*?</\1>", " ", h)
    t = html.unescape(re.sub(r"(?s)<[^>]+>", " ", h))
    t = re.sub(r"\s+", " ", t).strip()
    return t[:maximo] if len(t) > 200 else ""


def bloque_fuentes(f, busca, textos, presupuesto):
    partes = []
    if f["urls"]:
        partes.append("LEE estas páginas, que son las de la propia ficha:\n" + "\n".join(f["urls"]))
    if busca:
        partes.append("Y estos resultados de una búsqueda por su nombre y población. OJO: pueden ser de OTRO negocio con "
                      "un nombre parecido o de otra población; usa solo los que coincidan en nombre Y dirección o población, "
                      "y descarta el resto:\n" + "\n".join(busca))
    if textos:
        trozo, usado = [], 0
        for u, t in textos.items():
            if usado >= presupuesto:
                break
            t = t[: max(0, presupuesto - usado)]
            usado += len(t)
            trozo.append("--- " + u + "\n" + t)
        partes.append("TEXTO DE ESAS PÁGINAS (extraído, puede estar incompleto):\n" + "\n".join(trozo))
    return "\n".join(partes)


# ─────────────────────────────── 2. LECTOR: las IA ───────────────────────────────

class Cupo(Exception):
    pass


def preguntar(prov, modelo, prompt, urls):
    """Devuelve (texto, [urls leídas por la propia IA]). Lanza Cupo si se acabó el cupo de ese modelo."""
    if prov == "gemini":
        cuerpo = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "tools": [{"url_context": {}}] if urls else [],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 8192},
        }
        cod, txt = http("https://generativelanguage.googleapis.com/v1beta/models/" + modelo + ":generateContent",
                        cuerpo, {"x-goog-api-key": GEMINI_KEY}, timeout=120)
        if cod == 429:
            raise Cupo()
        if cod != 200:
            log("   ", modelo, "HTTP", cod, motivo_error(txt))
            return "", []
        j = json.loads(txt)
        c = (j.get("candidates") or [{}])[0]
        texto = "".join(p.get("text", "") for p in (c.get("content") or {}).get("parts", []))
        leidas = []
        meta = (c.get("urlContextMetadata") or c.get("url_context_metadata") or {})
        for u in meta.get("urlMetadata", meta.get("url_metadata", [])):
            st = str(u.get("urlRetrievalStatus", u.get("url_retrieval_status", "")))
            ur = u.get("retrievedUrl", u.get("retrieved_url", ""))
            if ur and "SUCCESS" in st:
                leidas.append(ur)
        return texto, leidas
    base = {"groq": "https://api.groq.com/openai/v1/chat/completions",
            "cerebras": "https://api.cerebras.ai/v1/chat/completions"}[prov]
    clave = {"groq": GROQ_KEY, "cerebras": CEREBRAS_KEY}[prov]
    cuerpo = {"model": modelo, "temperature": 0.2, "max_tokens": 6000,
              "messages": [{"role": "user", "content": prompt}]}
    cod, txt = http(base, cuerpo, {"Authorization": "Bearer " + clave}, timeout=120)
    if cod == 429:
        # Groq distingue «espera un minuto» de «se acabó el día»: si es por minuto, se espera y se reintenta una vez
        if "per minute" in txt or "TPM" in txt or "RPM" in txt:
            time.sleep(40)
            cod, txt = http(base, cuerpo, {"Authorization": "Bearer " + clave}, timeout=120)
        if cod == 429:
            raise Cupo()
    if cod != 200:
        log("   ", modelo, "HTTP", cod, motivo_error(txt))
        return "", []
    j = json.loads(txt)
    return ((j.get("choices") or [{}])[0].get("message") or {}).get("content") or "", []


def json_de(t):
    t = re.sub(r"^```(?:json)?|```$", "", t or "", flags=re.M)
    a, z = t.find("{"), t.rfind("}")
    if a < 0 or z < a:
        return None
    try:
        return json.loads(t[a:z + 1])
    except Exception:
        return None


def disponibles(excepto=None):
    return [(p, m) for p, m in CADENA if (p, m) not in AGOTADOS and p != excepto]


def lectoras():
    return [k for k in disponibles() if k not in SOLO_CONFIRMA]


def cuidar_textos(prov, modelo, f, j, textos):
    """Un texto solo se entrega si lo escribe una IA buena y pasa el corrector. Si no, se quitan los tres idiomas: el servidor deja
    los que había y el escritor los hará. Devuelve qué ha pasado, para el registro."""
    if not any(str(j.get(k) or "").strip() for k in TEXTOS):
        return "sin texto"
    que = "texto ok"
    if prov not in ESCRIBEN or not CORRECTOR:
        que = "texto no entregado"
    else:
        fuente = " ".join(list(textos.values()) + [f["nombre"], f.get("direccion", ""), f["ciudad"], f["provincia"], str(j.get("Nombre", "")), str(j.get("Dirección", ""))])
        try:
            if lengua.faltas(str(j.get("Texto ES") or ""), fuente):
                t = {"id": 1, "es": str(j.get("Texto ES") or ""), "en": str(j.get("Texto EN") or ""), "de": str(j.get("Texto DE") or "")}
                t["avisos"] = {k: lengua.avisos(t[k], k, fuente) for k in ("es", "en", "de") if t[k]}
                r, _ = preguntar(prov, modelo, lengua.CORRECTOR.format(n=1, textos=json.dumps([t], ensure_ascii=False)), [])
                b = ((json_de(r) or {}).get("fichas") or [{}])[0]
                if len(str(b.get("es") or "")) >= 0.6 * len(t["es"]) and not lengua.faltas(str(b["es"]), fuente):
                    j.update({"Texto ES": b["es"], "Texto EN": b.get("en") or t["en"], "Texto DE": b.get("de") or t["de"]})
                    que = "texto corregido"
                else:
                    que = "texto con faltas, no entregado"
        except Cupo:
            AGOTADOS.add((prov, modelo))
            que = "texto sin corregir, no entregado"
        except Exception as e:
            que = "texto no entregado (" + type(e).__name__ + ")"
    if "no entregado" in que:
        for k in TEXTOS:
            j.pop(k, None)
    return que


def responder(prompt_base, fuentes_corto, fuentes_largo, urls, excepto=None):
    """Recorre la cadena hasta que una IA devuelve un JSON. Devuelve (prov, modelo, texto, json, leidas) o None."""
    for prov, modelo in (disponibles(excepto) if excepto else lectoras()):
        bloque = fuentes_largo if prov == "gemini" else fuentes_corto
        try:
            texto, leidas = preguntar(prov, modelo, prompt_base.replace("{{FUENTES}}", bloque), urls)
        except Cupo:
            AGOTADOS.add((prov, modelo))
            log("   cupo agotado:", prov, modelo)
            continue
        except Exception as e:
            log("   fallo", prov, modelo, type(e).__name__)
            continue
        j = json_de(texto)
        if j:
            return prov, modelo, texto, j, leidas
    return None


# ─────────────────────────────── 3. REVISOR ───────────────────────────────

def confirmar(f, rev, fuentes_corto, fuentes_largo, urls, prov_lector):
    q = ("Eres un verificador. Con lo que digan las páginas de abajo (NO de memoria), dime si el negocio «{n}» de {c} ({p}){d} "
         "es un local de hostelería abierto al público (bar, restaurante, cafetería, pub, heladería, pizzería… donde se come o se bebe) "
         "y si ha cerrado definitivamente. NO son hostelería, aunque el directorio los llame «restaurante» o «bar»: bancos y cajas, aseguradoras, "
         "oficinas, comedores de empresa o de colegio, bancos de alimentos, locutorios, tiendas y supermercados, gasolineras, gimnasios, talleres, "
         "agencias de viajes o de despedidas; un club o un alojamiento, solo «si» cuando las páginas digan que tiene bar o restaurante abierto a "
         "cualquiera.\n{{{{FUENTES}}}}\n"
         "Responde SOLO este JSON: {{\"hosteleria\": \"si\" | \"no\" | \"nose\", \"cerrado_definitivamente\": \"si\" | \"no\" | \"nose\", "
         "\"prueba\": \"https://… página que lo demuestra\"}}. «cerrado_definitivamente» solo «si» si una fuente fiable lo dice expresamente."
         ).format(n=f["nombre"], c=f["ciudad"], p=f["provincia"], d=(", " + f["direccion"]) if f["direccion"] else "")
    r = responder(q, fuentes_corto, fuentes_largo, urls, excepto=prov_lector)
    if not r:
        return None
    prov, modelo, _, j, _ = r
    return {"proveedor": prov, "modelo": modelo, "hosteleria": str(j.get("hosteleria", "")),
            "cerrado": str(j.get("cerrado_definitivamente", "")), "prueba": str(j.get("prueba", ""))}


def mismo_local(f, textos):
    """¿Alguna página leída es de verdad la de ESTE local? Solo cuenta su teléfono: el 11/12 dos restaurantes se borraron
    por la web de otro negocio que se llamaba parecido."""
    tels = [re.sub(r"\D", "", str(t))[-9:] for t in f.get("telefonos", [])]
    tels = [t for t in tels if len(t) == 9]
    juntos = [re.sub(r"[\s.\-()/]", "", t) for t in textos.values()]
    return any(t in x for t in tels for x in juntos)


HOSTELERIA = re.compile(r"\b(restaurantes?|restaurants?|restauraci[oó]n|bar|bares|caf[eé]s?|cafeter[ií]as?|coffee|carta|men[uú]s? del d[ií]a|men[uú]s? degustaci[oó]n|"
                        r"cocina|cuina|sukaldea|platos|tapas|raciones|pinchos|pintxos|pizzas?|pizzer[ií]as?|cervezas?|cervecer[ií]a|taberna|tasca|mes[oó]n|"
                        r"comidas?|cenas?|gastron[a-zóo]+|gastrobar|copas|c[oó]ctel(es|er[ií]a)?|cocktails?|pub|discoteca|helader[ií]a|helados|churros|churrer[ií]a|"
                        r"asador|brasa|marisquer[ií]a|mariscos|arroces|paellas?|hamburgues(a|as|er[ií]a)|burgers?|kebab|sushi|bocadillos|vinos|sidrer[ií]a|bodega|terraza|men[uú]s)\b", re.I)


def _llano(s):
    s = unicodedata.normalize("NFD", (s or "").lower())
    return " ".join(re.sub(r"[^a-z0-9]+", " ", "".join(c for c in s if unicodedata.category(c) != "Mn")).split())


def es_de_este_local(f, texto):
    """¿Esta página habla de ESTE local? Su teléfono, o su población junto a su calle o a su código postal."""
    if mismo_local(f, {"x": texto}):
        return True
    t = " " + _llano(texto) + " "
    ciudad = _llano(re.sub(r"\(.*?\)", "", f.get("ciudad", "")))
    if not ciudad or " " + ciudad + " " not in t:
        return False
    if f.get("codpos") and " " + f["codpos"] + " " in t:
        return True
    # 30/12/2026 · bastaba UNA palabra de la calle: «Manila» de la calle Pedro Villar (Madrid) se quedaba con la web de «Manila» de Leganés. Ahora, la calle
    # entera y seguida; y si la página da códigos postales de la provincia y ninguno es el suyo, no es él.
    cp = str(f.get("codpos") or "")
    if len(cp) == 5 and re.search(r"(?<!\d)" + cp[:2] + r"\d{3}(?!\d)", texto or ""):
        return False
    calle = _sin_via(_llano(re.split(r"[,\d]", str(f.get("direccion") or ""), maxsplit=1)[0]))
    return len(calle.replace(" ", "")) > 3 and " " + calle + " " in " " + _sin_via(t) + " "


VIAS = set("calle carrer cl c kalea kale rua avenida avda avinguda av plaza placa praza plza pza pl paseo passeig pg carretera ctra camino cami local bajo de del d la las el los les l s n numero es sa ses i y e".split())


def _sin_via(s):
    return " ".join(x for x in s.split() if x not in VIAS)


def clave_url(u):
    return re.sub(r"^https?://(www\.)?|/+$", "", str(u or "").strip().lower())


def quitar_ajenas(f, j, textos):
    """La IA solo puede AÑADIR una web, unas redes o una ficha de otra página si se comprueba que son de este local. El 12/12/2026
    casi todas las dudosas llevaban la web de otro negocio con el mismo nombre. Lo que no se comprueba se queda como estaba."""
    ya = {clave_url(u) for u in f["urls"]}
    buenas = {u: x for u, x in textos.items() if es_de_este_local(f, x)}
    enlaces = None
    fuera = 0
    for k in ("Web", "Instagram", "Facebook", "TikTok", "TheFork", "Tripadvisor", "Reservas", "Google Maps"):
        v = str(j.get(k) or "").strip()
        if not v.lower().startswith("http") or clave_url(v) in ya:
            continue
        if any(clave_url(u) == clave_url(v) for u in buenas):
            continue
        if k == "Web" and es_de_este_local(f, leer(v, 20000)):
            continue
        if k != "Web":  # las redes casi nunca se dejan leer: valen si las enlaza una página comprobada del local
            if enlaces is None:
                enlaces = " ".join(http(u, timeout=15)[1].lower() for u in list(buenas)[:3])
            if clave_url(v) and clave_url(v) in enlaces:
                continue
        j.pop(k, None)
        fuera += 1
    return fuera


def web_ajena(f):
    """La web de la ficha se abre bien, no habla de hostelería y no menciona ni el teléfono ni la población: es de otro."""
    u = f.get("web") or ""
    if not re.match(r"https?://", u, re.I):
        u = "https://" + u if re.match(r"[a-z0-9.-]+\.[a-z]{2,}", u, re.I) else ""
    if not u:
        return False
    t = leer(u, 20000)
    # una sola palabra suelta no basta: las tiendas de muebles venden «cocinas» y «sillas de terraza»
    if len(t) < 400 or len({m.group(0).lower() for m in HOSTELERIA.finditer(t)}) >= 2 or mismo_local(f, {"x": t}):
        return False
    ciudad = _llano(re.sub(r"\(.*?\)", "", f.get("ciudad", "")))
    return not (ciudad and " " + ciudad + " " in " " + _llano(t) + " ")


GRAVES = ("no es hosteleria", "no es hostelería", "cerrada definitivamente")


def procesar(f):
    q = " ".join(x for x in (f["nombre"], f["ciudad"], f["provincia"]) if x)
    motor, busca, fiable = buscar(q)
    busca = [u for u in busca if u not in f["urls"]]
    notas = ""
    if not busca and not fiable:  # los buscadores han cortado: se busca con Groq
        busca, notas, fiable = buscar_ia(f)
        busca = [u for u in busca if u not in f["urls"]]
        motor = "groq" if fiable else motor
    todas = f["urls"] + busca
    if not todas and not fiable:
        raise BuscadorCortado()  # se libera sin gastar intento
    if not todas:
        api({"accion": "resultado", "id": f["id"], "estado": "sin_fuentes", "nota": "ni páginas en la ficha ni resultados en los buscadores"})
        return "sin_fuentes"
    textos = {}
    for u in todas[:8]:
        t = leer(u)
        if t:
            textos[u] = t
    if notas:
        textos_ia = dict(textos)
        textos_ia["(resumen del buscador: es una pista, NO una fuente; no copies de aquí un dato que no salga en las páginas)"] = notas
    else:
        textos_ia = textos
    corto = bloque_fuentes(f, busca, textos_ia, 6000)
    largo = bloque_fuentes(f, busca, textos_ia, 15000)
    r = responder(f["prompt"], corto, largo, todas[:15])
    if not r:
        return None  # sin IA disponible: la ficha se libera
    prov, modelo, texto, j, leidas = r
    leidas = list(dict.fromkeys(leidas + list(textos.keys())))
    quitadas = quitar_ajenas(f, j, textos)
    que = cuidar_textos(prov, modelo, f, j, textos)
    texto = json.dumps(j, ensure_ascii=False)
    datos = {"accion": "resultado", "id": f["id"], "estado": "hecha", "proveedor": prov, "modelo": modelo,
             "texto": texto, "leidas": leidas, "web_ajena": web_ajena(f)}
    rev = str(j.get("Revisión", j.get("Revision", ""))).strip().lower()
    if rev in GRAVES:
        c = confirmar(f, rev, corto, largo, todas[:15], prov)
        if c:
            c["mismo_local"] = mismo_local(f, textos)
            datos["confirmacion"] = c
    cod, resp = api(datos)
    return "{} ({} {}, {}, {}, {}{}{}) -> {}".format(resp.get("estado", cod), prov, modelo, que, motor or "sin búsqueda", len(leidas),
                                               ", {} enlaces sin comprobar fuera".format(quitadas) if quitadas else "",
                                               ", web ajena" if datos["web_ajena"] else "", resp.get("revision", ""))


def main():
    if not API_URL or not API_CLAVE:
        log("Faltan los secretos API_URL y API_CLAVE")
        sys.exit(1)
    if not CADENA:
        log("No hay ninguna clave de IA (GEMINI_API_KEY, GROQ_API_KEY o CEREBRAS_API_KEY)")
        sys.exit(1)
    log("IA disponibles:", ", ".join(p + " " + m for p, m in CADENA))
    # Solo la longitud (nunca la clave): la del servidor tiene 64 caracteres hexadecimales
    log("Clave del servidor: {} caracteres{}".format(len(API_CLAVE), "" if re.fullmatch(r"[0-9a-f]{64}", API_CLAVE) else " (NO es una clave válida: revisa el secreto API_CLAVE)"))
    global CORRECTOR
    CORRECTOR = lengua.lista()
    log("Corrector de castellano:", "en marcha" if CORRECTOR else "NO arranca: se corrigen datos, pero no se toca ningún texto")
    fin = time.time() + MINUTOS * 60
    hechas = 0
    while time.time() < fin and lectoras():
        cod, lote = api({"accion": "lote", "n": LOTE})
        if cod != 200:
            log("El servidor no da lote:", cod, str(lote.get("error", ""))[:80])
            break
        fichas = lote.get("fichas") or []
        if not fichas:
            log("No quedan fichas pendientes.")
            break
        cortadas = 0
        for f in fichas:
            if time.time() >= fin or not lectoras():
                api({"accion": "resultado", "id": f["id"], "estado": "libera"})
                continue
            try:
                r = procesar(f)
            except BuscadorCortado:
                api({"accion": "resultado", "id": f["id"], "estado": "libera"})
                log("#{} vuelve a la cola: sin web y sin buscador".format(f["id"]))
                cortadas += 1
                continue
            except Exception as e:
                r = None
                log("#{} fallo inesperado {}".format(f["id"], type(e).__name__))
            if r is None:
                api({"accion": "resultado", "id": f["id"], "estado": "libera"})
                log("#{} vuelve a la cola".format(f["id"]))
            else:
                hechas += 1
                log("#{} {}".format(f["id"], r))
        if cortadas == len(fichas) and time.time() < fin:
            esperar_buscador(fin)
    log("Fichas tratadas en esta vuelta:", hechas, "· cupos agotados:", ", ".join(p + " " + m for p, m in AGOTADOS) or "ninguno")


if __name__ == "__main__":
    main()
