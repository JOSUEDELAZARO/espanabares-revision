# Revisión de fichas de españabares.es

Agentes que revisan las fichas del directorio de hostelería españabares.es, gratis y sin parar, con GitHub Actions.

- **Buscador:** busca cada ficha en varios buscadores; si uno corta, sigue el siguiente.
- **Lector:** una IA lee las páginas y devuelve la ficha corregida. Si una IA agota su cupo gratuito, sigue la siguiente (Gemini, Groq, Cerebras).
- **Revisor:** antes de borrar o cerrar una ficha, otra IA de otra empresa tiene que confirmarlo.

El servidor del sitio reparte las fichas y decide qué se escribe; este repositorio no guarda datos ni claves.
Las claves van en *Settings → Secrets and variables → Actions*: `API_URL`, `API_CLAVE`, `GEMINI_API_KEY` y, opcionales, `GROQ_API_KEY` y `CEREBRAS_API_KEY`.
