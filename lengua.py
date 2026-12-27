#!/usr/bin/env python3
"""
Corrector de verdad (no una IA) para los textos de las fichas: LanguageTool, gratuito, arrancado dentro de la propia
ejecución de GitHub (no se manda nada a nadie). Encargo del 12/12/2026: buen léxico, gramática y ortografía de España.

  avisos(texto, idioma, fuente)  lista de avisos legibles, para dárselos a la IA que corrige
  faltas(texto, fuente)          lo que NO puede quedar en un texto en castellano: si devuelve algo, no se publica
"""
import json
import re
import time
import unicodedata
import urllib.parse
import urllib.request

URL = "http://localhost:8081/v2/check"
CODIGO = {"es": "es", "en": "en-GB", "de": "de-DE"}
SIN = "TYPOGRAPHY,STYLE,REDUNDANCY,CASING,REPETITIONS_STYLE,CREATIVE_WRITING,TEXT_ANALYSIS,WIKIPEDIA"

# Palabras que en España se dicen de otra manera, o que sobran en inglés habiendo una española
DE_AQUI = {
    r"jugos?": "zumo", r"mesero[s]?|mesera[s]?": "camarero", r"platillos?": "plato", r"estacionamientos?": "aparcamiento", r"celular(es)?": "móvil",
    r"computadoras?": "ordenador", r"ordenar (comida|platos|online)": "pedir", r"ingresar (al|en el) (local|restaurante)": "entrar", r"rentar": "alquilar",
    r"locaciones?|locación": "local, sitio", r"aperturad[oa]s?|aperturar|aperturó": "abrir", r"ofertan|ofertar|oferta de manera": "ofrecer",
    r"botanas?": "aperitivo", r"cocktails?|cocteles|coctel": "cóctel, cócteles", r"cocktelería|cocteleria": "coctelería", r"delivery": "servicio a domicilio",
    r"to go|take ?-?away": "para llevar", r"indoor": "interior", r"outdoor": "exterior", r"food ?truck": "gastroneta o «food truck» si es su nombre",
    r"durazno[s]?": "melocotón", r"frijol(es)?": "alubia, judía", r"maní": "cacahuete", r"refacciones": "reformas", r"acá": "aquí", r"ustedes": "(no tratar al lector)",
    r"en base a": "a partir de, según", r"a nivel de": "en", r"bebestibles?": "bebidas", r"smoothies?": "batido", r"toppings?": "ingredientes para añadir", r"after ?works?": "copa después del trabajo", r"snacks?": "aperitivo, picoteo", r"burgers?": "hamburguesa", r"shakes?": "batido", r"finger food": "para comer con las manos", r"online": "por internet", r"parking": "aparcamiento", r"chef ejecutivo": "jefe de cocina", r"picadas": "para picar",
}

# Platos y palabras de hostelería correctas que el diccionario no trae: marcarlas tiraba textos buenos (13/12/2026)
VALEN = set("""dosa dosas idli idlis biryani biryanis korma vindaloo tikka masala naan samosa samosas pinsa pinsas gyoza gyozas fideuá fideuás tapeo tapear
brasería braserías especiada especiadas especiado especiados ramen udon yakisoba tempura teriyaki nigiri nigiris maki makis uramaki uramakis sashimi ceviche ceviches tiradito
tiraditos poke pokes bao baos kimchi dumpling dumplings wok burrata focaccia focaccias pinsería carpaccio carpaccios tataki tatakis tartar risotto risottos gnocchi ñoquis
hummus falafel kebab kebabs shawarma tzatziki arepa arepas tequeño tequeños cachapa empanadilla empanadillas birria cochinita pibil cajeta margaritas michelada micheladas
mezcal mezcales smash brioche pastrami cheesecake brownie brownies crêpe crêpes vermutería vermuterías croquetería arrocería arrocerías chiringuito marisquería
marisquerías pintxo pintxos txakoli chuletón chuletones esgarraet mollete molletes gilda gildas tandoor tandoori mutabal moutabal porter porters stout lager lagers ipa pitiusa pitiuso pitiusas pitiusos espeto espetos espetes zamburiña zamburiñas gastrobar gastrobares coctelería coctelerías
taproom sumiller sumilleres showcooking celíaco celíacos celiaco celiacos vegano veganos vegana veganas cachopo cachopos fabada marmitako escalivada coca
döner dürüm dürüms durum durums doner calçotada calçotadas calçots tosta tostas shiitake shiitakes pil gyoza gyozas hoisin latte lattes cappuccino cappuccinos montadito montaditos minicalzone minicalzones calzone calzones pancake pancakes bagel bagels bubble matcha pulled bacon cheddar mozzarella provolone
parmigiana carbonara boloñesa tagliatelle tagliatelles rigatoni ravioli raviolis tiramisú cannoli panna cotta edamame edamames wakame katsu yakitori okonomiyaki donburi pad thai curry curris satay naans raita lassi baklava kofta kibbeh babaganoush
musaka gyros souvlaki pita pitas taco tacos nacho nachos burrito burritos quesadilla quesadillas fajita fajitas enchilada enchiladas guacamole totopos pulpeira pulpeiro furancho furanchos chigre chigres txoko sagardotegi asador rostisería temaki temakis mochi mochis lahmacun lahmacuns kombucha kombuchas esfiha esfihas tortillitas rolls roll chirashi gunkan
tonkatsu karaage tonkotsu miso sriracha chipotle jalapeño jalapeños pico carnitas suadero tlayuda sopes pozole aguachile causa anticucho anticuchos lomo saltado ají picaña feijoada farofa coxinha coxinhas
açaí pierogi borsch pelmeni khachapuri khinkali injera cuscús cuscus tajín tajine tajines harira bulgur tabulé tabulé fatayer manakish kebbe labneh halloumi feta moussaka banh pho bibimbap bulgogi gochujang
matsusaka wagyu angus entrecot entrecots rubia pluma secreto torrezno torreznos zorza raxo filloa filloas grelos lacón cocochas kokotxas txangurro piparras talo talos goxua ensaimada ensaimadas sobrasada
trampó tumbet frito coca cocas llonganissa butifarra botifarra fuet mandonguilles xató romesco allioli alioli panellets xuixo gofio mojo escaldón papas ropavieja almogrote bienmesabe pestiño pestiños
salmorejo porra flamenquín flamenquines sanjacobo cazón adobo puntillitas chopitos ortiguillas tortillita pringá serranito serranitos campero camperos tardeo vermut vermuts""".split())
# PREP_VERB confunde con un verbo lo que es un nombre: «al espeto», «con choco»
# AGREEMENT_POSTPONED_ADJ se confunde en las listas: «hamburguesas, pizzas y aperitivos variados» (27/12/2026)
REGLAS_FUERA = {"PREP_VERB", "AGREEMENT_POSTPONED_ADJ"}

CON_VERBO = re.compile(r"(?i)\b(es|son|está|están|fue|va|da|dan|abre|abrió|hay|lleva|llevan|nació|nace|vive|sirven?|ofrecen?|reúnen?|unen?|tienen?|hacen?|ocupan?|"
                       r"cocinan?|asan?|miran?|preparan?|elaboran?|combinan?|mezclan?|funcionan?|encuentra|sitúa|ubica|centra|especializa|dedica|dispone|cuenta|"
                       r"propone|recibe|acoge|conserva|mantiene|destaca|forma|trabaja|trae|rinde|apuesta|celebra|organiza|permite|incluye|pertenece|recupera|"
                       r"convierte|presenta|comparte|fusiona|gira|parte|invita|sale|hornean?|fríen?|guisan?|vende|regenta|dirige|gestiona|firma|define|distingue)\b")


def _llano(t):
    t = unicodedata.normalize("NFC", (t or "").lower())
    return " " + " ".join(re.findall(r"\w+", t)) + " "


def _raiz(t):
    """Sin tildes ni plural: «montadito» vale si su web dice «montaditos», y «döner» si dice «doner» (27/12/2026)."""
    t = "".join(x for x in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(x) != "Mn")
    return {re.sub(r"(?<=\w{3})(es|s)$", "", w) for w in re.findall(r"\w+", t)} | {re.sub(r"(?<=\w{3})s$", "", w) for w in re.findall(r"\w+", t)}


# Faltas con un solo arreglo posible: se corrigen solas en vez de tirar el texto («extra picante», la coma de «pero»)
SOLAS = {"COMMA_PERO", "NO_SEPARADO", "ESPACIO_DOBLE", "WHITESPACE_RULE", "COMMA_PARENTHESIS_WHITESPACE", "DOUBLE_PUNCTUATION", "ES_WORD_REPEAT_RULE", "SPANISH_WORD_REPEAT_RULE", "COMMA_SINO", "COMMA_ASI_COMO"}


def arregla(texto):
    texto = re.sub(r"[ \t]*(?:\\n|\\r)+[ \t]*", "\n\n", texto or "")   # «\\n» escrito con letras: salía como la falta «n»
    texto = re.sub(r"\n{3,}", "\n\n", texto).strip()
    try:
        ms = _pedir(texto, "es")
    except Exception:
        return texto
    b = texto.encode("utf-16-le")
    for m in sorted(ms, key=lambda m: -m["offset"]):
        if m["rule"]["id"] in SOLAS and len(m.get("replacements") or []) == 1:
            b = b[:m["offset"] * 2] + m["replacements"][0]["value"].encode("utf-16-le") + b[(m["offset"] + m["length"]) * 2:]
    return b.decode("utf-16-le")


def lista(segundos=100):
    fin = time.time() + segundos
    while time.time() < fin:
        try:
            if _pedir("Esto es una prueba.", "es") is not None:
                return True
        except Exception:
            time.sleep(3)
    return False


def _pedir(texto, idioma):
    d = urllib.parse.urlencode({"text": texto, "language": CODIGO[idioma], "disabledCategories": SIN}).encode()
    with urllib.request.urlopen(urllib.request.Request(URL, data=d), timeout=60) as r:
        return json.loads(r.read().decode("utf-8")).get("matches") or []


def _mirar(texto, idioma, fuente):
    """(trozo, tipo, regla, mensaje, sugerencias, dudoso). Dudoso: nombre propio o palabra que usa su propia web."""
    web, raices, o = _llano(fuente), _raiz(fuente or ""), []
    for m in _pedir(texto, idioma):
        # LanguageTool cuenta en unidades UTF-16
        b = texto.encode("utf-16-le")
        tz = b[m["offset"] * 2:(m["offset"] + m["length"]) * 2].decode("utf-16-le", "ignore")
        regla, cat = m["rule"]["id"], m["rule"].get("category", {}).get("id", "")
        if idioma == "es" and (regla in REGLAS_FUERA or tz.lower() in VALEN):
            continue
        tipo = "ortografia" if m["rule"].get("issueType") == "misspelling" or "MORFOLOGIK" in regla or "SPELL" in regla else "gramatica"
        propio = bool(re.search(r"(?<![.!?»] )(?<!^)[A-ZÁÉÍÓÚÑÜ]", tz)) or tz[:1].isupper()
        dudoso = propio or (tipo == "ortografia" and (_llano(tz) in web or _raiz(tz) & raices))
        o.append((tz, tipo, regla + "/" + cat, m.get("message", ""), [r["value"] for r in m.get("replacements", [])[:3]], dudoso))
    return o


def _fuera(texto):
    o = []
    for p, bien in DE_AQUI.items():
        for m in re.finditer(r"(?<!\w)(?:" + p + r")(?!\w)", texto):   # con mayúscula será un nombre
            o.append((m.group(0), bien))
    return o


def avisos(texto, idioma, fuente=""):
    o = ["«{}»: {}{}{}".format(t, msg, " → " + " / ".join(s) if s else "", " (puede ser un nombre: si lo es, déjalo)" if d else "")
         for t, _, _, msg, s, d in _mirar(texto, idioma, fuente)]
    if idioma == "es":
        o += ["«{}» no se dice así en España → {}".format(a, b) for a, b in _fuera(texto)]
        o += ["«{}» suena a opinión de un cliente: quítalo o di el hecho concreto".format(x) for x in opiniones(texto)]
        if sin_verbo(texto):
            o.insert(0, "La primera frase no tiene verbo: conviértela en una oración completa")
    o = ["«{}» es de otro idioma: tradúcelo".format(x) for x in dict.fromkeys(mezcla(texto, idioma))] + o
    return o[:14]


def sin_verbo(texto):
    """«Es Cactus, restaurante en Es Mercadal.» es un rótulo, no una frase. El «Es» de los nombres mallorquines no cuenta como verbo."""
    primera = re.split(r"(?<=[.!?])\s", (texto or "").strip(), maxsplit=1)[0]
    primera = re.sub(r"(?<!\w)Es (?=[A-ZÁÉÍÓÚÑ])", "", primera)
    # «de cocina mediterránea», «una parte», «la firma»: ahí son nombres, no verbos
    return not CON_VERBO.search(re.sub(r"(?i)\b(de|la|su|una|con|y|en|gran|alta|buena) (cocina|cuenta|firma|forma|parte|mira|asa|vive|lleva)\b", "", primera))


# Frases de reseña de cliente: en una ficha parecen una opinión nuestra («la carta es justa y necesaria», 13/12/2026)
OPINION = re.compile(r"(?i)\b(precios? (son |muy )*(interesantes?|razonables?|buenos)|justa y necesaria|se (cocina|come) (muy )?bien|anima a repetir|repetir la visita|servicio esmerado|precios[oa]s?|servicio (diligente|rápido|excelente|impecable)|"
                     r"fácil de encontrar|relación calidad[- /]precio|(muy )?recomendable|lo recomiend[oa]n?|sin complicaciones|de buena calidad|no defrauda|vale la pena)\b")


# El agente contando lo que no ha encontrado, en vez de hablar del local («…reservar mesas para grupos, sin mencionar precios ni horarios», 25/12/2026)
META = re.compile(r"(?i)\b(sin (mencionar|especificar|indicar|detallar|precisar)\b|no se (menciona|especifica|indica|detalla|precisa)n?\b|(la|su|esta) (página )?web (no )?(indica|menciona|dice|especifica|detalla|informa|señala)\b|"
                  r"según (la|su) (página )?web|no (hay|consta) información|(los|estos) datos (facilitados|proporcionados|disponibles)|"
                  r"without (mentioning|specifying)|(is|are) not (specified|mentioned)|according to (its|the|their) website|ohne Angabe|nicht (angegeben|erwähnt)|laut (der |ihrer |seiner )?Website)")


# Una palabra inglesa suelta dentro del alemán («The Lokal bietet…»), o alemana dentro del inglés: se corrige (27/12/2026)
MEZCLA = {"de": re.compile(r"\b(The|the|and|with|of|from|which|restaurant's)\b"), "en": re.compile(r"\b(Das|das|und|mit|der|ist|eine|für)\b")}


def mezcla(texto, idioma):
    return [m.group(0) for m in MEZCLA[idioma].finditer(texto or "")] if idioma in MEZCLA else []


def opiniones(texto):
    return [m.group(0) for m in OPINION.finditer(texto or "")] + [m.group(0) for m in META.finditer(texto or "")]


def faltas(texto, fuente=""):
    return ["{} ({})".format(t, r) for t, _, r, _, _, d in _mirar(texto, "es", fuente) if not d] + ["{} (léxico)".format(a) for a, _ in _fuera(texto)] + (["primera frase sin verbo"] if sin_verbo(texto) else []) + [o + " (opinión)" for o in opiniones(texto)]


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
- «en» y «de» dicen lo mismo que el «es» ya corregido, en inglés y alemán naturales y sin errores de traducción. En alemán, los verbos separables van separados («Es bereitet Tapas zu», nunca «Es zubereitet Tapas»), las palabras españolas se traducen (leña de sarmiento es «Rebholz», no «Sarmiento-Holz») y las Islas Baleares son «Balearen».

TEXTOS
{textos}

Responde SOLO este JSON: {{"fichas":[{{"id":123,"es":"…","en":"…","de":"…"}}]}}"""
