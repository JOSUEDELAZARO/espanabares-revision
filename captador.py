#!/usr/bin/env python3
"""
Captador de españabares.es (se ejecuta en GitHub Actions). El primero de los tres encargados: captar -> revisar -> enviar.

Pide al servidor fichas a las que les faltan datos y los trae de la web del PROPIO local:

  modo web    fichas con web      -> precio (de su carta), redes, teléfono, punto del mapa y correo
  modo busca  fichas sin web      -> 1) prueba los dominios que podría tener  2) buscadores  3) búsqueda de Groq
  modo dom2   fichas sin web      -> solo dominios: las formas del nombre que no se probaron la primera vez (30/12/2026)
              Una web solo se da por buena si en ella sale el teléfono del local, o su nombre con su calle o su código postal.

Casi todo se hace sin IA. La IA (Gemini) solo lee cartas que son una foto o un PDF escaneado, y Groq solo busca.
No inventa: si la carta no da para calcular el precio, se queda sin precio. El servidor solo rellena lo vacío.

Secretos: API_URL, API_CLAVE y, opcionales, CAPTA_GEMINI_API_KEY y CAPTA_GROQ_API_KEY (cuentas propias del captador).
En los registros de GitHub (públicos) solo salen recuentos.
"""
import base64
import collections
import faulthandler
import concurrent.futures as cf
import html
import io
import json
import os
import re
import socket
import ssl
import statistics
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser

import horario
import platos
import agente  # búsqueda y utilidades compartidas con la revisión

try:
    import pypdf
except Exception:
    pypdf = None

URL = re.sub(r"revision_api\.php.*$", "captador_api.php", os.environ.get("API_URL", "").strip())
CLAVE = os.environ.get("API_CLAVE", "").strip()
GEMINI = os.environ.get("CAPTA_GEMINI_API_KEY", "").strip()
GROQ = os.environ.get("CAPTA_GROQ_API_KEY", "").strip()
MODO = os.environ.get("MODO", "web")
MINUTOS = float(os.environ.get("MINUTOS", "25"))
HILOS = int(os.environ.get("HILOS", "24"))
LOTE = int(os.environ.get("LOTE", {"web": "150", "dom2": "250"}.get(MODO, "60")))
UA = "EspanaBares/1.0 (+https://www.xn--espaabares-w9a.es; info@xn--espaabares-w9a.es)"
SIN_VERIFICAR = ssl.create_default_context()
SIN_VERIFICAR.check_hostname = False
SIN_VERIFICAR.verify_mode = ssl.CERT_NONE
socket.setdefaulttimeout(12)

agente.GROQ_KEY = GROQ
agente.BUSCADORES_IA = ["openai/gpt-oss-20b"] if GROQ else []   # el 120b es del escritor (reparto del 13/12/2026)
CUENTA = collections.Counter()
PUERTA_IA = threading.Semaphore(1)
# Gemini se lo queda el escritor: leer cartas en foto agotaba el cupo del día y los textos se quedaban sin escribir (13/12/2026).
# Para devolvérselo: CAPTA_GEMINI_MODELOS=gemini-3.5-flash-lite en captador.yml
GEMINI_MODELOS = [m.strip() for m in os.environ.get("CAPTA_GEMINI_MODELOS", "").split(",") if m.strip()]
GEMINI_FUERA = set()


def log(*a):
    print(*a, flush=True)


def api(datos):
    cod, txt = agente.http(URL, dict(datos, modo=MODO), {"X-Revision-Clave": CLAVE}, timeout=150)
    try:
        return cod, json.loads(txt)
    except Exception:
        return cod, {"error": txt[:120]}


# ─────────────────────────────── red ───────────────────────────────

SERVIDOR_PRIMERO = False   # el escritor y el revisor leen la web del local desde nuestro alojamiento


def por_servidor(url):
    """La página pedida desde nuestro alojamiento, con el mismo nombre: a las máquinas de GitHub muchas webs no les contestan (27/12/2026)."""
    if not URL or not CLAVE:
        return "", "", b""
    cod, txt = agente.http(URL, {"accion": "pagina", "url": url}, {"X-Revision-Clave": CLAVE}, timeout=90)
    try:
        r = json.loads(txt)
        b = base64.b64decode(r.get("b") or "")
    except Exception:
        return "", "", b""
    if r.get("cod") != 200 or not b:
        return "", "", b""
    CUENTA["leida_por_el_servidor"] += 1
    return r["fin"], r["tipo"], b


def bajar(url, maximo=1_500_000):
    """(dirección final, tipo, bytes) o ('', '', b'')."""
    if SERVIDOR_PRIMERO:
        r = por_servidor(url)
        if r[0]:
            return r
    for ctx in (None, SIN_VERIFICAR):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "es-ES,es;q=0.9"})
        try:
            with urllib.request.urlopen(req, timeout=12, context=ctx) as r:
                return r.geturl(), (r.headers.get("Content-Type") or "").lower(), r.read(maximo)
        except urllib.error.URLError as e:
            if ctx is None and isinstance(getattr(e, "reason", None), ssl.SSLError):
                continue
            if isinstance(e, urllib.error.HTTPError) or isinstance(getattr(e, "reason", None), socket.gaierror) or SERVIDOR_PRIMERO:
                return "", "", b""   # ha contestado que no, o el dominio no existe: no se insiste
            return por_servidor(url)
        except Exception:
            return ("", "", b"") if SERVIDOR_PRIMERO else por_servidor(url)
    return "", "", b""


def texto_de_bytes(b, tipo):
    m = re.search(r"charset=([\w-]+)", tipo) or re.search(rb"charset=[\"']?\s*([\w-]+)", b[:3000])
    c = m.group(1) if m else "utf-8"
    c = c.decode("ascii", "ignore") if isinstance(c, bytes) else c
    try:
        return b.decode(c, "replace")
    except LookupError:
        return b.decode("utf-8", "replace")


def robots(base):
    rp = urllib.robotparser.RobotFileParser()
    u, t, b = bajar(base + "/robots.txt", 200_000)
    rp.parse(b.decode("utf-8", "replace").splitlines() if u and b and b.lstrip()[:1] != b"<" else [])
    return rp


def llano_html(h):
    h = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", h)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", h))).strip()


def host(u):
    return re.sub(r"^www\d?\.", "", urllib.parse.urlparse(u).netloc.lower())


# ─────────────────────────────── qué hay en una página ───────────────────────────────

CORREO = re.compile(r"[a-z0-9][a-z0-9._%+-]{0,60}@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,12}", re.I)
TEL = re.compile(r"(?<!\d)(?:\+34|0034)?[\s.\-]?([6789]\d{2}[\s.\-]?\d{2,3}[\s.\-]?\d{2,3}[\s.\-]?\d{0,3})(?!\d)")


def correos_de(h):
    out = []
    for m in re.finditer(r'data-cfemail="([0-9a-f]+)"', h):
        x = bytes.fromhex(m.group(1)) if len(m.group(1)) % 2 == 0 else b""
        if x:
            out.append("".join(chr(c ^ x[0]) for c in x[1:]))
    # 28/12/2026 · Los espacios se juntan antes: con cientos de miles seguidos, el «\s*» de abajo no acababa nunca y paraba a todos los hilos.
    limpio = re.sub(r"\s+", " ", html.unescape(urllib.parse.unquote(h)))
    limpio = re.sub(r"\s*(?:\[at\]|\(at\)|\[arroba\]|\(arroba\))\s*", "@", limpio, flags=re.I)
    out += CORREO.findall(limpio)
    return [c.lower() for c in dict.fromkeys(out) if not re.search(r"\.(png|jpe?g|gif|webp|svg|css|js)$|sentry|wixpress|example|mysite|^tu@|email\.com$|@\dx|domain\.", c, re.I)]


def telefonos_de(h):
    t = [re.sub(r"\D", "", x)[-9:] for x in re.findall(r"tel:([+\d\s().%-]{9,24})", h)]
    t += [re.sub(r"\D", "", x) for x in TEL.findall(llano_html(h))]
    return list(dict.fromkeys(x for x in t if re.fullmatch(r"[6-9]\d{8}", x)))


def jsonld(h):
    out = []

    def anda(x):
        if isinstance(x, dict):
            out.append(x)
            for v in x.values():
                anda(v)
        elif isinstance(x, list):
            for v in x:
                anda(v)
    for m in re.finditer(r"(?is)<script[^>]+ld\+json[^>]*>(.*?)</script>", h):
        try:
            anda(json.loads(html.unescape(m.group(1)).strip()))
        except Exception:
            pass
    return out


DIAS = {"monday": 1, "tuesday": 2, "wednesday": 3, "thursday": 4, "friday": 5, "saturday": 6, "sunday": 7,
        "mo": 1, "tu": 2, "we": 3, "th": 4, "fr": 5, "sa": 6, "su": 7}
TRAMO = re.compile(r"((?:[A-Za-z]{2}(?:\s*-\s*[A-Za-z]{2})?)(?:\s*,\s*[A-Za-z]{2}(?:\s*-\s*[A-Za-z]{2})?)*)\s+(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})")


def horario_de(nodos):
    """El horario que declara la propia web para los buscadores (schema.org). Nada de adivinarlo del texto."""
    def hh(x):
        m = re.match(r"(\d{1,2}):(\d{2})", str(x or ""))
        return "{:02d}:{}".format(int(m.group(1)), m.group(2)) if m and int(m.group(1)) <= 24 else ""
    grupos = []
    for n in nodos:
        sem = {d: [] for d in range(1, 8)}
        e = n.get("openingHoursSpecification") or []
        for s in e if isinstance(e, list) else [e]:
            if not isinstance(s, dict):
                continue
            a, c = hh(s.get("opens")), hh(s.get("closes"))
            ds = s.get("dayOfWeek") or []
            for d in ds if isinstance(ds, list) else [ds]:
                d = DIAS.get(str(d).rsplit("/", 1)[-1].lower())
                if d and a and c and a != c:
                    sem[d].append([a, "24:00" if c == "00:00" else c])
        e = n.get("openingHours") or []
        for t in e if isinstance(e, list) else [e]:
            for m in TRAMO.finditer(t if isinstance(t, str) else ""):
                for g in re.split(r"\s*,\s*", m.group(1).strip()):
                    p = [DIAS.get(y.lower()) for y in re.split(r"\s*-\s*", g)]
                    if None in p:
                        continue
                    d = p[0]
                    while True:
                        a, c = hh(m.group(2)), hh(m.group(3))
                        if a and c and a != c:
                            sem[d].append([a, "24:00" if c == "00:00" else c])
                        if d == p[-1]:
                            break
                        d = d % 7 + 1
        if any(sem.values()):
            g = {str(d): sorted([list(y) for y in {tuple(z) for z in v}])[:3] for d, v in sem.items()}
            if g not in grupos:
                grupos.append(g)
    # Dos horarios distintos en la misma web: son de dos locales, o uno está viejo. No se elige.
    return grupos[0] if len(grupos) == 1 else None


def punto_de(h, nodos):
    for n in nodos:
        g = n.get("geo") if isinstance(n.get("geo"), dict) else n
        try:
            a, o = float(g.get("latitude")), float(g.get("longitude"))
            if 27 < a < 44.5 and -18.5 < o < 4.6:
                return round(a, 6), round(o, 6)
        except Exception:
            pass
    # El mapa incrustado da el centro de la vista, 0,0022° al oeste del local con el zoom de serie; con otro zoom no se sabe y no vale
    p = set(re.findall(r"google\.[a-z.]+/maps/embed\?pb=[^\"']*?!1d(\d+(?:\.\d+)?)!2d(-?\d+\.\d+)!3d(-?\d+\.\d+)", h))
    if len(p) == 1:
        z, o, a = map(float, p.pop())
        if not 2300 < z < 3600:
            return None
        o += 0.0021889
        if 27 < a < 44.5 and -18.5 < o < 4.6:
            return round(a, 6), round(o, 6)
    return None


# ─────────────────────────────── precio ───────────────────────────────

EURO = re.compile(r"(?<![\d.,])(\d{1,3})(?:[.,](\d{1,2}))?\s*(?:€|eur\b|euros?\b)|€\s*(\d{1,3})(?:[.,](\d{1,2}))?(?![\d.,])", re.I)
SUELTO = re.compile(r"(?<![\d.,/:€-])(\d{1,2})[.,](\d{2})(?![\d.,/:%h])")
VINO = re.compile(r"\b(d\.?o\.?c?a?\b|rioja|ribera del duero|albari[ñn]o|verdejo|rueda|crianza|reserva|cava|champagne|botella|tempranillo|chardonnay|penedes|godello|ml\b|cl\b)", re.I)


def precios_de(t):
    """Los precios de plato de una carta. Fuera los vinos y las botellas: subirían la cuenta."""
    v = []
    for m in EURO.finditer(t):
        e, c = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        if not VINO.search(t[max(0, m.start() - 45):m.start()]):
            v.append(int(e) + float("0." + (c or "0")))
    if len(v) < 8:
        v = [int(m.group(1)) + int(m.group(2)) / 100 for m in SUELTO.finditer(t) if not VINO.search(t[max(0, m.start() - 45):m.start()])]
    return [x for x in v if 1 <= x <= 60]


def tramo(x):
    """Índice de preciosMedios(): 1 «10-20», 2 «20-30», 3 «30-45», 4 «45-60», 5 «más de 60». 0 = no se guarda («menos de 10» no existe como dato)."""
    return 0 if x < 10 else 1 if x <= 20 else 2 if x <= 30 else 3 if x <= 45 else 4 if x <= 60 else 5


def precio_de_carta(v):
    """Lo que gasta una persona: un plato principal, media cosa para compartir y la bebida."""
    if len(v) < 10 or len(set(v)) < 5:
        return 0, ""
    principales = [x for x in v if x >= 8]
    if len(principales) >= 6:
        compartir = [x for x in v if 4 <= x < 16] or principales
        t = statistics.median(principales) + statistics.median(compartir) / 2 + 3
    else:  # bares y cafeterías: dos cosas y la bebida
        platos = [x for x in v if x >= 2.5]
        if len(platos) < 8:
            return 0, ""
        t = 2 * statistics.median(platos) + 2.5
    return tramo(t), "carta: {} precios, unos {:.0f} € por persona".format(len(v), t)


def precio_dicho(t, nodos):
    """Lo que el propio local declara: «precio medio 25 €» o un rango con cifras en sus datos."""
    m = re.search(r"precio medio[^\d€]{0,40}(\d{1,3})(?:[.,]\d+)?\s*(?:€|euros)", t, re.I)
    if m:
        return tramo(float(m.group(1))), "su web dice: precio medio " + m.group(1) + " €"
    for n in nodos:
        r = str(n.get("priceRange") or "")
        c = [float(x.replace(",", ".")) for x in re.findall(r"\d+(?:[.,]\d+)?", r)]
        if c and len(c) <= 2 and 3 <= c[0] and c[-1] <= 150 and "$" not in r:
            x = sum(c) / len(c)
            return tramo(x), "su web declara " + r[:30]
    return 0, ""


def carta_con_ia(datos, tipo):
    """Una carta que es una foto o un PDF sin texto: Gemini solo copia los precios; la cuenta se hace aquí."""
    if not GEMINI or len(datos) > 6_000_000:
        return []
    with PUERTA_IA:
        for mod in GEMINI_MODELOS:
            if mod in GEMINI_FUERA:
                continue
            cuerpo = {"contents": [{"role": "user", "parts": [
                {"inline_data": {"mime_type": tipo, "data": base64.b64encode(datos).decode()}},
                {"text": "Es la carta de un local de hostelería. Devuelve SOLO un JSON {\"platos\": [números]} con los precios en euros de la comida "
                         "(no bebidas ni vinos), tal como aparecen. Si no es una carta o no se leen precios, {\"platos\": []}. No inventes ninguno."}]}],
                "generationConfig": {"temperature": 0, "maxOutputTokens": 4096, "responseMimeType": "application/json"}}
            cod, txt = agente.http("https://generativelanguage.googleapis.com/v1beta/models/" + mod + ":generateContent", cuerpo, {"x-goog-api-key": GEMINI}, timeout=90)
            if cod == 429:
                GEMINI_FUERA.add(mod)
                log("   cupo agotado: gemini", mod)
                continue
            if cod != 200:
                CUENTA["ia_error_" + str(cod)] += 1
                continue
            time.sleep(4)
            try:
                t = "".join(p.get("text", "") for p in json.loads(txt)["candidates"][0]["content"]["parts"])
                CUENTA["cartas_con_ia"] += 1
                return [float(x) for x in (agente.json_de(t) or {}).get("platos", []) if 1 <= float(x) <= 60]
            except Exception:
                return []
    return []


def renglones_pdf(b):
    try:
        return "PDF " + "\n".join((p.extract_text() or "") for p in pypdf.PdfReader(io.BytesIO(b)).pages[:8])
    except Exception:
        return ""


def texto_pdf(b):
    if not pypdf:
        return ""
    try:
        return re.sub(r"\s+", " ", " ".join((p.extract_text() or "") for p in pypdf.PdfReader(io.BytesIO(b)).pages[:12]))
    except Exception:
        return ""


# ─────────────────────────────── leer la web de un local ───────────────────────────────

CARTA = re.compile(r"\b(carta|cartas|menus?|men[uú]|men[uú]s|food|platos|tapas|speisekarte|raciones|pizzas|nuestra-carta)\b", re.I)
NO_CARTA = re.compile(r"(vino|wine|bodega|boda|evento|grupo|navidad|regalo|infantil|celebraci|bebida|drinks|cocktail|postre|login|carrito|tripadvisor|facebook|instagram)", re.I)
# 16/12/2026 · Para ENLAZAR la carta se exige más que para mirar sus precios: lo va a pulsar un cliente.
MAL_ENLACE = re.compile(r"(al[eé]rg|pedido|order|delivery|reserv|blog|noticia|news|evento|event|ticket|blogspot|esdeven|nochevieja|noche-?vieja|reyes|sant-?esteve|valent[ií]n|producto|product|categor|/tag/|"
                        r"grupo|celebra|empresa|catering|franquicia|alojamiento|habitacion|cursos?|trabaja|20(?:0\d|1\d|2[0-4])(?!\d))", re.I)
# 25/12/2026 · Lo que un local escribe en el botón que lleva a SU carta. Con eso basta, aunque la carta sea una foto y no se lean precios.
ROTULO_CARTA = re.compile(r"^\W*(?:(?:ver|mira|accede(?:r)?|consulta(?:r)?|descarga(?:r)?|descubre|abrir|see|view|a|al|la|el|nuestra|nuestro|our|full|completa?|the|en|online|digital|pdf|aqui|y|precios|restaurante|de|del)\W+)*"
                          r"(?:cartas?|c a r t a|menus?(?! (?:del|de|para|infantil|grupo)))(?:\W+(?:completa?|digital|pdf|online|restaurante|del?|la|el|comidas?|platos|espanol|castellano|esp|es|y|precios|20\d\d))*\W*$")
FECHA_RUTA = re.compile(r"/(?:uploads|files|documents?)/20\d\d/\d\d/", re.I)
SERVICIO = re.compile(r"(just-?eat|glovo|ubereats|deliveroo|facebook|instagram|tripadvisor|google|whatsapp|wa\.me|youtube|tiktok|twitter|covermanager|thefork|eltenedor|resy|opentable|linktr|t\.me|pinterest|booking)", re.I)


COMIDA = re.compile(r"\b(ensalada|croquetas?|patatas|bravas|jamon|queso|pollo|ternera|cerdo|solomillo|entrecot|chuleton|pescado|bacalao|merluza|atun|salmon|pulpo|calamares|gambas|arroz|paella|pasta|pizza|hamburguesa|burger|bocadillo|tostada|tortilla|postres?|tarta|sushi|ramen|tacos|tapas|raciones|entrantes|sopa|huevos)\b")


def es_rotulo(t):
    return bool(ROTULO_CARTA.match(agente._llano(t))) and len(t) < 60


OTRO_IDIOMA = re.compile(r"(/(en|de|fr|ca|eu|gl|it|nl|ru)(/|$)|english|deutsch|fran[cç]ais|\b(eng|ing|deu|fra)\b)", re.I)


def enlace_carta(vistas):
    """De lo que se ha abierto [(url, texto del enlace, precios, trae la carta en foto o PDF, es PDF)], la que se puede enlazar. '' si ninguna convence."""
    mejor, nota = "", 0
    for u, t, precios, adjunta, pdf in vistas:
        # La carpeta «/uploads/2024/06/» es la fecha en que se subió, no la de la carta: es la que enlaza hoy.
        limpia = FECHA_RUTA.sub("/", u)
        p = urllib.parse.unquote(urllib.parse.urlparse(limpia).path)
        s = p + " " + t
        rot = es_rotulo(t)
        if rot and pdf:
            limpia = re.sub(r"20(?:2[3-9])", "", limpia)
        if MAL_ENLACE.search(limpia + " " + t) or NO_CARTA.search(s) or OTRO_IDIOMA.search(s) or len(u) > 250 or (not pdf and not rot and p.strip("/").count("/") >= 2):
            continue
        if not p.strip("/") and not host(u).startswith("carta.") and t != "PORTADA":
            continue
        # Una página de su web que se llama «carta» a secas es su carta aunque no ponga precios.
        adjunta = adjunta or rot or bool(re.search(r"/(la-|nuestra-)?carta(\.html?|\.php)?/?$", p, re.I))
        carta = rot or bool(re.search(r"\bcartas?\b", s.replace("_", " ").replace("-", " "), re.I))
        if precios < 6 and not (carta and (adjunta or pdf)):
            continue
        n = (0 if t == "PORTADA" else 1) + 4 * carta + 2 * (precios >= 10) - 2 * ("menu del dia" in agente._llano(s.replace("-", " ")))
        if n > nota:
            mejor, nota = u, n
    return mejor


CONTACTO = re.compile(r"(contact|horari|visit(?:a|e)nos|aviso-?legal|legal|privacidad|donde|localizaci|ubicaci|kontakt)", re.I)


def enlaces(h, base):
    out = []
    for m in re.finditer(r"(?is)<a\b[^>]*href\s*=\s*[\"']([^\"'#]+)[\"'][^>]*>(.*?)</a>", h):
        try:
            u = urllib.parse.urljoin(base, html.unescape(m.group(1).strip()))
        except ValueError:
            continue
        if u.startswith("http"):
            out.append((u.split("#")[0], llano_html(m.group(2))[:80]))
    return list(dict.fromkeys(out))


def leer_local(f, web, portada=None):
    """Lee portada, carta y contacto. Devuelve lo encontrado, o None si la web no se abre o no quiere robots."""
    if not re.match(r"https?://", web, re.I):
        web = "https://" + web
    fin, tipo, b = portada or bajar(web)
    if not fin and web.startswith("https://"):
        web = "http://" + web[8:]
        fin, tipo, b = bajar(web)
    if not fin or "html" not in tipo or len(b) < 300:
        return None
    base = "{0.scheme}://{0.netloc}".format(urllib.parse.urlparse(fin))
    rp = robots(base)
    if not rp.can_fetch(UA, fin):
        return None
    h = texto_de_bytes(b, tipo)
    paginas = {fin: h}
    en = enlaces(h, fin)
    mio = host(fin)
    cartas = [u for u, t in en if (CARTA.search(t) or CARTA.search(urllib.parse.unquote(urllib.parse.urlparse(u).path).replace("_", " ").replace("-", " "))) and not NO_CARTA.search(u + " " + t)]
    # En la web de un grupo, «/restaurant/otro-local/» es la carta del vecino, no la suya.
    mia = urllib.parse.urlparse(fin).path.rstrip("/")
    grupo = mia.rsplit("/", 1)[0] if mia.count("/") >= 2 else ""
    def vecina(u):
        p = urllib.parse.urlparse(u).path.rstrip("/")
        return bool(grupo) and host(u) == mio and p.startswith(grupo + "/") and not p.startswith(mia) and not CARTA.search(p[len(grupo):].replace("-", " "))
    cartas = [u for u in dict.fromkeys(cartas) if u.rstrip("/") != fin.rstrip("/") and not vecina(u)]
    rotulos = collections.defaultdict(str)
    for u, t in en:
        if not rotulos[u] or (es_rotulo(t) and not es_rotulo(rotulos[u])):
            rotulos[u] = t
    cartas += [u for u, t in en if es_rotulo(t) and u not in cartas and u.rstrip("/") != fin.rstrip("/") and not SERVICIO.search(u) and not NO_CARTA.search(u)]
    cartas = sorted(cartas, key=lambda u: (not es_rotulo(rotulos[u]), bool(MAL_ENLACE.search(FECHA_RUTA.sub("/", u))), bool(OTRO_IDIOMA.search(u)), "carta" not in u.lower()))[:4]
    contactos = sorted([u for u, t in en if host(u) == mio and CONTACTO.search(u + " " + t)], key=lambda u: not re.search(r"horari|contact|visit|donde", u, re.I))[:3]
    precios, visto, fuente = precios_de(llano_html(h)), [], fin
    conplatos = [h] if len(precios) >= 8 else []
    escaneadas, vistas, rotulo = [], [], rotulos
    # La carta está en la propia portada (o su web ES la página de la carta).
    # Con platos a la vista: los precios de las entradas de un espectáculo no son una carta.
    if len(precios) >= 15 and len(set(COMIDA.findall(agente._llano(llano_html(h))))) >= 5:
        vistas.append((fin, "PORTADA", len(precios), False, False))
    for u in cartas + contactos:
        if host(u) == mio and not rp.can_fetch(UA, u):
            continue
        if host(u) != mio and not re.search(r"\.pdf(\?|$)", u, re.I):
            # «carta.sudominio.es» o «carta-sudominio.com» también es suya.
            if (mio.split(".")[0] not in host(u) and (not es_rotulo(rotulos[u]) or SERVICIO.search(u))) or not robots("{0.scheme}://{0.netloc}".format(urllib.parse.urlparse(u))).can_fetch(UA, u):
                continue
        fu, t, bb = bajar(u, 8_000_000)
        if not fu:
            continue
        if "pdf" in t or bb[:4] == b"%PDF":
            x = texto_pdf(bb)
            v = precios_de(x)
            if u in cartas and len(v) >= 6 and not MAL_ENLACE.search(FECHA_RUTA.sub("/", u) + " " + rotulo.get(u, "")):
                conplatos.append(renglones_pdf(bb))
            if u in cartas:
                vistas.append((u, rotulo.get(u, ""), len(v), True, True))
            if len(v) >= 10:
                if len(v) > len(precios):
                    precios, fuente = v, u
            elif len(x) < 300:
                escaneadas.append((bb, "application/pdf", u))
        elif "image" in t:
            if u in cartas and len(bb) > 40_000 and re.search(r"(carta|menu)", u, re.I):
                vistas.append((u, rotulo.get(u, ""), 0, True, True))
        elif "html" in t:
            hh = texto_de_bytes(bb, t)
            paginas[fu] = hh
            if u in cartas:
                v = precios_de(llano_html(hh))
                if len(v) >= 6 and not MAL_ENLACE.search(u + " " + rotulo.get(u, "")):
                    conplatos.append(hh)
                adj = re.search(r"(?i)(?:src|href|data)\s*=\s*[\"'][^\"']*(?:carta|men[uú])[^\"']*\.(?:jpe?g|png|webp|pdf)", hh)
                if len(llano_html(hh)) > 300 and not re.search(r"(?i)en construcci[oó]n|pr[oó]ximamente|p[aá]gina no encontrada|not found", llano_html(hh)[:1500]):
                    vistas.append((u, rotulo.get(u, ""), len(v), bool(adj), False))
                if len(v) > len(precios):
                    precios, fuente = v, u
                if len(v) < 10:
                    for im in re.findall(r"(?i)(?:src|href)=[\"']([^\"']+\.(?:jpe?g|png|webp))[\"']", hh):
                        if re.search(r"(carta|menu)", im, re.I) and not NO_CARTA.search(im):
                            escaneadas.append((None, "", urllib.parse.urljoin(fu, html.unescape(im))))
                            break
    todo = "\n".join(paginas.values())
    nodos = jsonld(todo)
    plano = " ".join(llano_html(x) for x in paginas.values())
    r = {"correos": correos_de(todo)[:12]}
    for red in ("instagram", "facebook"):
        # 18/12/2026 · enlace escrito dos veces («instagram.com/https://instagram.com/cuenta»): vale el de dentro.
        us = [re.sub(r"^.*(https?:/+)", r"\1", u) for u in re.findall(r"https?://(?:[a-z0-9-]+\.)*" + red + r"\.com/[^\s\"'<>\\]+", html.unescape(todo))]
        us = [u for u in us if re.match(r"https?://(?:[a-z0-9-]+\.)*" + red + r"\.com/(?!(?:https?|www)(?:[:/]|$))[^/]", u)
              and not re.search(r"/(" + ("p|" if red == "instagram" else "") + r"reel|share|sharer|plugins|tr|explore|dialog)[/.?]|\.com/(\d{1,6}|wix|wordpress|business|privacy|policies|help|legal|settings|home|home\.php|marketplace|gaming|ads|developers|search|login|accounts|about|direct|me|web|tv)(/|\?|$)", u)
              and not re.search(r"profile\.php(?!\?.*\bid=\d)", u)]
        if us:
            r[red] = collections.Counter((re.sub(r"\?.*?\b(id=\d+).*", r"?\1", u) if "profile.php" in u else u.split("?")[0]).rstrip("/") for u in us).most_common(1)[0][0]
    tels = telefonos_de(todo)
    unico = len(tels) <= 2
    c = enlace_carta(vistas)
    # Una cadena con la carta de cada local: no se sabe cuál es la de este.
    if c and not unico and len({u for u, t, *_ in vistas if t and es_rotulo(t) and agente._llano(t) == agente._llano(rotulos[c])}) > 1:
        CUENTA["carta de otro local de la cadena"] += 1
        c = ""
    if c:
        r["carta"] = c
    pl = platos.de_paginas(conplatos) if conplatos else []
    if pl:
        r["platos"] = [{"es": x, "en": x, "de": x} for x in pl]
        CUENTA["con especialidades"] += 1
    if unico and tels and not f.get("telefonos"):
        r["telefono"] = tels[0]
    if unico:
        s, escrito = horario_de(nodos), horario.de_texto([llano_html(x) for x in paginas.values()])
        # Si lo que declara para los buscadores y lo que se lee en la página no coinciden, uno de los dos está viejo: no se pone ninguno.
        if s and escrito and not horario.iguales(s, escrito):
            CUENTA["horarios que se contradicen"] += 1
        elif s or escrito:
            r["horario"] = escrito or s
        p = punto_de(todo, nodos)
        if p:
            r["lat"], r["lon"] = p
    if f.get("sin_precio"):
        pr, por = precio_dicho(plano, nodos)
        if not pr:
            pr, por = precio_de_carta(precios)
            if pr:
                por += " · " + fuente
        if not pr and escaneadas and GEMINI and len(GEMINI_FUERA) < len(GEMINI_MODELOS):
            bb, t, u = escaneadas[0]
            if bb is None:
                _, t, bb = bajar(u, 5_000_000)
            if bb and ("pdf" in t or "image" in t):
                pr, por = precio_de_carta(carta_con_ia(bb, t.split(";")[0]))
                if pr:
                    por += " · " + u
        if pr:
            r["precio"], r["fuente"] = pr, por[:250]
    return r


# ─────────────────────────────── encontrar la web de un local ───────────────────────────────

VACIAS = {"bar", "bares", "restaurante", "restaurant", "cafeteria", "cafe", "pub", "taberna", "meson", "cerveceria", "pizzeria", "tapas", "grill",
          "el", "la", "los", "las", "de", "del", "y", "the", "can", "casa", "sa", "es", "ses", "les", "els", "burger", "club", "beach", "hotel",
          # 27/12: «coffee» casaba con coffeeopia.com, «asador» con asadorkirikubrenes.es (dos guías)
          "coffee", "asador", "asadores", "pollos", "chiringuito", "heladeria", "sidreria", "kebab", "gastrobar", "bodega", "food", "lounge", "burgers", "tapes",
          "cocteleria", "churreria", "pasteleria", "panaderia", "vinoteca", "arroceria", "marisqueria", "bistro", "drink", "drinks", "sports", "and", "terraza", "cocina"}


def palabras(f):
    sitio = set((agente._llano(f.get("ciudad") or "") + " " + agente._llano(f.get("provincia") or "")).split())
    p = [w for w in agente._llano(f["nombre"]).split() if len(w) >= 3 and w not in VACIAS and w not in sitio]
    return p  # vacío («JM's Cafe»): no hay con qué distinguirlo de otro, así que no se busca


def es_suya(f, u, h):
    """¿Es la web de ESTE local? Su teléfono dentro y el nombre en el dominio o el título; o todo el nombre con su calle o su código postal."""
    pal = palabras(f)
    if not pal:
        return False
    t = re.search(r"(?is)<title[^>]*>(.*?)</title>", h)
    titulo = " " + agente._llano(html.unescape(t.group(1)) if t else "") + " "
    dom = re.sub(r"[^a-z0-9]", "", host(u).rsplit(".", 1)[0])
    txt = llano_html(h)
    if len({m.group(0).lower() for m in agente.HOSTELERIA.finditer(txt)}) < 1:
        return False
    en_nombre = any(w in dom or " " + w + " " in titulo for w in pal)
    if not en_nombre:
        return False
    # Una página interior de un dominio que no lleva su nombre es la ficha de una guía, no su web.
    if not any(w in dom for w in pal) and urllib.parse.urlparse(u).path.strip("/"):
        return False
    if agente.mismo_local(f, {"x": h}):
        return True
    ll = " " + agente._llano(txt) + " "
    return all(" " + w + " " in ll or w in dom for w in pal) and agente.es_de_este_local(dict(f, telefonos=[]), txt)


def resuelve(dom):
    try:
        socket.getaddrinfo(dom, 443, proto=socket.IPPROTO_TCP)
        return True
    except Exception:
        return False


def buscar_web(f, fin, con_buscador):
    for d in f.get("dominios", []):
        if not resuelve(d):
            continue
        for esq in ("https://", "http://"):
            u, t, b = bajar(esq + d)
            if u and "html" in t:
                if not agente.FUERA.search(u) and es_suya(f, u, texto_de_bytes(b, t)):
                    CUENTA["web_por_dominio"] += 1
                    return u, (u, t, b)
                break
    if not con_buscador:
        return "", None
    with PUERTA_BUSCA:
        if time.time() > fin:
            return None, None   # 27/12/2026 · no se ha buscado: decir «nada» la dejaba dada por imposible
        calle = re.sub(r"^\s*(c/|cl\.?|c\.)\s*", "", re.split(r",|\bnº", f.get("direccion") or "")[0], flags=re.I)[:50]
        agente.REDES.clear()
        q = " ".join((f["nombre"], calle, f["ciudad"], "restaurante" if len(palabras(f)) < 2 else "")).strip()
        motor, urls, fiable = agente.buscar(q)
        # 27/12/2026 · Cuando el buscador pide una pausa, se espera y se sigue: la pasada se cerraba con 7 de 40 buscadas y 23 minutos libres.
        while not urls and not fiable and time.time() < fin - 330:
            agente.esperar_buscador(fin)
            motor, urls, fiable = agente.buscar(q)
        for u, t in agente.REDES.items():
            k = "instagram" if "instagram." in u.lower() else "facebook"
            if not f.get(k) and red_suya(f, u, t):
                f[k] = u.split("?")[0] if "profile.php" not in u else u
                CUENTA[k + "_por_buscador"] += 1
        if not urls and not fiable and GROQ:
            urls, _, _ = agente.buscar_ia(f)
            motor = "groq"
        if not urls and not fiable:
            CUENTA["buscadores_cortados"] += 1
            return None, None
    CUENTA["busquedas_" + (motor or "sin_nada")] += 1
    for u in urls[:8]:
        if PLATAFORMA.search(host(u)):
            continue
        raiz = "{0.scheme}://{0.netloc}/".format(urllib.parse.urlparse(u))
        for x in dict.fromkeys((raiz, u)):
            g, t, b = bajar(x)
            if g and "html" in t and es_suya(f, g, texto_de_bytes(b, t)):
                CUENTA["web_por_buscador"] += 1
                return raiz if x == raiz else u, (g, t, b)
    return "", None


def red_suya(f, u, texto):
    """El perfil es de ESTE local si su cuenta o su título llevan todo lo que distingue su nombre, y el texto dice su población, su calle o su teléfono."""
    if not re.match(r"^https?://(?:[a-z0-9-]+\.)*(?:facebook\.com/(?!(?:watch|groups|events|photo|share|story|sharer|hashtag|marketplace|reel|permalink)\b)|"
                    r"instagram\.com/(?!(?:p|reel|reels|tv|stories|explore)/))[^/?#]+", u, re.I):
        return False
    if re.search(r"/(posts|videos|photos|reels?|permalink|events|reviews)(/|$)", u):
        return False
    pal = palabras(f)
    t = " " + agente._llano(texto) + " "
    # Solo el título propio del perfil: «Visita Burgos: desayuna en Pannus» habla de Pannus, no es Pannus.
    cabeza = " " + agente._llano(re.split(r"\s[-–—|·]\s|[|:(@]", texto.strip())[0][:120]) + " "
    cuenta = re.sub(r"[^a-z0-9]", "", agente._llano(urllib.parse.unquote(urllib.parse.urlparse(u).path)))
    if not pal or not all(" " + w + " " in cabeza or (len(w) >= 4 and w in cuenta) for w in pal):
        return False
    if any(x[-9:] in re.sub(r"\D", "", texto) for x in f.get("telefonos", []) if len(x) >= 9):
        return True
    pob = agente._llano(f.get("ciudad") or "").strip()
    if len(pob) >= 3 and (" " + pob + " " in t or (len(pob) >= 5 and pob.replace(" ", "") in cuenta)):
        # Un nombre de una sola palabra («Cesar», «Mirador») y la ciudad no bastan: hace falta además su oficio.
        return len(pal) > 1 or bool(agente.HOSTELERIA.search(texto))
    calle = [w for w in agente._llano(re.sub(r"[\d,].*$", "", f.get("direccion") or "")).split() if len(w) >= 5 and w not in ("calle", "carrer", "avenida", "plaza", "paseo", "avinguda")]
    return len(calle) > 0 and all(" " + w + " " in t for w in calle)


PUERTA_BUSCA = threading.Semaphore(1)
PLATAFORMA = re.compile(r"(tripadvisor|thefork|eltenedor|facebook|instagram|restaurantguru|paginasamarillas|yelp|foursquare|guiarepsol|michelin|minube|"
                        r"booking|glovo|justeat|just-eat|ubereats|deliveroo|infobel|einforma|axesor|empresite|cylex|11870|qdq|tiktok|twitter|\bx\.com|youtube|"
                        r"wikipedia|sluurpy|menulist|carta\.menu|restaurantes\.com|atrapalo|milanuncios|idealista|linkedin|pinterest|waze|mapcarta|gastroranking|"
                        r"kayak|trivago|expedia|vymaps|top-rated|wanderlog|falstaff|opentable|covermanager|degustam|salir\.com|guiadelocio|hosteltur|eleconomista|"
                        r"coffeeopia|iehours|asadorkirikubrenes|consolepsp|eater\.space|sren\.top|omaps\.top|mapzen\.me|vuyo\.me|toplocation\.me|webonjo|holaweb\.me|paxinasgalegas|"
                        r"laguia\.es|portaldetuciudad|guiagps|aiyellow|restarium|menorcatour|reservarestaurantes|dondecomersano|bcnrestaurantes|restaurantealicante|guiadealmunecar|"
                        r"mallorca-touristguide|2spaghi|bareho|trustedopinion|halalfoodle|lamorea\.com|sportium|portalrivas|hazmevisible|rutaculinaria|zascomidaentuboca)", re.I)


def procesar(f, fin):
    try:
        if MODO == "web":
            r = leer_local(f, f["web"])
        else:
            buscable = f["buscar"]
            if not palabras(f):
                return {"id": f["id"], "estado": "nada"}
            web, portada = buscar_web(f, fin, buscable)
            redes = {k: f[k] for k in ("instagram", "facebook") if f.get(k)}
            if web is None:
                return {"id": f["id"], "estado": "dominio"}  # buscadores cortados: espera turno
            if not web:
                if redes:
                    return dict(redes, id=f["id"], estado="hecha", fuente="buscador")
                # 26/12/2026 · También las que no tienen teléfono, si tienen calle, esperan turno para el buscador.
                return {"id": f["id"], "estado": "nada" if buscable or not (f.get("telefonos") or f.get("direccion")) else "dominio"}
            r = leer_local(f, web, portada)
            if r is None:
                r = {}
            r["web"] = web
            for k, v in redes.items():
                r[k] = r.get(k) or v
        if r is None:
            h = urllib.parse.urlparse(f["web"] if "//" in f["web"] else "//" + f["web"]).hostname or ""
            return {"id": f["id"], "estado": "caida" if resuelve(h) or not resuelve("www.google.com") else "muerta"}
        return dict(r, id=f["id"], estado="hecha")
    except Exception as e:
        CUENTA["fallo_" + type(e).__name__] += 1
        return {"id": f["id"], "estado": "nada"}


def main():
    if not URL or not CLAVE:
        log("Faltan los secretos API_URL y API_CLAVE")
        sys.exit(1)
    log("Modo:", MODO, "· lectura de cartas en foto:", "sí" if GEMINI and GEMINI_MODELOS else "no", "· búsqueda de Groq:", "sí" if GROQ else "no", "· PDF:", "sí" if pypdf else "no")
    fin = time.time() + MINUTOS * 60
    faulthandler.dump_traceback_later(MINUTOS * 60 + 300, exit=True)  # 28/12/2026 · si un hilo se queda colgado, se corta aquí y deja dicho dónde; antes agotaba los 42 minutos
    total, puso = 0, collections.Counter()
    buscar = MODO == "busca"  # el primer lote de cada pasada va al buscador; los demás solo prueban el dominio
    while time.time() < fin - 60:
        cod, r = api({"accion": "lote", "n": int(os.environ.get("BUSQUEDAS", "40")) if buscar else LOTE, "buscar": int(buscar)})
        if cod != 200:
            log("El servidor no da lote:", cod, str(r.get("error", ""))[:80])
            break
        fichas = r.get("fichas") or []
        if not fichas and buscar:
            buscar = False
            continue
        if not fichas:
            log("No quedan fichas en este modo.")
            break
        ex = cf.ThreadPoolExecutor(HILOS)
        for f in fichas:
            f["buscar"] = buscar
        fut = {ex.submit(procesar, f, fin): f["id"] for f in fichas}
        items, hechas = [], set()
        try:
            for x in cf.as_completed(fut, timeout=max(60, fin + 120 - time.time() if buscar else min(420, fin + 120 - time.time()))):
                items.append(x.result())
                hechas.add(fut[x])
        except cf.TimeoutError:
            pass
        for i in fut.values():
            if i not in hechas:
                # En «busca» no dio tiempo a buscar (Groq es lento): se devuelve para otra pasada. En «web», la web no contesta.
                items.append({"id": i, "estado": "dominio" if buscar else "libera" if MODO != "web" else "caida"})
        ex.shutdown(wait=False, cancel_futures=True)
        cod, r = api({"accion": "resultados", "items": items})
        if cod != 200:
            log("No se ha podido entregar:", cod, str(r.get("error", ""))[:80])
            time.sleep(20)
            cod, r = api({"accion": "resultados", "items": items})
        total += len(items)
        puso.update(r.get("puso") or {})
        e = collections.Counter(x["estado"] for x in items)
        log("Lote de {}: {} · rellenado {}".format(len(items), dict(e), r.get("puso")))
        buscar = MODO == "busca" and not buscar and not CUENTA["buscadores_cortados"]   # una tanda al buscador y otra a los dominios, mientras no corten
    log("TOTAL fichas miradas:", total, "· rellenado:", dict(puso), "·", dict(CUENTA))
    sys.stdout.flush()
    os._exit(0)  # no esperar a hilos colgados en una web que no contesta


if __name__ == "__main__":
    main()
