"""
El horario que un local escribe a la vista en su web («Martes a domingo de 13:00 a 16:00. Lunes cerrado»).

25/12/2026 · Hasta hoy solo se cogía el que la web declara en schema.org, que lo hace una de cada siete; en texto lo tiene la mitad.
Es estricto a propósito: un horario mal puesto manda a alguien a una puerta cerrada. Si hay temporadas, dos horarios distintos,
horas sueltas que no se entienden, «excepto…» o el horario es de la cocina, la recepción o los pedidos, no se devuelve nada.
"""
import re
import unicodedata

_D = {1: "lunes|lun|lu|monday|mondays|mon|dilluns|luns|montag|mo", 2: "martes|mar|ma|tuesday|tuesdays|tue|tues|dimarts|dienstag|di", 3: "miercoles|mier|mie|mi|wednesday|wednesdays|wed|dimecres|mercores|mittwoch",
      4: "jueves|jue|ju|thursday|thursdays|thu|thur|thurs|dijous|xoves|donnerstag", 5: "viernes|vier|vie|vi|friday|fridays|fri|divendres|venres|freitag", 6: "sabados?|sab|sa|saturdays?|sat|dissabtes?|samstag",
      7: "domingos?|dom|do|sundays?|sun|diumenges?|sonntag"}
DIA = {w: d for d, l in _D.items() for w in re.sub(r"(\w+)s\?", r"\1|\1s", l).split("|")}
LETRA = {"l": 1, "m": 2, "x": 3, "j": 4, "v": 5, "s": 6, "d": 7}
_H = r"(?:2[0-4]|[01]?\d)(?!\d)"
_T = r"(" + _H + r")(?:\s?[:.h´']\s?([0-5]\d))?\s?(?:hrs?|hs|horas|h|uhr)?\.?"
TOKEN = re.compile("|".join((
    r"(?P<tramo>(?<![\d:.,/+])" + _T + r"\s*(?:-|a|as|hasta|fins|to|bis|until)(?:\s*las?)?\s*" + _T + r"(?![\d:/])(?!\s?(?:€|euros|personas|%|am\b|pm\b)))",
    r"(?P<todos>\b(?:todos los dias|cada dia|every ?day|daily|tots els dies|todos os dias|7 dias a la semana|taglich)\b)",
    r"(?P<cerrado>\b(?:cerrad[oa]s?|closed|tancats?|geschlossen|pechado|descanso)\b)",
    r"(?P<letras>(?<![\w.'])[lmxjvsd](?:(?:\s?[-,/]\s?|\s[yae]\s)[lmxjvsd])+(?![\w']))",
    r"(?P<letra>(?<![\w.'])[lmxjvsd](?=\s?:\s?\d))",
    r"(?P<dia>\b(?:" + "|".join(sorted(DIA, key=len, reverse=True)) + r")\b)",
    r"(?P<hora>(?<![\d:.,/])" + _H + r"[:.][0-5]\d(?![\d.,/]))",
)))
TEMPORADA = re.compile(r"\b(verano|invierno|primavera|otono|temporada|summer|winter|estiu|hivern|sommer|enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre|semana santa)\b")
OTRO = re.compile(r"\b(cocina|kitchen|kuche|cuina|cocina:|almuerzos?|comidas?|cenas?|desayunos?|breakfast|brunch|lunch|dinner|recepcion|reception|domicilio|delivery|recoger|recogida|llevar|entregas?|pedidos|oficinas?|tienda|taller|"
                  r"atencion|telefon\w+|reservas|navidad|menu|desayuno|buffet|spa|piscina|happy hour|musica|dj|concierto|bar lounge|lounge|parking|misas?|clases?|autobus|bus|metro|eventos|fruhstuck|mittagessen|abendessen|mediodia|noche)\b")
ANCLA = re.compile(r"\b(horarios?|abiertos?|abrimos|abre|apertura|open|opening|hours|horaris?|obert|oberts|geoffnet|offnungszeiten|timetable|schedule|visitanos)\b")
EXCEPTO = re.compile(r"\b(excepto|salvo|except|menos|excepte)\b(?!\s*(?:los\s*)?festivos)")
ENLACE = re.compile(r"^[\s,;:.()\-/|y&eiao]*(?:(?:a|al|y|e|i|to|and|through|thru|de|del|desde|los|las|el|hasta|bis|und|from|hs?|horas|horario|abierto|open|festivos|vispera|visperas|ambos inclusive|inclusive|von)\b[\s,;:.()\-/|&]*)*$")


def llano(t):
    t = unicodedata.normalize("NFD", t.lower().replace("ñ", "n"))
    t = "".join(x for x in t if unicodedata.category(x) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[–—−‐‑→~]", "-", t))


def _hora(h, m, fin):
    h, m = int(h), m or "00"
    if h == 24:
        return "24:00" if m == "00" else ""
    return "24:00" if fin and h == 0 and m == "00" else "{:02d}:{}".format(h, m)


def _serie(partes, unir):
    """Días sueltos y rangos. partes: [días]; unir: lo que hay entre uno y otro."""
    out, i = [], 0
    while i < len(partes):
        d = partes[i]
        if i + 1 < len(partes) and re.search(r"(^|\s)(a|al|to|through|thru|hasta|bis)(\s|$)|^\s*-\s*$", unir[i]):
            while d != partes[i + 1]:
                out.append(d)
                d = d % 7 + 1
            out.append(d)
            i += 2
        else:
            out.append(d)
            i += 1
    return list(dict.fromkeys(out))


def bloques(t):
    """Los grupos de días y horas seguidos que hay en un texto ya llano: [(inicio, fin, [(tipo, valor, inicio, fin)…])]."""
    out, ult = [], None
    for m in TOKEN.finditer(t):
        k = m.lastgroup if m.lastgroup in ("tramo", "todos", "cerrado", "letras", "letra", "dia", "hora") else next(x for x in ("tramo", "todos", "cerrado", "letras", "letra", "dia", "hora") if m.group(x))
        if k == "tramo":
            g = re.match(_T + r"\s*(?:-|a|as|hasta|fins|to|bis|until)(?:\s*las?)?\s*" + _T, m.group())
            # «9 a 15» sin minutos ni «h» puede ser cualquier cosa
            if not g or not (g.group(2) or g.group(4) or re.search(r"\d\s?h", m.group())):
                continue
            v = [_hora(g.group(1), g.group(2), False), _hora(g.group(3), g.group(4), True)]
        elif k == "dia":
            v = DIA[m.group()]
        elif k == "letra":
            k, v = "dia", LETRA[m.group()]
        elif k == "letras":
            l = re.findall(r"[lmxjvsd]", m.group())
            v = _serie([LETRA[x] for x in l], [re.sub(r"[a](?!\w)", " a ", x) for x in re.split(r"[lmxjvsd]", m.group())[1:-1]])
        else:
            v = m.group()
        if ult and m.start() - ult <= 45 and not OTRO.search(t[ult:m.start()]):
            out[-1][2].append((k, v, m.start(), m.end()))
            out[-1][1] = m.end()
        else:
            out.append([m.start(), m.end(), [(k, v, m.start(), m.end())]])
        ult = m.end()
    return out


def semana(t, b):
    """La semana de un bloque, o None si algo no cuadra."""
    ini, fin, tk = b
    if any(k == "hora" for k, *_ in tk) or not any(k in ("dia", "letras", "todos") for k, *_ in tk) or not any(k == "tramo" for k, *_ in tk):
        return None
    if EXCEPTO.search(t[ini:fin + 25]):
        return None
    sem, dicho = {d: [] for d in range(1, 8)}, set()
    dias, partes, unir, ya = [], [], [], False   # ya: el grupo de días tiene horas o «cerrado»
    antes = None
    # «De 12:00 a 24:00 de lunes a domingo»: las horas delante
    if tk[0][0] == "tramo":
        n = [i for i, x in enumerate(tk) if x[0] != "tramo"]
        if not n or any(x[0] in ("tramo", "cerrado") for x in tk[n[0]:]):
            return None
        tk = tk[n[0]:] + tk[:n[0]]
    # «… Cerrado sábado, domingo y festivos» al final: el cierre va delante de sus días
    i = len(tk) - 1
    while i > 0 and tk[i][0] in ("dia", "letras"):
        i -= 1
    finales, nocturno = [], False
    if 0 < i < len(tk) - 1 and tk[i][0] == "cerrado" and re.match(r"^[\s:,]*(?:(?:los|el|on|per|por)\s)*$", t[tk[i][3]:tk[i + 1][2]]):
        c = tk[i + 1:]
        if any(k == "letras" for k, *_ in c) and len(c) > 1:
            return None
        finales = c[0][1] if c[0][0] == "letras" else _serie([x[1] for x in c], [t[c[j][3]:c[j + 1][2]] for j in range(len(c) - 1)])
        cola = t[c[-1][3]:c[-1][3] + 22]
        nocturno = bool(re.match(r"\W*(?:por la |a la )?(noches?|nit|night)\b", cola))
        if not nocturno and re.match(r"\W*(?:por la |a la |al )?(tardes?|mediodia|mananas?|migdia|vespre)\b", cola):
            return None
        tk = tk[:i]
    def cierra():
        nonlocal dias, partes, unir
        if partes:
            dias = _serie(partes, unir)
            partes, unir = [], []
    for k, v, a, z in tk:
        if k in ("dia", "letras", "todos"):
            if ya:
                dias, partes, unir, ya = [], [], [], False
            if k == "dia":
                if partes:
                    if not ENLACE.match(t[antes:a]):
                        return None
                    unir.append(t[antes:a])
                partes.append(v)
            else:
                cierra()
                dias = list(range(1, 8)) if k == "todos" else v
        else:
            cierra()
            if not dias:
                if k == "cerrado":
                    continue
                return None
            if k == "cerrado":
                # «Cerrado domingos noche» no cierra el domingo; «Domingo cerrado» sí
                if re.match(r"[\s,.:()-]*(por|del? (?:la|\d)|hasta|tardes?|noches?)\b", t[z:z + 14]) or re.search(r"\b(noches?|tardes?|nit)\W*$", t[max(0, a - 10):a]):
                    return None
                for d in dias:
                    sem[d] = []
                    dicho.add(d)
            else:
                if not all(v) or v[0] == v[1]:
                    return None
                for d in dias:
                    if v not in sem[d]:
                        sem[d].append(list(v))
                    dicho.add(d)
            ya = True
        antes = z
    if partes or (dias and not ya):   # días al final sin horas: el bloque está cortado
        return None
    for d in finales:
        sem[d] = [x for x in sem[d] if x[0] < "18:30"] if nocturno else []
        dicho.add(d)
    for d in sem:
        sem[d].sort()
        f = ""
        for a, c in sem[d]:
            if "00:30" <= a < "05:00" or (c < a and c > "07:00") or (f and a < f):
                return None
            f = "24:00" if c < a else c
        if len(sem[d]) > 3:
            return None
    if sum(1 for d in sem if sem[d]) < 2:
        return None
    faltan = [d for d in sem if d not in dicho]
    # Los días que no nombra están cerrados solo si son uno o dos seguidos («Martes a domingo»)
    if len(faltan) > 2 or (len(faltan) == 2 and (faltan[1] - faltan[0]) % 7 not in (1, 6)):
        return None
    return sem


def de_texto(textos):
    """El horario de una web a partir del texto de sus páginas, en la forma del servidor, o None."""
    halladas = []
    for x in textos:
        t = llano(x)
        for b in bloques(t):
            if not any(k == "tramo" for k, *_ in b[2]) or not any(k in ("dia", "letras", "todos") for k, *_ in b[2]):
                continue
            alrededor = t[max(0, b[0] - 70):b[1] + 40]
            if TEMPORADA.search(alrededor):
                return None
            previo = t[max(0, b[0] - 60):b[0]]
            a, o = [m.end() for m in ANCLA.finditer(previo)], [m.end() for m in OTRO.finditer(previo)]
            if o and (not a or o[-1] > a[-1]) and len(previo) - o[-1] < 55:
                continue   # el horario de la cocina, de los desayunos, de los pedidos…
            s = semana(t, b)
            ndias = len({d for k, v, *_ in b[2] for d in ([v] if k == "dia" else v if k == "letras" else range(1, 8) if k == "todos" else [])})
            if not a and ndias < 3 and not any(k == "todos" for k, *_ in b[2]):
                if s is None:
                    continue
            if s is None:
                return None   # hay un horario y no se entiende entero: mejor nada
            if s not in halladas:
                halladas.append(s)
    return {str(d): v for d, v in halladas[0].items()} if len(halladas) == 1 else None


def iguales(a, b):
    """El mismo horario, dando por igual cerrar a las 23:59 que a las 24:00."""
    f = lambda s: [[[x, "24:00" if y in ("23:59", "00:00") else y] for x, y in sorted(map(list, s[str(d)]))] for d in range(1, 8)]
    return f(a) == f(b)
