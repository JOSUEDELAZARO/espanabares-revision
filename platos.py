"""
Los platos que un local nombra en su propia carta, sin IA (25/12/2026).

Solo entra lo que se reconoce con seguridad: un renglón corto de la carta, seguido de su precio, que contiene una palabra de comida y no
lleva descripción, oferta ni categoría. Primero los del apartado «Especialidades» o «Recomendaciones», si lo hay. Se guarda el nombre, no el precio.
"""
import html
import re
import unicodedata

PRECIO = re.compile(r"(?:€\s*)?(?<![\d.,/])\d{1,3}(?:[.,]\d{1,2})?\s*(?:€|eur\b|euros?\b)|€\s*\d{1,3}(?:[.,]\d{1,2})?|(?<![\d.,/:])\d{1,2}[.,]\d{2}(?![\d.,/:%h])", re.I)
PLATO = re.compile(r"\b(ensaladilla|croquetas?|patatas bravas|jamon iberico|tabla de|carrilleras?|cochinillo|cordero|lechazo|cabrito|rabo de toro|solomillo|entrecot|chuleton|chuletas?|secreto|presa iberica|pluma iberica|costillas?|albondigas|callos|"
                   r"bacalao|merluza|atun|salmon|lubina|dorada|rodaballo|lenguado|rape|sardinas?|boquerones|anchoas?|pulpo|calamares|chipirones|sepia|gambas|gambon(?:es)?|langostinos|mejillones|almejas|navajas|vieiras?|zamburinas|bogavante|cigalas|"
                   r"arroz|paella|fideua|risotto|canelones|lasana|ravioli|raviolis|tagliatelle|spaghetti|espaguetis|macarrones|noquis|pizza|hamburguesa|burger|tortilla|huevos rotos|revuelto|salmorejo|gazpacho|ajoblanco|fabada|cocido|lentejas|alubias|garbanzos|judiones|marmitako|zarzuela|"
                   r"tartar|carpaccio|ceviche|tataki|sashimi|nigiri|uramaki|ramen|gyozas?|curry|tacos|enchiladas?|quesadillas?|nachos|kebab|falafel|hummus|empanada|empanadillas|berenjenas|alcachofas|pimientos|provolone|parrillada|mariscada|fritura|"
                   r"tarta de|torrija|flan|coulant|crema catalana|tiramisu|cheesecake|brownie|arroz con leche)\b")
FUERA = re.compile(r"\b(menu|menus|carta|suplemento|racion|raciones|media|medias|unidad|unidades|uds?|gr|kg|persona|personas|pax|minimo|bebida|copa|botella|cerveza|vino|pan|extra|ingredientes?|oferta|pack|combo|promo\w*|gratis|envio|pedido|carrito|precio|iva|alergenos?|incluye|elegir|a escoger|"
                   r"consultar|nuestr[oa]s?|disfruta|mejor(?:es)?|segun|mercado|s m|anadir|comprar|ver|desde|servid[oa]s?|acompanad[oa]s?|infantil|ninos|reserva\w*|and|with|the|of|amb|mit|und|avec|i)\b")
# Nombres en otro idioma, tamaños y marcas: en una ficha en castellano quedan mal
AJENO = re.compile(r"\b(e|il|al forn|vedella|formatge|pernil|bolets|farcit\w*|pollastre|graella|di|della|alla|tartufo|polpette|sugo|frutta|vegetali|cheese|pork|beef|chicken|roasted|crispy|classic|king|total|truffle|grilled|fried|egg|shrimp|xl|xxl|premium|deluxe|special|burger|roll|euskal|eta|poulet|fromage|sauce|salade|aux|au|la la)\b")
TILDES = {"jamon": "jamón", "salmon": "salmón", "atun": "atún", "iberico": "ibérico", "iberica": "ibérica", "ibericos": "ibéricos", "ibericas": "ibéricas", "limon": "limón", "champinones": "champiñones", "pina": "piña", "azucar": "azúcar", "esparragos": "espárragos",
          "albondigas": "albóndigas", "lasana": "lasaña", "chuleton": "chuletón", "gambon": "gambón", "almibar": "almíbar", "salpicon": "salpicón", "noquis": "ñoquis", "espanola": "española", "montana": "montaña", "calabacin": "calabacín", "platano": "plátano", "melon": "melón",
          "bufala": "búfala", "maracuya": "maracuyá", "brocoli": "brócoli", "azafran": "azafrán", "judias": "judías", "fideua": "fideuá", "pate": "paté", "sandia": "sandía", "mascarpon": "mascarpone", "azúl": "azul", "zamburinas": "zamburiñas", "cantabrico": "Cantábrico", "vizcaina": "vizcaína", "tabule": "tabulé", "señoret": "señoret"}
PROPIOS = {x: x.capitalize() for x in "burgos galicia cantabria navarra aragón teruel guijuelo jabugo huelva padrón tudela asturias valencia mallorca menorca madrid málaga cádiz jaén segovia sevilla córdoba ávila león santoña cabrales idiazábal gernika lodosa piquillo ibiza extremadura cantábrico mahón".split() if x != "piquillo"}
COMUN = set("de del con y a la las el los en o al casero casera caseros caseras marinado marinada queso jamon iberico iberica ibericos ibericas laminas provolone rojo roja verde blanco negro negra crema salsa plancha brasa horno pollo ternera cerdo vaca verduras setas asado asada frito fritos fritas mixta mixto ajillo gallega romana andaluza casa".split())
DESTACA = re.compile(r"^(?:nuestras |las |de la )?(?:especialidad(?:es)?|recomendacion(?:es)?|sugerencias?|platos? estrella|los imprescindibles|favoritos)(?: (?:de la casa|del chef|de la semana|de temporada|del dia|de nuestra cocina))?$")
BLOQUE = re.compile(r"(?i)</?(?:p|div|li|ul|ol|h[1-6]|tr|td|th|table|br|section|article|header|footer|dt|dd|dl|span|strong|b|em|figure|figcaption|a|button|label)\b[^>]*>")


def llano(t):
    t = unicodedata.normalize("NFD", t.lower())
    return re.sub(r"[^a-z0-9]+", " ", "".join(x for x in t if unicodedata.category(x) != "Mn")).strip()


def renglones(h):
    if h.startswith("PDF "):
        return [re.sub(r"\s+", " ", x).strip() for x in h[4:].split("\n") if x.strip()]
    h = re.sub(r"(?is)<(script|style|noscript|nav|footer|select|form|svg)\b.*?</\1>|<!--.*?-->", " ", h)
    h = re.sub(r"(?i)</?(?:sup|sub|i|u|small|font|wbr)\b[^>]*>", "", h)
    return [x for x in (re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", y))).strip() for y in BLOQUE.sub("\n", h).split("\n")) if x]


def nombre(t, minus=()):
    """El nombre del plato limpio, o '' si ese renglón no es un nombre de plato."""
    t = re.split(r"\s?(?:\.{3,}|…|_{2,}|\||\*|·|\()", t)[0]
    t = re.sub(r"^\W*\d{1,3}[.)\-ºª]*\s+|^[\W_]+|[\s.,:;\-–—_/]+$", "", t).strip()
    n = llano(t)
    if not (6 <= len(t) <= 58) or not (1 <= len(n.split()) <= 9) or not PLATO.search(n) or FUERA.search(n) or re.search(r"[\d€$!?¡¿@:;\"“”]|\.\s", t) or t.count(",") > 1 or re.search(r"[/+&'’´`]", t) or AJENO.search(n) or re.match(r"(?:con|de|del|en|al?|y|o|para|por|sin|su|las?|los?|el)\b", n):
        return ""
    if re.fullmatch(r"\w+ (?:y|o) \w+", n):   # «Nigiri y gunkan», «Sashimi y tataki»: apartados de la carta
        return ""
    if len(n.split()) == 1 or re.search(r"\b(?:de|del|con|y|a|al|la|en|o|sin)$", n):   # «Hamburguesa»: ingrediente o categoría · «Tartar de»: cortado
        return ""
    letras = [x for x in t if x.isalpha()]
    if sum(x.isupper() for x in letras) > len(letras) * 0.6 or sum(w[:1].isupper() for w in t.split()) >= max(3, len(t.split()) * 0.6):
        t = t.lower()
    # «Salmón Marinado» → «Salmón marinado»: baja a minúscula lo que en la misma carta también se escribe en minúscula
    t = re.sub(r"\w+", lambda m: m.group().lower() if m.group().lower() in minus or llano(m.group()) in COMUN or PLATO.fullmatch(llano(m.group())) else m.group(), t)
    t = re.sub(r"\bó\b", "o", t)
    t = re.sub(r"\w+", lambda m: (lambda w: (TILDES[w.lower()] if w.islower() else TILDES[w.lower()].capitalize()) if w.lower() in TILDES else PROPIOS.get(w, w))(m.group()), t)
    t = re.sub(r"\s+", " ", t)
    return t[0].upper() + t[1:]


def de_paginas(paginas):
    """[nombres] a partir de las páginas de la carta (HTML, o «PDF » y su texto con saltos). [] si no hay al menos tres claros."""
    buenos, vistos = [], set()
    for h in paginas:
        r, dest, ult = renglones(h), 0, -9
        minus = {w for x in r for w in x.split() if w.isalpha() and w.islower() and len(w) > 2}
        for i, x in enumerate(r):
            n = llano(PRECIO.sub("", x))
            if DESTACA.match(n):
                dest = i
            m = PRECIO.search(x)
            if not m:
                continue
            cab = x[:m.start()].strip()
            # «Croquetas de jamón … 8 €» en un renglón, o el nombre justo encima del precio
            cand = [cab] if len(cab) > 5 else [r[j] for j in range(i - 1, max(-1, i - 4, ult), -1)][::-1][:1]
            ult = i
            for c in cand:
                p = nombre(c, minus)
                k = llano(p)
                if p and k not in vistos:
                    vistos.add(k)
                    buenos.append((0 if dest and i - dest < 40 else 1, len(buenos), p))
    if len(buenos) < 3:
        return []
    # Seis, y que no sean seis croquetas: uno por palabra de comida
    buenos.sort()
    out, fam = [], set()
    paso = [b for b in buenos if b[0] == 0] + ([b for b in buenos if b[0]][::max(1, len(buenos) // 12)] + [b for b in buenos if b[0]])
    for _, _, p in paso:
        f = PLATO.search(llano(p)).group()
        if f in fam or p in out:
            continue
        fam.add(f)
        out.append(p)
        if len(out) == 6:
            break
    return out if len(out) >= 3 else []
