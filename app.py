import os
import sqlite3
import uuid
from datetime import datetime
from functools import wraps
from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash,
    send_from_directory,
)
from werkzeug.utils import secure_filename

from himnario import HIMNARIO


app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "cambia-esta-clave-en-produccion-2026")
app.config["MAX_CONTENT_LENGTH"] = 150 * 1024 * 1024  # 150 MB

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("DB_PATH", os.path.join(BASE_DIR, "servicio_canto.db"))
UPLOAD_DIR = os.environ.get("UPLOAD_DIR", os.path.join(BASE_DIR, "uploads", "recursos"))
os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
os.makedirs(UPLOAD_DIR, exist_ok=True)

ADMIN_USER = os.environ.get("ADMIN_USER", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "CantoAdmin2026")

CULTOS_PERMITIDOS = (
    "Culto de Lunes",
    "Culto de Miércoles",
    "Culto de Sábado",
    "Sociedad de Jóvenes",
)

DIA_A_CULTO = {
    "Lunes": "Culto de Lunes",
    "Miércoles": "Culto de Miércoles",
    "Sábado": "Culto de Sábado",
    "Sociedad de Jóvenes": "Sociedad de Jóvenes",
}

CULTO_A_DIA = {v: k for k, v in DIA_A_CULTO.items()}

ORDEN_CALENDARIO = {
    "Lunes": 0,
    "Miércoles": 1,
    "Sábado": 2,
    "Sociedad de Jóvenes": 3,
}

CATEGORIAS_RECURSOS = (
    "Himnos",
    "Coritos",
    "Cantos",
    "Materiales",
)

SECCIONES_VALIDAS = {
    "inicio",
    "calendario",
    "anuncios",
    "recursos",
    "himnos",
    "usuarios",
    "editar-inicio",
}

EXTENSIONES_PERMITIDAS = {
    "mp3", "wav", "ogg", "m4a", "aac",
    "mp4", "mov", "webm", "mkv",
    "doc", "docx",
    "ppt", "pptx",
    "pdf",
    "xls", "xlsx",
    "txt",
}


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def extension_permitida(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in EXTENSIONES_PERMITIDAS


def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS inicio (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            culto TEXT NOT NULL,
            hora_inicio TEXT NOT NULL,
            directora TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS inicio_info (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            culto TEXT NOT NULL DEFAULT 'Culto de Sábado',
            directora TEXT NOT NULL DEFAULT 'Por confirmar',
            hora_inicio TEXT NOT NULL DEFAULT '08:30',
            actualizado_en TEXT NOT NULL DEFAULT ''
        )
    """)

    cols = {row["name"] for row in cur.execute("PRAGMA table_info(inicio_info)").fetchall()}
    if "hora_inicio" not in cols:
        cur.execute("ALTER TABLE inicio_info ADD COLUMN hora_inicio TEXT NOT NULL DEFAULT '08:30'")

    cur.execute("SELECT id FROM inicio_info WHERE id = 1")
    if not cur.fetchone():
        cur.execute(
            "INSERT INTO inicio_info (id, culto, directora, hora_inicio, actualizado_en) "
            "VALUES (1, 'Culto de Sábado', 'Por confirmar', '08:30', ?)",
            (datetime.now().strftime("%Y-%m-%d %H:%M"),),
        )

    cur.execute("""
        CREATE TABLE IF NOT EXISTS anuncios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            titulo TEXT NOT NULL,
            texto TEXT NOT NULL,
            creado_en TEXT NOT NULL,
            actualizado_en TEXT NOT NULL
        )
    """)

    count_anuncios = cur.execute("SELECT COUNT(*) AS total FROM anuncios").fetchone()["total"]
    if count_anuncios == 0:
        ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
        cur.executemany(
            "INSERT INTO anuncios (titulo, texto, creado_en, actualizado_en) VALUES (?, ?, ?, ?)",
            [
                (
                    "Ensayo general",
                    "Este viernes a las 6:30 p. m. en el santuario principal.",
                    ahora,
                    ahora,
                ),
                (
                    "Repertorio del mes",
                    "Revisa los cantos y pistas asignadas en la pestaña Recursos.",
                    ahora,
                    ahora,
                ),
            ],
        )

    cur.execute("""
        CREATE TABLE IF NOT EXISTS recursos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            titulo TEXT NOT NULL,
            categoria TEXT NOT NULL DEFAULT 'Materiales',
            nombre_archivo TEXT NOT NULL,
            archivo_guardado TEXT NOT NULL UNIQUE,
            extension TEXT NOT NULL,
            tamano_kb INTEGER NOT NULL DEFAULT 0,
            subido_en TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS calendario_cultos (
            dia TEXT PRIMARY KEY,
            culto TEXT NOT NULL,
            hora_inicio TEXT NOT NULL DEFAULT '08:30',
            asignado TEXT NOT NULL DEFAULT 'Por confirmar',
            fecha TEXT NOT NULL DEFAULT ''
        )
    """)

    cal_cols = {row["name"] for row in cur.execute("PRAGMA table_info(calendario_cultos)").fetchall()}
    if "fecha" not in cal_cols:
        cur.execute("ALTER TABLE calendario_cultos ADD COLUMN fecha TEXT NOT NULL DEFAULT ''")

    defaults_calendario = [
        ("Lunes", "Culto de Lunes", "18:30", "Por confirmar", ""),
        ("Miércoles", "Culto de Miércoles", "18:30", "Por confirmar", ""),
        ("Sábado", "Culto de Sábado", "08:30", "Por confirmar", ""),
        ("Sociedad de Jóvenes", "Sociedad de Jóvenes", "16:00", "Por confirmar", ""),
    ]
    for dia, culto, hora, asignado, fecha in defaults_calendario:
        cur.execute(
            "INSERT OR IGNORE INTO calendario_cultos (dia, culto, hora_inicio, asignado, fecha) "
            "VALUES (?, ?, ?, ?, ?)",
            (dia, culto, hora, asignado, fecha),
        )

    cur.execute("""
        CREATE TABLE IF NOT EXISTS eventos_calendario (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha TEXT NOT NULL,
            titulo TEXT NOT NULL,
            hora_inicio TEXT NOT NULL DEFAULT '',
            asignado TEXT NOT NULL DEFAULT '',
            culto TEXT NOT NULL DEFAULT '',
            creado_en TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS conteo_himnos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            himno TEXT NOT NULL,
            culto TEXT NOT NULL,
            veces INTEGER NOT NULL DEFAULT 1,
            actualizado_en TEXT NOT NULL,
            UNIQUE(himno, culto)
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS usuarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre TEXT NOT NULL,
            rol TEXT NOT NULL DEFAULT 'Integrante',
            codigo_acceso TEXT NOT NULL UNIQUE,
            activo INTEGER NOT NULL DEFAULT 1,
            creado_en TEXT NOT NULL
        )
    """)

    conn.commit()
    conn.close()


init_db()


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("is_admin"):
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return decorated


def director_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("director_id"):
            return redirect(url_for("director_login"))
        return f(*args, **kwargs)
    return decorated


def marcar_actualizacion(conn):
    conn.execute(
        "UPDATE inicio_info SET actualizado_en = ? WHERE id = 1",
        (datetime.now().strftime("%Y-%m-%d %H:%M"),),
    )


def redir_panel(default_sec="inicio"):
    sec = request.form.get("seccion_activa", "").strip().lower()
    if sec not in SECCIONES_VALIDAS:
        sec = default_sec
    return redirect(url_for("admin_panel", sec=sec))


def sincronizar_evento_calendario(conn, fecha, culto, hora_inicio, asignado, ahora):
    if not fecha:
        return
    try:
        datetime.strptime(fecha, "%Y-%m-%d")
    except ValueError:
        return

    existente = conn.execute(
        "SELECT id FROM eventos_calendario WHERE fecha = ? AND culto = ?",
        (fecha, culto),
    ).fetchone()

    if existente:
        conn.execute(
            """
            UPDATE eventos_calendario
            SET titulo = ?, hora_inicio = ?, asignado = ?
            WHERE id = ?
            """,
            (culto, hora_inicio, asignado, existente["id"]),
        )
    else:
        conn.execute(
            """
            INSERT INTO eventos_calendario (fecha, titulo, hora_inicio, asignado, culto, creado_en)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (fecha, culto, hora_inicio, asignado, culto, ahora),
        )


def obtener_fecha_culto(conn, culto):
    dia = CULTO_A_DIA.get(culto)
    if dia:
        fila = conn.execute(
            "SELECT fecha FROM calendario_cultos WHERE dia = ?",
            (dia,),
        ).fetchone()
        if fila and fila["fecha"]:
            return fila["fecha"]

    evento = conn.execute(
        "SELECT fecha FROM eventos_calendario WHERE culto = ? ORDER BY fecha DESC, id DESC LIMIT 1",
        (culto,),
    ).fetchone()
    return evento["fecha"] if evento else ""


@app.errorhandler(413)
def archivo_muy_grande(_error):
    flash("El archivo supera el límite permitido (150 MB).", "error")
    return redirect(url_for("admin_panel", sec="recursos"))


@app.route("/")
def index():
    if session.get("is_admin"):
        return redirect(url_for("admin_panel"))
    if session.get("director_id"):
        return redirect(url_for("director_panel"))
    return redirect(url_for("director_login"))


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()

        if username == ADMIN_USER and password == ADMIN_PASSWORD:
            session.clear()
            session["is_admin"] = True
            return redirect(url_for("admin_panel"))
        flash("Usuario o contraseña de administrador incorrectos.", "error")

    return render_template("admin_login.html")


@app.route("/admin/logout")
def admin_logout():
    session.pop("is_admin", None)
    return redirect(url_for("admin_login"))


@app.route("/admin")
@admin_required
def admin_panel():
    conn = get_db()
    inicio = conn.execute("SELECT * FROM inicio_info WHERE id = 1").fetchone()
    if inicio["culto"] not in CULTOS_PERMITIDOS:
        conn.execute("UPDATE inicio_info SET culto = 'Culto de Sábado' WHERE id = 1")
        conn.commit()
        inicio = conn.execute("SELECT * FROM inicio_info WHERE id = 1").fetchone()

    filas_cal = conn.execute("SELECT * FROM calendario_cultos").fetchall()
    calendario = sorted(filas_cal, key=lambda r: ORDEN_CALENDARIO.get(r["dia"], 99))
    calendario_map = {
        r["dia"]: {
            "culto": r["culto"],
            "hora_inicio": r["hora_inicio"],
            "asignado": r["asignado"],
            "fecha": r["fecha"] or "",
        }
        for r in calendario
    }

    fecha_inicio = obtener_fecha_culto(conn, inicio["culto"])

    eventos_calendario = conn.execute(
        "SELECT id, fecha, titulo, hora_inicio, asignado, culto, creado_en "
        "FROM eventos_calendario ORDER BY fecha ASC, hora_inicio ASC, id ASC"
    ).fetchall()

    anuncios = conn.execute("SELECT * FROM anuncios ORDER BY id DESC").fetchall()
    recursos = conn.execute("SELECT * FROM recursos ORDER BY id DESC").fetchall()
    conteo_himnos = conn.execute(
        "SELECT * FROM conteo_himnos ORDER BY veces DESC, himno ASC"
    ).fetchall()
    totales_por_culto = {c: 0 for c in CULTOS_PERMITIDOS}
    for row in conteo_himnos:
        if row["culto"] in totales_por_culto:
            totales_por_culto[row["culto"]] += row["veces"]

    stats_himnos = conn.execute("""
        SELECT
            himno,
            SUM(veces) AS total,
            SUM(CASE WHEN culto = 'Culto de Lunes' THEN veces ELSE 0 END) AS lunes,
            SUM(CASE WHEN culto = 'Culto de Miércoles' THEN veces ELSE 0 END) AS miercoles,
            SUM(CASE WHEN culto = 'Culto de Sábado' THEN veces ELSE 0 END) AS sabado,
            SUM(CASE WHEN culto = 'Sociedad de Jóvenes' THEN veces ELSE 0 END) AS jovenes
        FROM conteo_himnos
        GROUP BY himno
        ORDER BY total DESC, himno ASC
    """).fetchall()

    stats_himnos_data = [
        {
            "himno": row["himno"],
            "total": row["total"],
            "lunes": row["lunes"],
            "miercoles": row["miercoles"],
            "sabado": row["sabado"],
            "jovenes": row["jovenes"],
        }
        for row in stats_himnos
    ]

    usuarios = conn.execute("SELECT * FROM usuarios ORDER BY id DESC").fetchall()
    conn.close()

    return render_template(
        "admin_panel.html",
        inicio=inicio,
        fecha_inicio=fecha_inicio,
        calendario=calendario,
        calendario_map=calendario_map,
        eventos_calendario=[dict(e) for e in eventos_calendario],
        anuncios=anuncios,
        recursos=recursos,
        conteo_himnos=conteo_himnos,
        totales_por_culto=totales_por_culto,
        stats_himnos_data=stats_himnos_data,
        himnario=HIMNARIO,
        usuarios=usuarios,
        cultos=CULTOS_PERMITIDOS,
        categorias_recursos=CATEGORIAS_RECURSOS,
    )


@app.route("/admin/inicio", methods=["POST"])
@admin_required
def actualizar_inicio():
    culto = request.form.get("culto", "").strip()
    asignado = request.form.get("directora", "").strip()
    hora_inicio = request.form.get("hora_inicio", "").strip()
    fecha = request.form.get("fecha", "").strip()

    if culto not in CULTOS_PERMITIDOS:
        flash("Culto no permitido.", "error")
        return redir_panel("editar-inicio")

    if not asignado or not hora_inicio:
        flash("Completa la hora de inicio y a quién le toca el servicio de canto.", "error")
        return redir_panel("editar-inicio")

    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    dia = CULTO_A_DIA[culto]

    conn = get_db()
    conn.execute(
        """
        UPDATE inicio_info
        SET culto = ?, directora = ?, hora_inicio = ?, actualizado_en = ?
        WHERE id = 1
        """,
        (culto, asignado, hora_inicio, ahora),
    )
    if fecha:
        conn.execute(
            "UPDATE calendario_cultos SET hora_inicio = ?, asignado = ?, fecha = ? WHERE dia = ?",
            (hora_inicio, asignado, fecha, dia),
        )
        sincronizar_evento_calendario(conn, fecha, culto, hora_inicio, asignado, ahora)
    else:
        conn.execute(
            "UPDATE calendario_cultos SET hora_inicio = ?, asignado = ? WHERE dia = ?",
            (hora_inicio, asignado, dia),
        )
    conn.commit()
    conn.close()
    flash("Asignación del servicio de canto guardada.", "success")
    return redir_panel("editar-inicio")


@app.route("/admin/calendario/guardar", methods=["POST"])
@admin_required
def guardar_calendario():
    dia = request.form.get("dia", "").strip()
    hora_inicio = request.form.get("hora_inicio", "").strip()
    asignado = request.form.get("asignado", "").strip()
    fecha = request.form.get("fecha", "").strip()
    marcar_inicio = request.form.get("marcar_inicio") == "1"

    if dia not in DIA_A_CULTO:
        flash("Culto no válido.", "error")
        return redir_panel("calendario")

    if not hora_inicio or not asignado:
        flash("Indica la hora de inicio y a quién le toca el servicio.", "error")
        return redir_panel("calendario")

    culto = DIA_A_CULTO[dia]
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")

    conn = get_db()
    conn.execute(
        "UPDATE calendario_cultos SET hora_inicio = ?, asignado = ?, fecha = ? WHERE dia = ?",
        (hora_inicio, asignado, fecha, dia),
    )
    sincronizar_evento_calendario(conn, fecha, culto, hora_inicio, asignado, ahora)

    if marcar_inicio:
        conn.execute(
            """
            UPDATE inicio_info
            SET culto = ?, directora = ?, hora_inicio = ?, actualizado_en = ?
            WHERE id = 1
            """,
            (culto, asignado, hora_inicio, ahora),
        )

    conn.commit()
    conn.close()
    flash(
        f"{culto} actualizado" + (" y mostrado en Inicio." if marcar_inicio else "."),
        "success",
    )
    return redir_panel("calendario")


@app.route("/admin/anuncios/publicar", methods=["POST"])
@admin_required
def publicar_anuncio():
    titulo = request.form.get("titulo", "").strip()
    texto = request.form.get("texto", "").strip()

    if not titulo or not texto:
        flash("Escribe el título y el detalle del anuncio.", "error")
        return redir_panel("anuncios")

    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    conn = get_db()
    conn.execute(
        "INSERT INTO anuncios (titulo, texto, creado_en, actualizado_en) VALUES (?, ?, ?, ?)",
        (titulo, texto, ahora, ahora),
    )
    marcar_actualizacion(conn)
    conn.commit()
    conn.close()
    flash("Anuncio publicado en Inicio.", "success")
    return redir_panel("anuncios")


@app.route("/admin/anuncios/editar/<int:anuncio_id>", methods=["POST"])
@admin_required
def editar_anuncio(anuncio_id):
    titulo = request.form.get("titulo", "").strip()
    texto = request.form.get("texto", "").strip()

    if not titulo or not texto:
        flash("El título y el detalle no pueden quedar vacíos.", "error")
        return redir_panel("anuncios")

    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    conn = get_db()
    conn.execute(
        "UPDATE anuncios SET titulo = ?, texto = ?, actualizado_en = ? WHERE id = ?",
        (titulo, texto, ahora, anuncio_id),
    )
    marcar_actualizacion(conn)
    conn.commit()
    conn.close()
    flash("Anuncio actualizado.", "success")
    return redir_panel("anuncios")


@app.route("/admin/anuncios/eliminar/<int:anuncio_id>", methods=["POST"])
@admin_required
def eliminar_anuncio(anuncio_id):
    conn = get_db()
    conn.execute("DELETE FROM anuncios WHERE id = ?", (anuncio_id,))
    marcar_actualizacion(conn)
    conn.commit()
    conn.close()
    flash("Anuncio eliminado.", "success")
    return redir_panel("anuncios")


@app.route("/admin/recursos/subir", methods=["POST"])
@admin_required
def subir_recurso():
    titulo = request.form.get("titulo", "").strip()
    categoria = request.form.get("categoria", "Materiales").strip()
    if categoria not in CATEGORIAS_RECURSOS:
        categoria = "Materiales"
    archivo = request.files.get("archivo")

    if not archivo or not archivo.filename:
        flash("Selecciona un archivo para subir.", "error")
        return redir_panel("recursos")

    nombre_seguro = secure_filename(archivo.filename)
    if not nombre_seguro or not extension_permitida(nombre_seguro):
        flash(
            "Formato no permitido. Usa MP3, MP4, Word, PowerPoint, PDF, Excel o TXT.",
            "error",
        )
        return redir_panel("recursos")

    extension = nombre_seguro.rsplit(".", 1)[1].lower()
    archivo_guardado = f"{uuid.uuid4().hex}_{nombre_seguro}"
    ruta_destino = os.path.join(UPLOAD_DIR, archivo_guardado)
    archivo.save(ruta_destino)

    tamano_kb = max(1, os.path.getsize(ruta_destino) // 1024)
    titulo_final = titulo or nombre_seguro

    conn = get_db()
    conn.execute(
        """
        INSERT INTO recursos (titulo, categoria, nombre_archivo, archivo_guardado, extension, tamano_kb, subido_en)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            titulo_final,
            categoria,
            nombre_seguro,
            archivo_guardado,
            extension,
            tamano_kb,
            datetime.now().strftime("%Y-%m-%d %H:%M"),
        ),
    )
    conn.commit()
    conn.close()
    flash(f"Recurso '{titulo_final}' subido en {categoria}.", "success")
    return redir_panel("recursos")


@app.route("/recursos/archivo/<archivo_guardado>")
def descargar_recurso(archivo_guardado):
    if not session.get("is_admin") and not session.get("director_id"):
        return redirect(url_for("director_login"))
    nombre_seguro = secure_filename(archivo_guardado)
    return send_from_directory(UPLOAD_DIR, nombre_seguro, as_attachment=True)


@app.route("/admin/recursos/eliminar/<int:recurso_id>", methods=["POST"])
@admin_required
def eliminar_recurso(recurso_id):
    conn = get_db()
    fila = conn.execute("SELECT archivo_guardado FROM recursos WHERE id = ?", (recurso_id,)).fetchone()
    if fila:
        ruta = os.path.join(UPLOAD_DIR, fila["archivo_guardado"])
        if os.path.exists(ruta):
            os.remove(ruta)
        conn.execute("DELETE FROM recursos WHERE id = ?", (recurso_id,))
        conn.commit()
    conn.close()
    flash("Recurso eliminado.", "success")
    return redir_panel("recursos")


@app.route("/admin/himnos/registrar", methods=["POST"])
@admin_required
def registrar_himno():
    himno = request.form.get("himno", "").strip()
    culto = request.form.get("culto", "").strip()
    try:
        veces = max(1, int(request.form.get("veces", "1")))
    except ValueError:
        veces = 1

    if not himno:
        flash("Selecciona o escribe el número o nombre del himno.", "error")
        return redir_panel("himnos")

    if culto not in CULTOS_PERMITIDOS:
        flash("Culto no permitido.", "error")
        return redir_panel("himnos")

    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    conn = get_db()
    existente = conn.execute(
        "SELECT id, veces FROM conteo_himnos WHERE himno = ? AND culto = ?",
        (himno, culto),
    ).fetchone()

    if existente:
        conn.execute(
            "UPDATE conteo_himnos SET veces = veces + ?, actualizado_en = ? WHERE id = ?",
            (veces, ahora, existente["id"]),
        )
    else:
        conn.execute(
            """
            INSERT INTO conteo_himnos (himno, culto, veces, actualizado_en)
            VALUES (?, ?, ?, ?)
            """,
            (himno, culto, veces, ahora),
        )
    conn.commit()
    conn.close()
    flash(f"Registrado '{himno}' en {culto}.", "success")
    return redir_panel("himnos")


@app.route("/admin/himnos/ajustar/<int:registro_id>/<accion>", methods=["POST"])
@admin_required
def ajustar_himno(registro_id, accion):
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    conn = get_db()
    fila = conn.execute("SELECT veces FROM conteo_himnos WHERE id = ?", (registro_id,)).fetchone()
    if fila:
        if accion == "mas":
            conn.execute(
                "UPDATE conteo_himnos SET veces = veces + 1, actualizado_en = ? WHERE id = ?",
                (ahora, registro_id),
            )
        elif accion == "menos":
            nuevo = fila["veces"] - 1
            if nuevo <= 0:
                conn.execute("DELETE FROM conteo_himnos WHERE id = ?", (registro_id,))
            else:
                conn.execute(
                    "UPDATE conteo_himnos SET veces = ?, actualizado_en = ? WHERE id = ?",
                    (nuevo, ahora, registro_id),
                )
        conn.commit()
    conn.close()
    return redir_panel("himnos")


@app.route("/admin/himnos/eliminar/<int:registro_id>", methods=["POST"])
@admin_required
def eliminar_himno(registro_id):
    conn = get_db()
    conn.execute("DELETE FROM conteo_himnos WHERE id = ?", (registro_id,))
    conn.commit()
    conn.close()
    flash("Registro de himno eliminado.", "success")
    return redir_panel("himnos")


@app.route("/admin/usuarios/crear", methods=["POST"])
@admin_required
def crear_usuario():
    nombre = request.form.get("nombre", "").strip()
    rol = request.form.get("rol", "Integrante").strip()
    codigo = request.form.get("codigo_acceso", "").strip().upper()

    if not nombre or not codigo:
        flash("Completa el nombre y el código de acceso.", "error")
        return redir_panel("usuarios")

    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO usuarios (nombre, rol, codigo_acceso, activo, creado_en) VALUES (?, ?, ?, 1, ?)",
            (nombre, rol, codigo, datetime.now().strftime("%Y-%m-%d %H:%M")),
        )
        conn.commit()
        flash(f"Credencial creada para {nombre} ({codigo}).", "success")
    except sqlite3.IntegrityError:
        flash("Ese código ya existe. Elige otro.", "error")
    finally:
        conn.close()

    return redir_panel("usuarios")


@app.route("/admin/usuarios/eliminar/<int:user_id>", methods=["POST"])
@admin_required
def eliminar_usuario(user_id):
    conn = get_db()
    conn.execute("DELETE FROM usuarios WHERE id = ?", (user_id,))
    conn.commit()
    conn.close()
    flash("Credencial eliminada.", "success")
    return redir_panel("usuarios")


@app.route("/acceso", methods=["GET", "POST"])
def director_login():
    if request.method == "POST":
        codigo = (request.form.get("codigo_acceso") or "").strip().upper()
        conn = get_db()
        usuario = conn.execute(
            "SELECT id, nombre, rol FROM usuarios WHERE UPPER(codigo_acceso) = ? AND activo = 1",
            (codigo,),
        ).fetchone()
        conn.close()

        if usuario:
            session.clear()
            session["director_id"] = usuario["id"]
            session["director_nombre"] = usuario["nombre"]
            session["director_rol"] = usuario["rol"]
            session["modo_lectura"] = True
            return redirect(url_for("director_panel"))

        flash("Código de acceso no válido. Verifica con coordinación.", "error")

    return render_template("director_login.html")


@app.route("/panel")
@director_required
def director_panel():
    conn = get_db()
    inicio = conn.execute("SELECT * FROM inicio_info WHERE id = 1").fetchone()
    anuncios = conn.execute("SELECT * FROM anuncios ORDER BY id DESC").fetchall()

    filas_cal = conn.execute("SELECT * FROM calendario_cultos").fetchall()
    calendario = sorted(filas_cal, key=lambda r: ORDEN_CALENDARIO.get(r["dia"], 99))

    culto_actual = inicio["culto"] if inicio else "Culto de Sábado"
    fecha_inicio = obtener_fecha_culto(conn, culto_actual)

    eventos_calendario = conn.execute(
        "SELECT id, fecha, titulo, hora_inicio, asignado, culto "
        "FROM eventos_calendario ORDER BY fecha ASC, hora_inicio ASC, id ASC"
    ).fetchall()

    recursos = conn.execute("SELECT * FROM recursos ORDER BY id DESC").fetchall()
    conteo_rows = conn.execute("SELECT himno, culto, veces FROM conteo_himnos").fetchall()
    conn.close()

    stats_map = {}
    for row in conteo_rows:
        stats_map.setdefault(row["himno"], {"himno": row["himno"], "total": 0})
        stats_map[row["himno"]]["total"] += int(row["veces"] or 0)

    return render_template(
        "director_panel.html",
        director_nombre=session.get("director_nombre", "Director"),
        inicio=dict(inicio) if inicio else {
            "culto": "Culto de Sábado",
            "hora_inicio": "08:30",
            "directora": "Por confirmar",
        },
        fecha_inicio=fecha_inicio,
        anuncios=[dict(a) for a in anuncios],
        calendario=[dict(c) for c in calendario],
        eventos_calendario=[dict(e) for e in eventos_calendario],
        recursos=[dict(r) for r in recursos],
        stats_himnos_data=list(stats_map.values()),
    )


@app.route("/salir")
def director_logout():
    session.clear()
    return redirect(url_for("director_login"))


if __name__ == "__main__":
    app.run(debug=True)