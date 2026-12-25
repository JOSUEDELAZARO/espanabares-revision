"""Qué modelos gratuitos ve cada clave (solo nombres). Se borra después de mirarlo."""
import json, os, urllib.request
def pide(u, h):
    try:
        with urllib.request.urlopen(urllib.request.Request(u, headers=dict(h, **{"User-Agent": "Mozilla/5.0"})), timeout=40) as r:
            return json.load(r)
    except Exception as e:
        return {"error": type(e).__name__ + " " + str(getattr(e, "code", ""))}
k = os.environ.get("G", "")
j = pide("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200", {"x-goog-api-key": k})
print("gemini:", ", ".join(m["name"][7:] for m in j.get("models", []) if "generateContent" in m.get("supportedGenerationMethods", [])) or j.get("error"))
j = pide("https://api.groq.com/openai/v1/models", {"Authorization": "Bearer " + os.environ.get("Q", "")})
print("groq:", ", ".join(m["id"] for m in j.get("data", [])) or j.get("error"))
