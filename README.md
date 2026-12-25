# Revisión de fichas de españabares.es

Agentes que revisan las fichas del directorio de hostelería españabares.es, gratis y sin parar, con GitHub Actions.

- **Buscador:** busca cada ficha en varios buscadores; si uno corta, sigue el siguiente.
- **Lector:** una IA lee las páginas y devuelve la ficha corregida. Si una IA agota su cupo gratuito, sigue la siguiente (Gemini, Groq, Cerebras).
- **Revisor:** antes de borrar o cerrar una ficha, otra IA de otra empresa tiene que confirmarlo.

El servidor del sitio reparte las fichas y decide qué se escribe; este repositorio no guarda datos ni claves.
Las claves van en *Settings → Secrets and variables → Actions*: `API_URL`, `API_CLAVE`, `GEMINI_API_KEY` y, opcionales, `GROQ_API_KEY` y `CEREBRAS_API_KEY`.

## Captador

`captador.py` completa las fichas con lo que dice la web de cada local (precio calculado desde su carta, teléfono, redes, punto del mapa y correo) y busca la web a las que no tienen. Dos trabajos en paralelo, `web` y `busca`, cada media hora. Solo rellena lo que está vacío y respeta el `robots.txt`.
Usa `API_URL` y `API_CLAVE` y, opcionales, `CAPTA_GEMINI_API_KEY` (lee cartas que son una foto) y `CAPTA_GROQ_API_KEY` (busca cuando los buscadores cortan).

## Escritor

`escritor.py` escribe la descripción de cada ficha con palabras propias, en tres idiomas, a partir de la web del propio local. Primero las que Google ya enseña. Comprueba que no copie frases ni ponga cifras que no estén en la web.

## Revisor de fotos

`fotos.py` mira las fotos de cada ficha con un modelo que se ejecuta aquí mismo (CLIP, licencia MIT), sin claves de IA ni cupos: qué es una foto del local, un plato, una carta, un cartel, un icono o una captura, y cuáles son la misma. El servidor quita lo que no es una foto y pone delante una del local.

## Localizador

`localizador.py` pone calle, código postal, teléfono y web a las fichas que solo tienen un nombre y un punto en el mapa. Usa dos fuentes abiertas, sin IA: Overture Maps (`overture.mjs` baja la publicación del mes) y CartoCiudad, del Instituto Geográfico Nacional. Cada media hora. Solo rellena lo vacío; repetidas, cerradas y vetadas las decide el servidor.
Datos: © Overture Maps Foundation, © colaboradores de OpenStreetMap; CartoCiudad CC-BY 4.0 scne.es.
