"""Prueba del revisor con fichas públicas, buenas y estropeadas a propósito. Escribe solo códigos y números."""
import json, os, sys, time
import lengua, revisor as r
if not lengua.lista(): sys.exit("sin corrector")
s = []; t = time.time()
for f in sorted(json.load(open("prueba_casos.json", encoding="utf8")), key=lambda x: not x["espera"]):
    try: x = r.revisar(f)
    except Exception as ex: x = {"error": type(ex).__name__ + str(ex)[:80]}
    k = sorted(x.get("fallos") or {}) + (["foto"] if x.get("foto") == "no" else []) + [q for q in ("libera", "sin_prueba", "cerrado", "error") if x.get(q)]
    esp = [q for q in f["espera"].split("|") if q]
    ok = (any(q in k for q in esp) if esp else not k)
    s.append("{} {:2d} espera={} sale={} frases={} {}".format("OK " if ok else "MAL", f["id"], f["espera"] or "-", ",".join(k) or "-", x.get("frases_mal", ""), x.get("error", "") + x.get("ia", "") + " " + json.dumps(x.get("fallos") or {}, ensure_ascii=False)[:260] + x.get("foto_motivo", "")))
    if time.time() - t > 900: break
s.append(str(dict(r.CUENTA))); s.append("{:.0f} s".format(time.time() - t))
open("resultado.txt", "w", encoding="utf8").write("\n".join(s) + "\n"); print("\n".join(s))
