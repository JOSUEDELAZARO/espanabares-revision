"""Prueba de modelos gratuitos con el encargo real y un local inventado. Se borra después."""
import concurrent.futures as cf, json, os, time, urllib.request, urllib.error
import escritor as e
W = "Bar Prueba Marinera. Desde 1978 en el puerto. Nuestra cocina: arroz caldoso con bogavante, sardinas a la brasa, calamares en su tinta y tarta de queso al horno. Guisos a fuego lento con pescado de la lonja que llega cada mañana. Terraza cubierta con vistas a los barcos y salón interior con vigas de madera para 40 personas. Menú del día de lunes a viernes. Se admiten grupos con reserva. Abrimos también para desayunos con molletes y zumo. Cocina sin gluten bajo aviso. Segunda generación de la familia al frente."
L = "── id 7 ──\nDatos: " + json.dumps({"nombre": "Bar Prueba Marinera", "tipo": "Restaurante", "direccion": "Calle del Muelle, 3", "ciudad": "Santoña", "provincia": "Cantabria"}, ensure_ascii=False) + "\nArranque: " + e.ARRANQUES[0] + "\nSu web dice:\n" + W
P = e.ENCARGO.format(n=1, locales=L, gastados="«# es un…»")
def uno(x):
    prov, m = x; t0 = time.time()
    if prov == "g":
        cu = {"contents": [{"role": "user", "parts": [{"text": P}]}], "generationConfig": {"temperature": 0.6, "maxOutputTokens": 12000}}
        if not m.startswith("gemma"): cu["generationConfig"].update(responseMimeType="application/json", responseSchema=e.FORMA)
        u, h = "https://generativelanguage.googleapis.com/v1beta/models/" + m + ":generateContent", {"x-goog-api-key": e.c.GEMINI}
    else:
        cu = {"model": m, "temperature": 0.6, "max_tokens": 3000, "messages": [{"role": "user", "content": P}]}
        u, h = "https://api.groq.com/openai/v1/chat/completions", {"Authorization": "Bearer " + e.c.GROQ}
    cod, t = e.agente.http(u, cu, h, timeout=170)
    if cod != 200: return m, cod, round(time.time() - t0), t.replace("\n", " ")[:260]
    j = json.loads(t)
    t = "".join(p.get("text", "") for p in j["candidates"][0]["content"].get("parts", []) if not p.get("thought")) if prov == "g" else j["choices"][0]["message"]["content"]
    r = e.fichas_de(t)
    return m, cod, round(time.time() - t0), (r[0].get("es", "") + "\n   DE " + r[0].get("de", "")[:260]) if r else "NO VALE " + t[:120].replace("\n", " ")
if __name__ == "__main__":
    req = urllib.request.Request("https://api.groq.com/openai/v1/models", headers={"Authorization": "Bearer " + e.c.GROQ, "User-Agent": "Mozilla/5.0"})
    ids = [m["id"] for m in json.load(urllib.request.urlopen(req))["data"]]
    print("groq:", ids[:14]); print("groq:", ids[14:])
    M = [("g", m) for m in "gemini-2.5-flash gemini-2.5-flash-lite gemini-3-flash-preview gemini-3.1-flash-lite gemini-3.6-flash gemma-4-31b-it gemma-4-26b-a4b-it".split()] + [("q", m) for m in ids if any(k in m for k in ("kimi", "qwen", "70b", "maverick", "gemma"))]
    with cf.ThreadPoolExecutor(12) as x:
        for r in x.map(uno, M):
            print("=====", *r[:3], "s"); print(r[3]); 
