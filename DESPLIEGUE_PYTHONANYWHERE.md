# Publicar La Selva del Prado en PythonAnywhere

Guía paso a paso para poner la web en `https://TU_USUARIO.pythonanywhere.com`.
Cambia **TU_USUARIO** por tu usuario de PythonAnywhere en todos los pasos.

---

## 1. Sube el código a GitHub (desde tu PC)

Haz commit de los cambios y súbelos a tu repositorio (`la-selva-app`).
La base de datos **no** se sube a GitHub: tiene las claves (cifradas) y las ventas. Se sube aparte en el paso 4.

## 2. Descarga el código en PythonAnywhere

En PythonAnywhere abre **Consoles → Bash** y ejecuta:

```bash
git clone https://github.com/anthonyprado8080/la-selva-app.git LASELVAWEB
cd LASELVAWEB
```

> Si el repositorio es privado, GitHub te pedirá usuario y un *token* personal (no tu contraseña).

## 3. Crea el entorno virtual e instala las dependencias

En la misma consola:

```bash
mkvirtualenv --python=/usr/bin/python3.12 selva
pip install -r requirements.txt
```

## 4. La base de datos

Elige **una** de estas dos opciones:

**A. Llevar tu base actual** (con tus mesas, personal, carta y ventas):
1. En PythonAnywhere ve a **Files** y entra a `LASELVAWEB/`.
2. Crea la carpeta `instance` si no existe.
3. Dentro de `instance`, usa **Upload a file** y sube tu `instance/database.db` de la PC.

**B. Empezar con una base nueva:**

```bash
cd ~/LASELVAWEB
python -c "import app"        # crea las tablas y muestra la clave inicial del administrador
python cargar_carta.py        # carga los 42 productos de la carta con sus fotos
```

Anota la clave de administrador que aparece y luego crea mesas y personal desde **Caja y gestión**.

## 5. Crea la web app

1. Ve a la pestaña **Web → Add a new web app**.
2. Elige **Manual configuration** (no «Flask») y **Python 3.12**.
3. En **Virtualenv** escribe: `/home/TU_USUARIO/.virtualenvs/selva`
4. En **Code**:
   - Source code: `/home/TU_USUARIO/LASELVAWEB`
   - Working directory: `/home/TU_USUARIO/LASELVAWEB`

## 6. Configura el archivo WSGI

En la pestaña **Web**, abre el enlace **WSGI configuration file**, borra todo lo que tiene y pega
el contenido de `pythonanywhere_wsgi.py` (cambiando `TU_USUARIO`). Guarda.

## 7. Archivos estáticos (fotos, estilos)

En la pestaña **Web → Static files** agrega:

| URL        | Directory                                  |
|------------|--------------------------------------------|
| `/static/` | `/home/TU_USUARIO/LASELVAWEB/static`       |

## 8. Seguridad

En la pestaña **Web**:
- Activa **Force HTTPS**.
- (Opcional) Si quieres fijar tú la clave secreta de sesiones, agrégala al WSGI antes del `import`:
  `os.environ['SECRET_KEY'] = '...una cadena larga y aleatoria...'`.
  Si no lo haces, la app genera una y la guarda en `instance/secret_key`.

## 9. Publica

Pulsa el botón verde **Reload** y abre `https://TU_USUARIO.pythonanywhere.com`.

## 10. Cambia todas las claves en el servidor

Por seguridad, genera claves nuevas para el administrador, el personal y las mesas directamente en el servidor:

```bash
cd ~/LASELVAWEB
workon selva
python cambiar_claves.py
cat CLAVES_NUEVAS.txt     # anótalas en un lugar seguro
rm CLAVES_NUEVAS.txt      # y borra el archivo
```

Luego pulsa **Reload** en la pestaña Web.

---

## Actualizar la web más adelante

Cuando cambies algo en tu PC y lo subas a GitHub:

```bash
cd ~/LASELVAWEB
git pull
workon selva
pip install -r requirements.txt   # solo si cambiaron las dependencias
```

y pulsa **Reload** en la pestaña Web. La base de datos del servidor no se toca.

## Copias de seguridad

Descarga de vez en cuando `instance/database.db` desde la pestaña **Files**: ahí están tus ventas, mesas y personal.
Desde **Caja y gestión → Copia de la carta** también puedes descargar la carta con sus fotos.

## Si algo falla

- Pestaña **Web → Error log**: muestra el error exacto.
- «ModuleNotFoundError»: revisa la ruta del virtualenv (paso 5) y que corriste `pip install`.
- La página sale sin estilos: revisa el mapeo de `/static/` (paso 7).
- Una cuenta gratuita se debe renovar desde el panel cada 3 meses para que siga en línea.
