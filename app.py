import os
import base64
import hmac
import io
import re
import secrets
import shutil
import binascii
from pathlib import Path
from urllib.parse import quote
from groq import Groq
import jwt
import json
from PIL import Image
from datetime import datetime, timedelta, timezone
from flask import Flask, g, jsonify, request, send_file
from flask_cors import CORS
from pymongo.errors import DuplicateKeyError
from flask_pymongo import PyMongo
from bson.objectid import ObjectId
from bson.errors import InvalidId
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from dotenv import load_dotenv

import time
import requests
import click

from backend.app.auth.routes import auth_bp
from backend.app.config import configure_flow_settings
from backend.app.extensions import mongo, parse_object_id, rate_limit, token_required
from backend.app.pagos.routes import pagos_bp

load_dotenv()

app = Flask(__name__)
secret_key = os.getenv("SECRET_KEY", "")
if len(secret_key.encode("utf-8")) < 32 or secret_key == "replace-with-a-long-random-secret":
    raise RuntimeError("SECRET_KEY debe configurarse con al menos 32 bytes aleatorios.")

app.config["SECRET_KEY"] = secret_key
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
app.config["MAX_IMAGE_BYTES"] = 5 * 1024 * 1024
app.config["JWT_ISSUER"] = "the-adventurers-hub"
app.config["APP_ENV"] = os.getenv("APP_ENV", "development").lower()
app.config["JWT_COOKIE_NAME"] = "access_token"
app.config["JWT_COOKIE_SECURE"] = (
    app.config["APP_ENV"] == "production"
    or os.getenv("COOKIE_SECURE", "false").lower() == "true"
)
app.config["JWT_COOKIE_SAMESITE"] = os.getenv("COOKIE_SAMESITE", "Lax")
if app.config["JWT_COOKIE_SAMESITE"] not in {"Strict", "Lax", "None"}:
    raise RuntimeError("COOKIE_SAMESITE debe ser Strict, Lax o None.")
if app.config["JWT_COOKIE_SAMESITE"] == "None" and not app.config["JWT_COOKIE_SECURE"]:
    raise RuntimeError("COOKIE_SECURE debe ser true cuando COOKIE_SAMESITE=None.")

allowed_origins = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://127.0.0.1:5173,http://localhost:5173",
    ).split(",")
    if origin.strip()
]
CORS(
    app,
    resources={r"/api/*": {"origins": allowed_origins}},
    methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-CSRF-Token"],
    supports_credentials=True,
)

@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("Cache-Control", "no-store")
    if app.config["APP_ENV"] == "production":
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


@app.errorhandler(Exception)
def handle_unexpected_error(error):
    if isinstance(error, HTTPException):
        if request.path.startswith("/api/"):
            return jsonify({"error": error.name}), error.code
        return error
    app.logger.exception("Error no controlado en la solicitud")
    if request.path.startswith("/api/"):
        return jsonify({"error": "Error interno del servidor"}), 500
    return "Error interno del servidor", 500


app.config["MONGO_URI"] = os.getenv("MONGO_URI", "mongodb://localhost:27017/adventurers_hub")
if app.config["APP_ENV"] == "production":
    if not os.getenv("MONGO_URI"):
        raise RuntimeError("MONGO_URI debe configurarse en producción.")
    if not allowed_origins or any(not origin.startswith("https://") for origin in allowed_origins):
        raise RuntimeError("CORS_ORIGINS debe contener únicamente orígenes HTTPS en producción.")
FOUNDRY_DATA_PATH = Path(os.getenv("FOUNDRY_DATA_PATH", "./var/foundry/imports")).resolve()

configure_flow_settings(app)
mongo.init_app(app)

try:
    trusted_proxy_count = int(os.getenv("TRUST_PROXY_COUNT", "0"))
except ValueError as error:
    raise RuntimeError("TRUST_PROXY_COUNT debe ser un entero no negativo.") from error
if trusted_proxy_count < 0:
    raise RuntimeError("TRUST_PROXY_COUNT debe ser un entero no negativo.")
if trusted_proxy_count:
    app.wsgi_app = ProxyFix(
        app.wsgi_app,
        x_for=trusted_proxy_count,
        x_proto=trusted_proxy_count,
        x_host=trusted_proxy_count,
    )

app.register_blueprint(auth_bp)
app.register_blueprint(pagos_bp)


def get_campaign_access(campana_id, usuario_id):
    object_id = parse_object_id(campana_id)
    if object_id is None:
        return None, False, False
    campana = mongo.db.campanas.find_one({"_id": object_id})
    if not campana:
        return None, False, False
    es_dm = campana.get("dm_id") == usuario_id
    es_jugador = usuario_id in campana.get("jugadores", [])
    return campana, es_dm, es_jugador


def resolve_asset_file(file_path):
    if not isinstance(file_path, str) or not file_path:
        return None
    root = FOUNDRY_DATA_PATH.resolve()
    candidate = (root / file_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


class _VinculacionEnConflicto(Exception):
    """El recurso o un retrato vinculado ya fue reclamado por otra solicitud."""


def _revertir_vinculacion(cambios):
    for item_id, anterior, destino in cambios:
        mongo.db.assets.update_one({"_id": item_id}, {"$set": anterior})
        if destino and destino.exists():
            destino.unlink()


_RESERVED_WINDOWS_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def nombre_seguro(valor, fallback="Sin nombre", max_length=80):
    """Convierte un texto en un segmento de ruta legible y válido en Windows/Linux."""
    if not isinstance(valor, str):
        valor = ""
    limpio = re.sub(r'[\x00-\x1f<>:"/\\|?*]+', " ", valor)
    limpio = re.sub(r"\s+", " ", limpio).strip(" .")
    if not limpio:
        limpio = fallback
    if limpio.upper() in _RESERVED_WINDOWS_NAMES:
        limpio = f"_{limpio}"
    limpio = limpio[:max_length].rstrip(" .")
    return limpio or fallback


def ruta_png_unica(directorio, base):
    """Reserva atómicamente un nombre PNG legible dentro del directorio."""
    directorio.mkdir(parents=True, exist_ok=True)
    base = nombre_seguro(base, fallback="Retrato")
    contador = 1
    while True:
        nombre = f"{base}.png" if contador == 1 else f"{base} ({contador}).png"
        ruta = directorio / nombre
        try:
            archivo = ruta.open("xb")
        except FileExistsError:
            contador += 1
            continue
        return ruta, archivo


def _base_carpeta_campana(nombre):
    """Nombre legible de carpeta para una campaña, evitando la carpeta personal."""
    base = nombre_seguro(nombre or "Campana", fallback="Campana")
    if base.casefold() == "personal":
        base = nombre_seguro(f"{base} (campana)", fallback="Campana")
    return base


def reservar_carpeta_campana(nombre):
    """Elige un nombre de carpeta legible y único para una campaña nueva."""
    base = _base_carpeta_campana(nombre)
    candidato = base
    contador = 2
    while mongo.db.campanas.find_one(
        {
            "$or": [
                {"foundry_dir": candidato},
                {"foundry_dir": {"$exists": False}, "nombre": candidato},
            ]
        },
        {"_id": 1},
    ):
        candidato = f"{base} ({contador})"
        contador += 1
    return candidato


def carpeta_campana(campana):
    """Devuelve el nombre de carpeta legible y estable de una campaña."""
    guardado = campana.get("foundry_dir")
    if isinstance(guardado, str) and guardado.strip():
        return _base_carpeta_campana(guardado)

    base = _base_carpeta_campana(campana.get("nombre"))
    candidato = base
    contador = 2
    while mongo.db.campanas.find_one(
        {
            "_id": {"$ne": campana["_id"]},
            "$or": [
                {"foundry_dir": candidato},
                {"foundry_dir": {"$exists": False}, "nombre": candidato},
            ],
        },
        {"_id": 1},
    ):
        candidato = f"{base} ({contador})"
        contador += 1
    try:
        mongo.db.campanas.update_one(
            {"_id": campana["_id"], "foundry_dir": {"$exists": False}},
            {"$set": {"foundry_dir": candidato}},
        )
    except PyMongoError:
        app.logger.warning("No se pudo persistir el directorio de la campaña")
    return candidato


def carpeta_usuario(usuario):
    """Devuelve el nombre de carpeta legible del jugador (username)."""
    username = usuario.get("username") if isinstance(usuario, dict) else None
    return nombre_seguro(username, fallback="Jugador")


# 3. RUTAS DE AUTENTICACIÓN
@app.route('/api/registro', methods=['POST'])
@rate_limit("registro", limit=5, window_seconds=3600)
def registro():
    datos = request.get_json(silent=True)
    if not isinstance(datos, dict):
        return jsonify({"error": "El cuerpo debe ser un objeto JSON"}), 400

    username = datos.get("username")
    password = datos.get("password")
    if not isinstance(username, str) or not re.fullmatch(r"[A-Za-z0-9_-]{3,32}", username):
        return jsonify({"error": "El nombre de usuario debe tener 3 a 32 caracteres alfanuméricos, guion o guion bajo"}), 400
    if not isinstance(password, str) or not 12 <= len(password) <= 128:
        return jsonify({"error": "La contraseña debe tener entre 12 y 128 caracteres"}), 400

    try:
        mongo.db.usuarios.create_index("username", unique=True)
    except Exception:
        app.logger.exception("No se pudo verificar el índice único de usuarios")
        return jsonify({"error": "El servicio de registro no está disponible"}), 503

    if mongo.db.usuarios.find_one({"username": username}):
        return jsonify({"error": "El usuario ya existe"}), 409
    
    nuevo_usuario = {
        "username": username,
        "password_hash": generate_password_hash(password),
        "fecha_registro": datetime.now(timezone.utc)
    }
    try:
        mongo.db.usuarios.insert_one(nuevo_usuario)
    except DuplicateKeyError:
        return jsonify({"error": "El usuario ya existe"}), 409
    return jsonify({"status": "success", "mensaje": "Usuario creado"}), 201

    

@app.route('/api/login', methods=['POST'])
@rate_limit("login", limit=10, window_seconds=900)
def login():
    datos = request.get_json(silent=True)
    if not isinstance(datos, dict):
        return jsonify({"error": "El cuerpo debe ser un objeto JSON"}), 400

    username = datos.get("username")
    password = datos.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        return jsonify({"error": "Credenciales inválidas"}), 401

    usuario = mongo.db.usuarios.find_one({"username": username})
    
    if not usuario or not check_password_hash(usuario['password_hash'], password):
        return jsonify({"error": "Credenciales inválidas"}), 401
        
    csrf_token = secrets.token_urlsafe(32)
    token = jwt.encode({
        'usuario_id': str(usuario['_id']),
        'iat': datetime.now(timezone.utc),
        'iss': app.config["JWT_ISSUER"],
        'csrf': csrf_token,
        'exp': datetime.now(timezone.utc) + timedelta(minutes=30)
    }, app.config['SECRET_KEY'], algorithm='HS256')

    response = jsonify({
        "status": "success",
        "authenticated": True,
        "csrf_token": csrf_token,
        "username": usuario['username'],
    })
    response.set_cookie(
        app.config["JWT_COOKIE_NAME"],
        token,
        max_age=1800,
        httponly=True,
        secure=app.config["JWT_COOKIE_SECURE"],
        samesite=app.config["JWT_COOKIE_SAMESITE"],
        path="/api",
    )
    return response


@app.route('/api/csrf', methods=['GET'])
@token_required
def obtener_token_csrf(usuario_actual):
    return jsonify({"csrf_token": g.csrf_token}), 200


@app.route('/api/logout', methods=['POST'])
@token_required
def cerrar_sesion(usuario_actual):
    response = jsonify({"status": "success"})
    response.delete_cookie(
        app.config["JWT_COOKIE_NAME"],
        path="/api",
        secure=app.config["JWT_COOKIE_SECURE"],
        httponly=True,
        samesite=app.config["JWT_COOKIE_SAMESITE"],
    )
    return response









@app.route('/api/perfil', methods=['GET'])
@token_required # <--- ¡Aquí está la magia! Solo los que tengan pase entran.
def obtener_perfil(usuario_actual):
    return jsonify({
        "status": "success",
        "mensaje": f"Hola {usuario_actual['username']}.",
        "datos_usuario": {
            "id": str(usuario_actual['_id']),
            "username": usuario_actual['username'],
            "fecha_registro": usuario_actual['fecha_registro'].isoformat()
        }
    }), 200

def preparar_indices():
    """Prepara índices únicos y de consulta para las colecciones operativas."""
    campanas = mongo.db.campanas
    try:
        indices = campanas.index_information()
        indice_invitacion_valido = any(
            indice.get("key") == [("codigo_invitacion", 1)]
            and indice.get("unique")
            and not indice.get("sparse")
            and not indice.get("partialFilterExpression")
            for indice in indices.values()
        )
        if not indice_invitacion_valido:
            duplicados = campanas.aggregate([
                {"$group": {"_id": "$codigo_invitacion", "cantidad": {"$sum": 1}}},
                {"$match": {"cantidad": {"$gt": 1}}},
                {"$limit": 1},
            ])
            if next(duplicados, None) is not None:
                raise click.ClickException(
                    "Hay códigos de invitación duplicados o varias campañas sin código. "
                    "Corrige esos registros antes de iniciar el servidor."
                )
            campanas.create_index("codigo_invitacion", unique=True)

        # Índice para las consultas por retratos vinculados a un NPC.
        mongo.db.assets.create_index([("npc_id", 1), ("campana_id", 1)])
    except DuplicateKeyError as error:
        raise click.ClickException(
            "MongoDB encontró códigos de invitación duplicados al crear el índice."
        ) from error
    except PyMongoError as error:
        raise click.ClickException(
            "No se pudieron preparar los índices. Revisa la conexión y los índices de MongoDB."
        ) from error


@app.cli.command("preparar-indices")
def preparar_indices_cli():
    """Prepara los índices requeridos por campañas."""
    preparar_indices()


@app.route('/api/campanas', methods=['POST'])
@token_required
@rate_limit("crear-campana", limit=10, window_seconds=86400, authenticated=True)
def crear_campana(usuario_actual):
    datos = request.get_json(silent=True)
    if not isinstance(datos, dict):
        return jsonify({"error": "El cuerpo debe ser un objeto JSON"}), 400

    nombre = datos.get("nombre")
    descripcion = datos.get("descripcion", "")
    if not isinstance(nombre, str) or not 1 <= len(nombre.strip()) <= 100:
        return jsonify({"error": "El nombre de la campaña debe tener entre 1 y 100 caracteres"}), 400
    if not isinstance(descripcion, str) or len(descripcion) > 2000:
        return jsonify({"error": "La descripción no puede superar 2000 caracteres"}), 400

    campanas = mongo.db.campanas

    nombre_limpio = nombre.strip()
    carpeta = reservar_carpeta_campana(nombre_limpio)
    nueva_campana = {
        "nombre": nombre_limpio,
        "descripcion": descripcion.strip(),
        "dm_id": usuario_actual["_id"],
        "jugadores": [],
        "foundry_dir": carpeta,
    }
    for _ in range(3):
        codigo = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))
        nueva_campana["codigo_invitacion"] = codigo
        try:
            resultado = campanas.insert_one(nueva_campana.copy())
        except DuplicateKeyError:
            continue
        try:
            directorio_campana = (FOUNDRY_DATA_PATH / carpeta).resolve()
            directorio_campana.relative_to(FOUNDRY_DATA_PATH)
            directorio_campana.mkdir(parents=True, exist_ok=True)
        except (OSError, ValueError):
            app.logger.warning("No se pudo crear el directorio de datos de la campaña")
        return jsonify({
            "status": "success",
            "id": str(resultado.inserted_id),
            "codigo": codigo,
        }), 201

    return jsonify({"error": "No se pudo generar un código de invitación. Intenta de nuevo."}), 503



@app.route('/api/campanas', methods=['GET'])
@token_required
def obtener_campanas(usuario_actual):
    # Buscamos campañas donde soy DM o donde estoy en la lista de jugadores
    query = {
        "$or": [
            {"dm_id": usuario_actual['_id']},
            {"jugadores": usuario_actual['_id']}
        ]
    }
    campanas = mongo.db.campanas.find(query)
    
    resultado = []
    for c in campanas:
        resultado.append({
            "id": str(c['_id']),
            "nombre": c['nombre'],
            "descripcion": c.get('descripcion', ''),
            "rol": "DM" if c['dm_id'] == usuario_actual['_id'] else "Jugador",
            "codigo_invitacion": c['codigo_invitacion'] if c['dm_id'] == usuario_actual['_id'] else "Oculto"
        })
    return jsonify({"status": "success", "mis_campanas": resultado})



@app.route('/api/ia/npc-rapido', methods=['POST'])
@token_required
@rate_limit("ia-npc", limit=10, window_seconds=3600, authenticated=True)
def generar_npc(usuario_actual):
    datos = request.get_json(silent=True)
    if not isinstance(datos, dict):
        return jsonify({"error": "El cuerpo debe ser un objeto JSON"}), 400
    idea = datos.get('idea', 'Un NPC de taberna')
    if not isinstance(idea, str) or not 1 <= len(idea.strip()) <= 2000:
        return jsonify({"error": "La idea debe tener entre 1 y 2000 caracteres"}), 400
    
    api_key = os.getenv('GROQ_API_KEY')
    if not api_key:
        return jsonify({"error": "La generación de texto no está configurada"}), 503

    try:
        client_groq = Groq(api_key=api_key)

        # 1. Modelo vigente disponible en Groq para generación de texto
        chat_completion = client_groq.chat.completions.create(
            messages=[
                {
                    "role": "system",
                    "content": """Eres un generador de NPCs para D&D 5e. 
                    Responde ÚNICAMENTE con un JSON plano. 
                    IMPORTANTE: Todos los valores deben ser TEXTO (strings), NO objetos ni listas.
                    Usa estas llaves exactas:
                    {
                        "nombre": "Nombre",
                        "raza": "Raza",
                        "clase": "Clase",
                        "personalidad": "Descripción en una sola frase",
                        "gancho": "Misión o secreto"
                    }"""
                },
                {
                    "role": "user",
                    "content": f"Genera un NPC basado en: {idea}"
                }
            ],
            model="openai/gpt-oss-20b",  # Modelo vigente en Groq
            response_format={"type": "json_object"} # <--- Mantiene el JSON perfecto
        )

        # 2. Obtenemos el texto (JSON) de la respuesta
        resultado_texto = chat_completion.choices[0].message.content
        
        # 3. ¡IMPORTANTE PARA EVITAR EL ERROR DE REACT!
        # Convertimos el string a un objeto real de Python para que Flask 
        # lo envíe como un objeto JSON limpio a React.
        resultado_json = json.loads(resultado_texto)
        
        return jsonify({
            "status": "success",
            "resultado": resultado_json # <--- Enviamos el objeto, NO el string
        }), 200

    except Exception:
        app.logger.exception("Falló la generación de NPC")
        return jsonify({"error": "No se pudo generar el NPC"}), 502
    

@app.route('/api/ia/diagnostico', methods=['GET'])
@token_required
def listar_modelos():
    try:
        api_key = os.getenv('GOOGLE_API_KEY')
        if not api_key:
            return jsonify({"error": "El diagnóstico de modelos no está configurado"}), 503
        from google import genai
        client = genai.Client(api_key=api_key)
        
        # Le pedimos la lista oficial
        modelos_disponibles = []
        for m in client.models.list():
            # Filtramos solo los que sirven para generar contenido
            if 'generateContent' in m.supported_actions:
                modelos_disponibles.append(m.name)
                
        return jsonify({
            "status": "success",
            "modelos": modelos_disponibles
        })
    except Exception:
        app.logger.exception("Falló el diagnóstico de modelos")
        return jsonify({"error": "No se pudo completar el diagnóstico"}), 502
    

@app.route('/api/assets', methods=['POST'])
@token_required
@rate_limit("guardar-asset", limit=30, window_seconds=3600, authenticated=True)
def guardar_asset(usuario_actual):
    datos = request.get_json(silent=True)
    
    # 1. Validamos datos mínimos
    if not isinstance(datos, dict) or not datos.get('tipo') or datos.get('contenido') is None:
        return jsonify({"error": "Faltan datos del asset (tipo o contenido)"}), 400
        
    tipo = datos['tipo']
    contenido = datos['contenido']

    if tipo not in {"NPC", "Retrato"}:
        return jsonify({"error": "Tipo de asset no permitido"}), 400

    try:
        contenido_size = len(json.dumps(contenido, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError):
        return jsonify({"error": "El contenido del asset no es válido"}), 400
    if contenido_size > 100_000:
        return jsonify({"error": "El contenido del asset supera el límite permitido"}), 413

    campana_id = datos.get("campana_id")
    campana_object_id = None
    if campana_id:
        campana, es_dm, es_jugador = get_campaign_access(campana_id, usuario_actual["_id"])
        if not campana:
            return jsonify({"error": "Campaña no encontrada"}), 404
        if not (es_dm or es_jugador):
            return jsonify({"error": "No tienes permiso para usar esta campaña"}), 403
        campana_object_id = campana["_id"]

    # 2. Lógica inteligente para el contenido
    # Si es un NPC y viene como string, intentamos convertirlo a objeto 
    # para que en MongoDB se guarde de forma estructurada.
    if tipo == 'NPC' and isinstance(contenido, str):
        try:
            contenido = json.loads(contenido)
        except json.JSONDecodeError:
            pass # Si falla, lo dejamos como string (no pasa nada)

    # 3. Creamos el documento para MongoDB
    nuevo_asset = {
        "usuario_id": usuario_actual['_id'], # Usamos el ObjectId del usuario logueado
        "tipo": tipo,
        "prompt_original": contenido,
        "estado_aprobacion": "Pendiente" if campana_object_id else "Aprobado",
        "campana_id": campana_object_id,
        "fecha_creacion": datetime.now() # Siempre es bueno tener la fecha en Mongo
    }
    
    try:
        # 4. Insertamos en la colección 'assets'
        resultado = mongo.db.assets.insert_one(nuevo_asset)
        
        return jsonify({
            "status": "success", 
            "mensaje": "Asset guardado exitosamente en tus crónicas",
            "asset_id": str(resultado.inserted_id) # Convertimos el ID de Mongo a string
        }), 201
        
    except Exception:
        app.logger.exception("No se pudo guardar el asset")
        return jsonify({"error": "No se pudo guardar el asset"}), 500


@app.route('/api/assets', methods=['GET'])
@token_required
def obtener_assets(usuario_actual):
    try:
        # 1. En MongoDB buscamos en la colección 'assets' usando el _id del usuario
        # Recordatorio: usuario_actual ahora es un diccionario
        cursor_assets = mongo.db.assets.find({"usuario_id": usuario_actual['_id']})

        lista_assets = []
        
        for a in cursor_assets:
            info_npc = None
            tipo = a.get('tipo')
            prompt_orig = a.get('prompt_original', '')
            file_path = a.get('file_path')

            # 2. Lógica para NPCs (JSON)
            if tipo == 'NPC' and prompt_orig:
                # En MongoDB podrías haber guardado el JSON como string o como objeto
                if isinstance(prompt_orig, str):
                    try:
                        info_npc = json.loads(prompt_orig)
                    except json.JSONDecodeError:
                        info_npc = {"nombre": "Error", "personalidad": "Formato inválido"}
                else:
                    # Si ya es un diccionario (objeto nativo de Mongo), lo usamos directo
                    info_npc = prompt_orig

            # 3. Construcción de la URL de imagen (si tiene path)
            url_imagen = None
            if file_path:
                url_imagen = f"/api/assets/{a['_id']}/file"

            # 4. Formatear el nombre para mostrar
            # Si hay info_npc usamos su nombre, si no, el prompt original o el nombre del archivo
            nombre_display = "Sin nombre"
            if info_npc and isinstance(info_npc, dict):
                nombre_display = info_npc.get('nombre', 'NPC Desconocido')
            elif prompt_orig:
                nombre_display = prompt_orig
            elif file_path:
                nombre_display = file_path.split('/')[-1]

            # 5. Agregar a la lista convirtiendo el ID a string
            lista_assets.append({
                "id": str(a['_id']),  # <--- IMPORTANTE: Convertir ObjectId a string para JSON
                "tipo": tipo,
                "nombre": nombre_display,
                "url": url_imagen,
                "detalles": info_npc,
                "campana_id": str(a["campana_id"]) if a.get("campana_id") else None,
                "npc_id": str(a["npc_id"]) if a.get("npc_id") else None,
                "estado_aprobacion": a.get("estado_aprobacion", "Aprobado"),
            })
            
        return jsonify({
            "status": "success", 
            "assets": lista_assets
        }), 200
        
    except Exception:
        app.logger.exception("No se pudo leer la galería")
        return jsonify({"error": "No se pudo leer la galería"}), 500


@app.route('/api/assets/<asset_id>', methods=['DELETE']) # Quitamos el <int:> porque en Mongo es un string
@token_required
def eliminar_asset(usuario_actual, asset_id):
    try:
        asset_object_id = parse_object_id(asset_id)
        if asset_object_id is None:
            return jsonify({"error": "Asset no encontrado"}), 404
        asset = mongo.db.assets.find_one({"_id": asset_object_id})
        
        # 2. Verificamos si existe
        if not asset:
            return jsonify({"error": "El registro no existe en las crónicas"}), 404
            
        # 3. SEGURIDAD: Verificamos que el asset pertenezca al usuario logueado
        # Comparamos el ID del dueño con el ID del usuario actual (ambos son ObjectIds)
        if asset['usuario_id'] != usuario_actual['_id']:
            return jsonify({"error": "No tienes permiso para borrar este tesoro"}), 403
            
        # 4. BORRADO FÍSICO (Opcional pero recomendado en tu LLD)
        # Si el asset tiene un archivo en el disco, lo eliminamos
        if asset.get('file_path'):
            ruta_fisica = resolve_asset_file(asset['file_path'])
            if ruta_fisica:
                ruta_fisica.unlink()

        # 5. BORRADO EN BASE DE DATOS (junto con los retratos vinculados al NPC)
        vinculados = list(mongo.db.assets.find(
            {"npc_id": asset_object_id, "usuario_id": asset["usuario_id"]}
        ))
        for vinculado in vinculados:
            if vinculado.get('file_path'):
                ruta_vinculada = resolve_asset_file(vinculado['file_path'])
                if ruta_vinculada:
                    ruta_vinculada.unlink()
        if vinculados:
            mongo.db.assets.delete_many({"_id": {"$in": [v["_id"] for v in vinculados]}})
        mongo.db.assets.delete_one({"_id": asset_object_id})
        
        return jsonify({
            "status": "success",
            "mensaje": "Asset purgado permanentemente de la base de datos y el disco"
        }), 200
        
    except Exception:
        app.logger.exception("No se pudo eliminar el asset")
        return jsonify({"error": "No se pudo eliminar el asset"}), 500


@app.route('/api/assets/<asset_id>/moderacion', methods=['POST'])
@token_required
def moderar_asset(usuario_actual, asset_id):
    datos = request.get_json(silent=True)
    estado = datos.get("estado_aprobacion") if isinstance(datos, dict) else None
    if estado not in ("Aprobado", "Rechazado"):
        return jsonify({"error": "El estado debe ser Aprobado o Rechazado"}), 400

    asset_object_id = parse_object_id(asset_id)
    asset = mongo.db.assets.find_one({"_id": asset_object_id}) if asset_object_id else None
    if not asset or not asset.get("campana_id"):
        return jsonify({"error": "Recurso de campaña no encontrado"}), 404

    _, es_dm, _ = get_campaign_access(str(asset["campana_id"]), usuario_actual["_id"])
    if not es_dm:
        return jsonify({"error": "Solo el DM puede moderar recursos de esta campaña"}), 403

    result = mongo.db.assets.update_one(
        {"_id": asset_object_id, "campana_id": asset["campana_id"]},
        {"$set": {"estado_aprobacion": estado}},
    )
    if not result.matched_count:
        return jsonify({"error": "Recurso de campaña no encontrado"}), 404
    # Propaga la decisión a los retratos vinculados al NPC aprobado/rechazado.
    mongo.db.assets.update_many(
        {"npc_id": asset_object_id, "campana_id": asset["campana_id"]},
        {"$set": {"estado_aprobacion": estado}},
    )
    return jsonify({"estado_aprobacion": estado}), 200


@app.route('/api/assets/<asset_id>/vincular', methods=['POST'])
@token_required
@rate_limit("vincular-asset", limit=30, window_seconds=3600, authenticated=True)
def vincular_asset(usuario_actual, asset_id):
    datos = request.get_json(silent=True)
    campana_id = datos.get("campana_id") if isinstance(datos, dict) else None
    if not campana_id:
        return jsonify({"error": "Falta la campaña de destino"}), 400

    asset_object_id = parse_object_id(asset_id)
    if asset_object_id is None:
        return jsonify({"error": "Asset no encontrado"}), 404
    asset = mongo.db.assets.find_one({"_id": asset_object_id})
    if not asset:
        return jsonify({"error": "Asset no encontrado"}), 404
    if asset["usuario_id"] != usuario_actual["_id"]:
        return jsonify({"error": "No tienes permiso para vincular este recurso"}), 403
    if asset.get("campana_id"):
        return jsonify({"error": "El recurso ya pertenece a una campaña"}), 409
    if asset.get("npc_id"):
        return jsonify({"error": "Vincula el NPC; su retrato se moverá con él"}), 409

    campana, es_dm, es_jugador = get_campaign_access(campana_id, usuario_actual["_id"])
    if not campana:
        return jsonify({"error": "Campaña no encontrada"}), 404
    if not (es_dm or es_jugador):
        return jsonify({"error": "No tienes permiso para usar esta campaña"}), 403

    # El asset personal se mueve junto con los retratos que tenga vinculados.
    targets = [asset]
    targets.extend(
        mongo.db.assets.find(
            {
                "npc_id": asset_object_id,
                "usuario_id": usuario_actual["_id"],
                "campana_id": None,
            }
        )
    )

    campaign_dir = carpeta_campana(campana)
    owner_dir = carpeta_usuario(usuario_actual)
    cambios = []
    try:
        for item in targets:
            anterior = {
                "campana_id": item.get("campana_id"),
                "estado_aprobacion": item.get("estado_aprobacion"),
                "file_path": item.get("file_path"),
            }
            # Reclamo atómico: sólo una solicitud concurrente puede mover el recurso.
            reclamado = mongo.db.assets.find_one_and_update(
                {
                    "_id": item["_id"],
                    "usuario_id": usuario_actual["_id"],
                    "campana_id": None,
                },
                {
                    "$set": {
                        "campana_id": campana["_id"],
                        "estado_aprobacion": "Pendiente",
                    }
                },
                return_document=ReturnDocument.AFTER,
            )
            if not reclamado:
                if item is asset:
                    return jsonify({"error": "El recurso ya está siendo vinculado"}), 409
                raise _VinculacionEnConflicto()

            nuevo_path = None
            destino = None
            # El reclamo ya es reversible: se registra antes de tocar el disco.
            cambios.append((item["_id"], anterior, None))
            if reclamado.get("file_path"):
                origen = resolve_asset_file(reclamado["file_path"])
                if origen:
                    directorio = (FOUNDRY_DATA_PATH / campaign_dir / owner_dir).resolve()
                    directorio.relative_to(FOUNDRY_DATA_PATH)
                    nombre_base = reclamado.get("nombre") or item.get("nombre") or "Retrato"
                    destino, archivo_destino = ruta_png_unica(directorio, nombre_base)
                    archivo_destino.close()
                    cambios[-1] = (item["_id"], anterior, destino)
                    shutil.copy2(origen, destino)
                    nuevo_path = destino.relative_to(FOUNDRY_DATA_PATH.resolve()).as_posix()
            if nuevo_path:
                mongo.db.assets.update_one(
                    {"_id": item["_id"]}, {"$set": {"file_path": nuevo_path}}
                )
    except _VinculacionEnConflicto:
        _revertir_vinculacion(cambios)
        return jsonify({"error": "El recurso o un retrato vinculado ya están siendo vinculados"}), 409
    except Exception:
        _revertir_vinculacion(cambios)
        app.logger.exception("No se pudo vincular el asset a la campaña")
        return jsonify({"error": "No se pudo vincular el recurso a la campaña"}), 500

    # Una vez persistido el cambio, se elimina la copia personal.
    for _, anterior, _ in cambios:
        if anterior.get("file_path"):
            origen = resolve_asset_file(anterior["file_path"])
            if origen:
                try:
                    origen.unlink()
                except OSError:
                    app.logger.warning("No se pudo eliminar el archivo personal tras vincular")

    return jsonify({
        "status": "success",
        "mensaje": "Recurso vinculado a la campaña",
        "asset_id": str(asset_object_id),
        "campana_id": str(campana["_id"]),
    }), 200


@app.route('/api/assets/<asset_id>/file', methods=['GET'])
@token_required
def servir_asset(usuario_actual, asset_id):
    asset_object_id = parse_object_id(asset_id)
    if asset_object_id is None:
        return jsonify({"error": "Asset no encontrado"}), 404

    asset = mongo.db.assets.find_one({"_id": asset_object_id})
    if not asset or not asset.get("file_path"):
        return jsonify({"error": "Asset no encontrado"}), 404

    if asset.get("campana_id"):
        _, es_dm, es_jugador = get_campaign_access(str(asset["campana_id"]), usuario_actual["_id"])
        autorizado = es_dm or (es_jugador and asset.get("estado_aprobacion") == "Aprobado")
    else:
        autorizado = asset.get("usuario_id") == usuario_actual["_id"]
    if not autorizado:
        return jsonify({"error": "No tienes permiso para acceder a este asset"}), 403

    asset_file = resolve_asset_file(asset["file_path"])
    if not asset_file:
        return jsonify({"error": "Archivo no encontrado"}), 404
    return send_file(asset_file, mimetype="image/png", as_attachment=False, max_age=0)

@app.route('/api/ia/generar-imagen', methods=['POST'])
@token_required
@rate_limit("ia-imagen", limit=5, window_seconds=3600, authenticated=True)
def generar_imagen_preview(usuario_actual):
    datos = request.get_json(silent=True)
    if not isinstance(datos, dict):
        return jsonify({"error": "El cuerpo debe ser un objeto JSON"}), 400
    npc_info = datos.get('prompt', 'A fantasy character')
    if not isinstance(npc_info, str) or not 1 <= len(npc_info.strip()) <= 2000:
        return jsonify({"error": "El prompt debe tener entre 1 y 2000 caracteres"}), 400
    
    # 1. PREPARAR LAS LLAVES
    GROQ_KEY = os.getenv('GROQ_API_KEY')
    HF_KEY = os.getenv('HUGGINGFACE_API_KEY')
    
    if not GROQ_KEY:
        app.logger.warning("Sin GROQ_API_KEY; se usará el prompt original")

    art_prompt = npc_info # Valor por defecto
    engine_imagen = None

    try:
        # --- PASO 1: OPTIMIZAR PROMPT CON GROQ ---
        try:
            client_groq = Groq(api_key=GROQ_KEY)
            chat_completion = client_groq.chat.completions.create(
                messages=[
                    {
                        "role": "system", 
                        "content": "You are a professional fantasy concept artist. Convert the user idea into a high-end image prompt for FLUX. Describe lighting, sharp focus, cinematic style and 8k resolution. Output ONLY the resulting English prompt."
                    },
                    {
                        "role": "user", 
                        "content": f"Create an art prompt for: {npc_info}"
                    }
                ],
                model="openai/gpt-oss-20b",
            )
            art_prompt = chat_completion.choices[0].message.content.strip()
        except Exception:
            app.logger.warning("Falló la optimización del prompt; se usará el original")

        # --- PASO 2: GENERAR IMAGEN ---
        # 2a. Hugging Face Inference Providers (requiere créditos en la cuenta).
        image_bytes = None
        if HF_KEY:
            try:
                img_res = requests.post(
                    "https://router.huggingface.co/fal-ai/fal-ai/flux/schnell",
                    headers={"Authorization": f"Bearer {HF_KEY}"},
                    json={"prompt": art_prompt},
                    timeout=90,
                )
                if img_res.status_code == 200:
                    image_url = img_res.json()["images"][0]["url"]
                    image_bytes = requests.get(image_url, timeout=90).content
                    engine_imagen = "HF-Flux-Schnell"
                else:
                    app.logger.warning(
                        "Hugging Face respondió con estado %s; se usará el proveedor de respaldo",
                        img_res.status_code,
                    )
            except Exception:
                app.logger.warning("Falló Hugging Face; se usará el proveedor de respaldo")

        # 2b. Respaldo gratuito sin API key.
        if not image_bytes:
            pollinations_url = (
                "https://image.pollinations.ai/prompt/"
                f"{quote(art_prompt)}?width=512&height=512&nologo=true&seed={secrets.randbelow(2**31)}"
            )
            for intento in range(3):
                img_res = requests.get(pollinations_url, timeout=120)
                if img_res.status_code == 200:
                    image_bytes = img_res.content
                    engine_imagen = "Pollinations-Flux"
                    break
                if img_res.status_code == 402:
                    app.logger.warning("El proveedor de respaldo alcanzó su límite gratuito")
                    return jsonify({
                        "error": "El generador de imágenes alcanzó su límite temporal. Intenta de nuevo en un minuto."
                    }), 503
                if img_res.status_code >= 500 and intento < 2:
                    time.sleep(5)
                    continue
                app.logger.warning(
                    "El proveedor de imágenes de respaldo respondió con estado %s",
                    img_res.status_code,
                )
                return jsonify({"error": "El proveedor de imágenes no está disponible"}), 502

        if not image_bytes:
            return jsonify({"error": "El proveedor de imágenes no está disponible"}), 502

        # Normalizamos a PNG para respetar el contrato de guardado de assets.
        with Image.open(io.BytesIO(image_bytes)) as img:
            buffer = io.BytesIO()
            img.convert("RGB").save(buffer, format="PNG", optimize=True)
            png_bytes = buffer.getvalue()

        if len(png_bytes) > app.config["MAX_IMAGE_BYTES"]:
            return jsonify({"error": "La imagen generada supera el límite permitido"}), 502

        image_base64 = base64.b64encode(png_bytes).decode('utf-8')

        # --- PASO 3: GUARDAR LOG EN MONGODB ---
        mongo.db.logs_generacion.insert_one({
            "usuario_id": usuario_actual['_id'],
            "prompt_original": npc_info,
            "art_prompt": art_prompt,
            "fecha": datetime.now(timezone.utc),
            "engine_texto": "Groq-gpt-oss-20b",
            "engine_imagen": engine_imagen
        })

        return jsonify({
            "status": "success",
            "image_b64": image_base64,
            "art_prompt": art_prompt
        }), 200

    except Exception:
        app.logger.exception("Falló la generación de imagen")
        return jsonify({"error": "No se pudo generar la imagen"}), 502

@app.route('/api/assets/guardar-imagen', methods=['POST'])
@token_required
@rate_limit("guardar-imagen", limit=10, window_seconds=3600, authenticated=True)
def confirmar_guardado_imagen(usuario_actual):
    datos = request.get_json(silent=True)
    if not isinstance(datos, dict):
        return jsonify({"error": "El cuerpo debe ser un objeto JSON"}), 400

    image_b64 = datos.get("image_b64")
    if not isinstance(image_b64, str) or len(image_b64) > 7_000_000:
        return jsonify({"error": "La imagen no es válida o supera el límite permitido"}), 400
    if image_b64.startswith("data:"):
        prefix, separator, image_b64 = image_b64.partition(",")
        if not separator or prefix.lower() != "data:image/png;base64":
            return jsonify({"error": "Solo se permiten imágenes PNG"}), 400

    try:
        image_data = base64.b64decode(image_b64, validate=True)
    except (ValueError, binascii.Error):
        return jsonify({"error": "La imagen no está codificada correctamente"}), 400
    if len(image_data) > app.config["MAX_IMAGE_BYTES"] or not image_data.startswith(b"\x89PNG\r\n\x1a\n"):
        return jsonify({"error": "Solo se permiten imágenes PNG de hasta 5 MB"}), 400

    campana_id = datos.get("campana_id")
    campana_object_id = None
    if campana_id:
        campana, es_dm, es_jugador = get_campaign_access(campana_id, usuario_actual["_id"])
        if not campana:
            return jsonify({"error": "Campaña no encontrada"}), 404
        if not (es_dm or es_jugador):
            return jsonify({"error": "No tienes permiso para usar esta campaña"}), 403
        campana_object_id = campana["_id"]

    npc_id = datos.get("npc_id")
    npc_object_id = None
    if npc_id:
        npc_object_id = parse_object_id(npc_id)
        if npc_object_id is None:
            return jsonify({"error": "El NPC indicado no es válido"}), 400
        npc_asset = mongo.db.assets.find_one(
            {"_id": npc_object_id, "usuario_id": usuario_actual["_id"]}
        )
        if not npc_asset:
            return jsonify({"error": "El NPC indicado no existe"}), 404
        if npc_asset.get("tipo") != "NPC":
            return jsonify({"error": "El recurso indicado no es un NPC"}), 400
        if npc_asset.get("campana_id") != campana_object_id:
            return jsonify({"error": "El NPC y el retrato deben pertenecer a la misma campaña"}), 400

    nombre_npc = datos.get("nombre_npc", "Personaje")
    if not isinstance(nombre_npc, str):
        nombre_npc = "Personaje"
    nombre_npc = re.sub(r"\s+", " ", nombre_npc).strip()[:100] or "Personaje"
    owner_dir = carpeta_usuario(usuario_actual)
    campaign_dir = carpeta_campana(campana) if campana_object_id else "personal"
    target_dir = (FOUNDRY_DATA_PATH / campaign_dir / owner_dir).resolve()
    target_path = None
    try:
        target_dir.relative_to(FOUNDRY_DATA_PATH)
        target_path, image_file = ruta_png_unica(target_dir, nombre_npc)
        with image_file:
            image_file.write(image_data)
        relative_path = target_path.relative_to(FOUNDRY_DATA_PATH)

        nuevo_asset = {
            "usuario_id": usuario_actual["_id"],
            "tipo": "Retrato",
            "file_path": relative_path.as_posix(),
            "nombre": nombre_npc,
            "prompt_original": str(datos.get("prompt_usado", ""))[:2000],
            "estado_aprobacion": "Pendiente" if campana_object_id else "Aprobado",
            "fecha_creacion": datetime.now(timezone.utc),
            "campana_id": campana_object_id,
            "npc_id": npc_object_id,
        }
        result = mongo.db.assets.insert_one(nuevo_asset)
        return jsonify({
            "status": "success",
            "asset_id": str(result.inserted_id),
            "url": f"/api/assets/{result.inserted_id}/file",
        }), 201
    except Exception:
        if target_path is not None and target_path.exists():
            target_path.unlink()
        app.logger.exception("No se pudo guardar la imagen")
        return jsonify({"error": "No se pudo guardar la imagen"}), 500



@app.route('/api/campanas/unirse', methods=['POST'])
@token_required
@rate_limit("unirse-campana", limit=20, window_seconds=3600, authenticated=True)
def unirse_campana(usuario_actual):
    datos = request.get_json(silent=True)
    if not isinstance(datos, dict):
        return jsonify({"error": "El cuerpo debe ser un objeto JSON"}), 400
    codigo = datos.get('codigo')

    if not isinstance(codigo, str) or not re.fullmatch(r"[A-Za-z0-9]{6,8}", codigo):
        return jsonify({"error": "Falta el código de invitación"}), 400

    # 1. Buscamos la campaña en MongoDB por su código
    campana = mongo.db.campanas.find_one({"codigo_invitacion": codigo.upper()})

    if not campana:
        return jsonify({"error": "Código inválido o campaña inexistente"}), 404

    # 2. Verificamos si el usuario ya está dentro (para no duplicarlo)
    # Comparamos el ID del usuario actual con los IDs en la lista 'jugadores'
    if usuario_actual['_id'] in campana.get('jugadores', []):
        return jsonify({"error": "Ya eres parte de esta gesta"}), 400
        
    # 3. Verificamos que el DM no intente unirse a su propia campaña como jugador
    if campana['dm_id'] == usuario_actual['_id']:
        return jsonify({"error": "Eres el DM de esta campaña, no puedes unirte como jugador"}), 400

    # 4. ¡LA MAGIA DE MONGO! 
    # Usamos '$push' para agregar el ID del usuario al array de jugadores
    try:
        result = mongo.db.campanas.update_one(
            {
                "_id": campana['_id'],
                "dm_id": {"$ne": usuario_actual['_id']},
                "jugadores": {"$ne": usuario_actual['_id']},
            },
            {"$addToSet": {"jugadores": usuario_actual['_id']}}
        )
        if result.modified_count != 1:
            return jsonify({"error": "No se pudo agregar a la campaña"}), 409
        return jsonify({
            "status": "success",
            "mensaje": f"Te has unido a {campana['nombre']} con éxito."
        }), 200
    except Exception:
        app.logger.exception("No se pudo agregar al usuario a la campaña")
        return jsonify({"error": "No se pudo unir a la campaña"}), 500
    
    
    
@app.route('/api/campanas/<campana_id>', methods=['GET'])
@token_required
def obtener_detalle_campana(usuario_actual, campana_id):
    try:
        campana_object_id = parse_object_id(campana_id)
        if campana_object_id is None:
            return jsonify({"error": "Campaña no encontrada"}), 404
        campana = mongo.db.campanas.find_one({"_id": campana_object_id})
        if not campana:
            return jsonify({"error": "Campaña no encontrada"}), 404

        # 2. Seguridad: Verificar que el usuario pertenece a la campaña
        es_dm = campana['dm_id'] == usuario_actual['_id']
        es_jugador = usuario_actual['_id'] in campana.get('jugadores', [])

        if not es_dm and not es_jugador:
            return jsonify({"error": "No tienes permiso para ver esta campaña"}), 403

        # 3. Obtener nombres de los jugadores (NoSQL Lookup)
        ids_jugadores = campana.get('jugadores', [])
        lista_jugadores = []
        if ids_jugadores:
            usuarios_db = mongo.db.usuarios.find({"_id": {"$in": ids_jugadores}}, {"username": 1})
            lista_jugadores = [{"id": str(u['_id']), "username": u['username']} for u in usuarios_db]

        # 4. Obtener nombre del DM
        dm_db = mongo.db.usuarios.find_one({"_id": campana['dm_id']}, {"username": 1})

        # 5. Obtener Assets vinculados a esta campaña
        # (Filtramos por campana_id en la colección de assets)
        filtro_assets = {"campana_id": campana_object_id}
        if not es_dm:
            filtro_assets["estado_aprobacion"] = "Aprobado"
        assets_cursor = mongo.db.assets.find(filtro_assets)
        lista_assets = []
        for a in assets_cursor:
            # Reutilizamos la lógica de limpieza de nombres que hicimos antes
            contenido = a.get('prompt_original')
            nombre_npc = contenido.get('nombre') if isinstance(contenido, dict) else None
            nombre_limpio = a.get('nombre') or nombre_npc or 'Recurso sin nombre'
            lista_assets.append({
                "id": str(a['_id']),
                "tipo": a.get('tipo'),
                "nombre": nombre_limpio,
                "estado_aprobacion": a.get("estado_aprobacion", "Pendiente"),
                "npc_id": str(a["npc_id"]) if a.get("npc_id") else None,
                "url": f"/api/assets/{a['_id']}/file" if a.get('file_path') else None
            })

        return jsonify({
            "status": "success",
            "campana": {
                "id": str(campana['_id']),
                "nombre": campana['nombre'],
                "descripcion": campana.get('descripcion', campana.get('description', '')),
                "codigo_invitacion": campana['codigo_invitacion'] if es_dm else "Oculto",
                "dm_username": dm_db['username'] if dm_db else "Desconocido",
                "jugadores": lista_jugadores,
                "assets": lista_assets,
                "soy_el_dm": es_dm
            }
        }), 200
    except Exception:
        app.logger.exception("No se pudo obtener el detalle de la campaña")
        return jsonify({"error": "No se pudo obtener la campaña"}), 500

if __name__ == '__main__':
    try:
        preparar_indices()
    except click.ClickException as error:
        error.show()
        raise SystemExit(error.exit_code) from None
    app.run(
        debug=False,
        host=os.getenv("APP_HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "5000")),
    )
