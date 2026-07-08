import os
import glob
import json
import re
import shutil
import ctypes
import winsound
import uuid
import pyttsx3
import speech_recognition as sr
import keyboard
import threading
import time
import requests
import asyncio
import tempfile
import hashlib
import socket
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import datetime, timedelta, timezone

VERSION = "1.0"
SUPABASE_URL = "https://yugyupasnuwggxvvmmxs.supabase.co"
SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Inl1Z3l1cGFzbnV3Z2d4dnZtbXhzIiwicm9sZSI6ImFub24iLCJpYXQiOjE3ODM1MDgwODUsImV4cCI6MjA5OTA4NDA4NX0.JTjsPBikEoj65xRMcaeRzBwM_LSN139-BxPhyV_Syco"

def ahora_utc():
    """UTC actual sin zona horaria (naive), comparable con las fechas del journal."""
    return datetime.now(timezone.utc).replace(tzinfo=None)

try:
    import pyperclip
    PORTAPAPELES_DISPONIBLE = True
except ImportError:
    PORTAPAPELES_DISPONIBLE = False

# --- RUTAS DEL JUEGO ---
RUTA_JOURNAL_DIR = os.path.join(os.getenv('USERPROFILE'), 'Saved Games', 'Frontier Developments', 'Elite Dangerous')
RUTA_BINDINGS_DIR = os.path.join(os.getenv('LOCALAPPDATA'), 'Frontier Developments', 'Elite Dangerous', 'Options', 'Bindings')
RUTA_CONFIG = os.path.join(os.path.dirname(__file__), 'config.json')
RUTA_AJUSTES = os.path.join(os.path.dirname(__file__), 'ajustes.json')
RUTA_CACHE_VOZ = os.path.join(os.path.dirname(__file__), 'cache_voz')

# --- APIS ONLINE (EDSM y Spansh no requieren clave; el User-Agent evita el bloqueo de Cloudflare) ---
HEADERS_HTTP = {"User-Agent": "CopilotoElite/1.0 (addon personal para Elite Dangerous)"}
URL_EDSM_SISTEMA = "https://www.edsm.net/api-v1/system"
URL_SPANSH_ESTACIONES = "https://spansh.co.uk/api/stations/search"
URL_SPANSH_RUTA_NEUTRON = "https://spansh.co.uk/api/route"        # plotter de la autopista de neutrones
URL_SPANSH_RESULTADO = "https://spansh.co.uk/api/results/"        # + job_id (el plotter es asíncrono)
URL_SPANSH_RUTA_COMERCIO = "https://spansh.co.uk/api/trade/route" # planificador de rutas comerciales (asíncrono)

RUTA_LOG = os.path.join(os.path.dirname(__file__), 'errores.log')
RUTA_FEEDBACK = os.path.join(os.path.dirname(__file__), 'feedback.json')

def log_error(contexto, e):
    """Registra un aviso en consola Y en errores.log (con tope de tamaño para no crecer sin fin)."""
    linea = f"{datetime.now():%Y-%m-%d %H:%M:%S} [AVISO] {contexto}: {type(e).__name__}: {e}"
    print(linea)
    try:
        if os.path.exists(RUTA_LOG) and os.path.getsize(RUTA_LOG) > 500_000:
            with open(RUTA_LOG, 'r', encoding='utf-8', errors='ignore') as f:
                ultimas = f.readlines()[-200:]  # conservar solo lo reciente
            with open(RUTA_LOG, 'w', encoding='utf-8') as f:
                f.writelines(ultimas)
        with open(RUTA_LOG, 'a', encoding='utf-8') as f:
            f.write(linea + "\n")
    except Exception:
        pass  # el log nunca debe romper el programa

def cargar_feedback():
    if os.path.exists(RUTA_FEEDBACK):
        try:
            with open(RUTA_FEEDBACK, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            log_error("feedback.json ilegible", e)
    return []

def guardar_feedback(lista):
    try:
        with open(RUTA_FEEDBACK, 'w', encoding='utf-8') as f:
            json.dump(lista, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log_error("No se pudo guardar feedback.json", e)

def leer_log_errores(max_lineas=80):
    """Últimas líneas del log de errores (para verlas en el panel)."""
    try:
        with open(RUTA_LOG, 'r', encoding='utf-8', errors='ignore') as f:
            return [l.rstrip("\n") for l in f.readlines()[-max_lineas:]]
    except Exception:
        return []

# --- AJUSTES DEL COPILOTO (tecla, voz, IA) — editables desde el panel CONFIG ---
AJUSTES_POR_DEFECTO = {
    "tecla_ptt": "f4",
    "voz": "es-ES-AlvaroNeural",
    "velocidad_voz": "+8%",
    "modelo_ia": "claude-opus-4-8",
    "api_key_claude": "",
    "api_key_groq": "",       # respaldo gratuito, sin tarjeta: https://console.groq.com/keys
    "modelo_groq": "llama-3.3-70b-versatile",
    "auto_escaneo": True,     # "honk" automático del Escáner de Descubrimiento al llegar a un sistema
    "boton_escaneo": "secundario",  # disparador donde tienes el escáner: "primario" o "secundario"
    "palabra_activacion": "",  # p.ej. "ordenador" para hablar sin pulsar tecla (requiere modelo_vosk)
    "mineria_pitidos": False, # en minería, usar pitidos cortos en vez de voz para cada prospección
    "stt_motor": "google",    # reconocimiento de voz: "google" (online) o "whisper" (local, pip install faster-whisper)
    "whisper_modelo": "small", # tamaño del modelo Whisper: tiny/base/small/medium (small = buen equilibrio)
    "compartir_estadisticas": True  # ping anónimo de sesión (UUID + versión) para saber cuántos usuarios activos hay
}

def cargar_ajustes():
    ajustes = dict(AJUSTES_POR_DEFECTO)
    if os.path.exists(RUTA_AJUSTES):
        try:
            with open(RUTA_AJUSTES, 'r', encoding='utf-8') as f:
                ajustes.update(json.load(f))
        except Exception as e:
            log_error("ajustes.json ilegible, usando valores por defecto", e)
    return ajustes

def guardar_ajustes(ajustes):
    try:
        with open(RUTA_AJUSTES, 'w', encoding='utf-8') as f:
            json.dump(ajustes, f, ensure_ascii=False, indent=4)
    except Exception as e:
        log_error("No se pudieron guardar los ajustes", e)

AJUSTES = cargar_ajustes()

def obtener_uuid_usuario():
    """UUID anónimo persistente — se genera la primera vez y se guarda en ajustes.json."""
    if not AJUSTES.get("uuid"):
        AJUSTES["uuid"] = str(uuid.uuid4())
        guardar_ajustes(AJUSTES)
    return AJUSTES["uuid"]

def ping_estadisticas():
    """Envía un ping anónimo de 'sesión iniciada' a Supabase. No bloquea el arranque."""
    if not AJUSTES.get("compartir_estadisticas", True):
        return
    def _ping():
        try:
            payload = {"uuid": obtener_uuid_usuario(), "version": VERSION}
            headers = {
                **HEADERS_HTTP,
                "apikey": SUPABASE_KEY,
                "Authorization": f"Bearer {SUPABASE_KEY}",
                "Content-Type": "application/json",
                "Prefer": "return=minimal",
            }
            requests.post(f"{SUPABASE_URL}/rest/v1/sesiones", json=payload, headers=headers, timeout=10)
        except Exception as e:
            log_error("ping_estadisticas", e)
    t = threading.Thread(target=_ping, daemon=True)
    t.start()

def copiar_al_portapapeles(texto):
    if not PORTAPAPELES_DISPONIBLE:
        return False
    try:
        pyperclip.copy(texto)
        return True
    except Exception as e:
        log_error("No se pudo copiar al portapapeles", e)
        return False

def obtener_ip_local():
    """IP de esta máquina en la red local, para abrir el panel desde el móvil."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

# --- DICCIONARIOS ---
NAVES_DICT = {
    "sidewinder": "Sidewinder", "diamondback": "Diamondback Scout", "diamondbackxl": "Diamondback Explorer",
    "cobramkiii": "Cobra Mark 3", "cobra_mkiii": "Cobra Mark 3", "type6": "Type 6 Transporter", "asp_scout": "Asp Scout",
    "asp": "Asp Explorer", "asp_explorer": "Asp Explorer", "python": "Python", "krait_mkii": "Krait Mark 2",
    "krait_light": "Krait Phantom", "anaconda": "Anaconda", "federation_corvette": "Corbeta Federal",
    "cutter": "Cutter Imperial", "imperial_cutter": "Cutter Imperial", "type9": "Type 9 Heavy", "type9_military": "Type 10 Defender",
    "type10": "Type 10 Defender", "vulture": "Vulture", "fer_de_lance": "Fer-de-Lance", "dolphin": "Dolphin",
    "empire_courier": "Imperial Courier", "viper": "Viper Mark 3", "viper_mkiv": "Viper Mark 4",
    "eagle": "Eagle", "hauler": "Hauler", "adder": "Adder", "type7": "Type 7 Transporter",
    "keelback": "Keelback", "federation_dropship_mkii": "Federal Assault Ship", "federation_gunship": "Federal Gunship",
    "orca": "Orca", "belugaliner": "Beluga Liner", "mamba": "Mamba", "typex": "Alliance Chieftain",
    "typex_2": "Alliance Crusader", "typex_3": "Alliance Challenger", "python_nx": "Python Mark 2",
    "type8": "Type 8 Transporter", "mandalay": "Mandalay", "cobramkv": "Cobra Mark 5", "corsair": "Corsair"
}

# Nombres de rango REALES por disciplina (0-8; del 9 al 13 son Élite I a V).
# Cada categoría tiene su propia escala en el juego, no valen nombres genéricos.
RANGOS_POR_CATEGORIA = {
    "Combate": ["Inofensivo", "Casi inofensivo", "Novato", "Competente", "Experto",
                "Maestro", "Peligroso", "Letal", "Élite"],
    "Comercio": ["Sin blanca", "Casi sin blanca", "Buhonero", "Tratante", "Comerciante",
                 "Corredor", "Emprendedor", "Magnate", "Élite"],
    "Exploración": ["Sin rumbo", "Casi sin rumbo", "Explorador", "Topógrafo", "Rastreador",
                    "Descubridor", "Expedicionario", "Pionero", "Élite"],
}

def nombre_rango(categoria, num):
    nombres = RANGOS_POR_CATEGORIA.get(categoria, [])
    if 0 <= num < len(nombres):
        return nombres[num]
    if 9 <= num <= 13:  # Élite I..V
        return "Élite " + ["I", "II", "III", "IV", "V"][num - 9]
    return "Desconocido"

MAPEO_XML = {
    "tren de aterrizaje": "LandingGearToggle", "luces": "ShipSpotLightToggle", "bodega": "ToggleCargoScoop",
    "armas": "DeployHardpointToggle", "silencio": "ToggleButtonUpInput", "flight assist": "ToggleFlightAssist",
    "mapa galáctico": "GalaxyMapOpen", "mapa de sistema": "SystemMapOpen",
    "panel de rol": "FocusRadarPanel", "cámara externa": "PhotoCameraToggle",
    "disipador": "DeployHeatSink", "chaff": "FireChaffLauncher"
}

# --- FLAGS DE Status.json (documentación oficial del journal) ---
FLAGS_STATUS = {
    "acoplado": 1, "aterrizado": 2, "tren": 4, "escudos": 8, "supercrucero": 16,
    "fa_off": 32, "armas": 64, "luces": 256, "bodega": 512, "silencio": 1024,
    "recogiendo_fuel": 2048, "masa_bloqueada": 65536, "fsd_cargando": 131072,
    "fsd_enfriando": 262144, "combustible_bajo": 524288, "sobrecalentamiento": 1048576,
    "interdiccion": 8388608
}

# --- FLAGS2 de Status.json: estado A PIE (Odyssey). Bits del campo "Flags2" ---
FLAGS2_PIE = {
    "a_pie": 1, "en_lanzadera": 2, "a_pie_en_estacion": 8, "a_pie_en_planeta": 16,
    "oxigeno_bajo": 64, "salud_baja": 128, "frio": 256, "calor": 512,
    "muy_frio": 1024, "muy_calor": 2048, "atmosfera_respirable": 65536
}

# --- BASE DE DATOS DE MATERIALES (137, generada desde EDCD/FDevIDs — datos oficiales del juego) ---
# ruta: materiales_datos.json (grado y categoría reales de cada material del juego)
# Los Crudos llevan traducción química directa (fiable). Fabricados/Codificados no
# se traducen a mano (nombres de fantasía, alto riesgo de error): su nombre en
# español real se APRENDE la primera vez que aparece en tu journal (event Materials),
# que ya viene localizado si tu cliente de Elite está en español. Se cachea en
# materiales_aprendidos.json y a partir de ahí el copiloto lo reconoce por voz.
RUTA_MATERIALES_DATOS = os.path.join(os.path.dirname(__file__), 'materiales_datos.json')
RUTA_MATERIALES_APRENDIDOS = os.path.join(os.path.dirname(__file__), 'materiales_aprendidos.json')

def cargar_materiales_datos():
    try:
        with open(RUTA_MATERIALES_DATOS, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        log_error("No se pudo cargar materiales_datos.json (¿falta el archivo?)", e)
        return {}

def cargar_materiales_aprendidos():
    if os.path.exists(RUTA_MATERIALES_APRENDIDOS):
        try:
            with open(RUTA_MATERIALES_APRENDIDOS, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            log_error("materiales_aprendidos.json ilegible", e)
    return {}

MATERIALES_DATOS = cargar_materiales_datos()
MATERIALES_APRENDIDOS = cargar_materiales_aprendidos()

def aprender_nombre_material(nombre_interno, nombre_localizado):
    """Guarda el nombre real en español la primera vez que el journal lo revela."""
    clave = nombre_interno.lower()
    if clave not in MATERIALES_DATOS or not nombre_localizado or nombre_localizado == nombre_interno:
        return
    if MATERIALES_APRENDIDOS.get(clave) == nombre_localizado:
        return
    MATERIALES_APRENDIDOS[clave] = nombre_localizado
    try:
        with open(RUTA_MATERIALES_APRENDIDOS, 'w', encoding='utf-8') as f:
            json.dump(MATERIALES_APRENDIDOS, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log_error("No se pudo guardar materiales_aprendidos.json", e)

def nombre_mostrar_material(clave, datos):
    """Mejor nombre disponible: aprendido del journal > traducción fiable > grupo+grado > inglés."""
    if clave in MATERIALES_APRENDIDOS:
        return MATERIALES_APRENDIDOS[clave]
    if datos.get("nombre_es"):
        return datos["nombre_es"]
    if datos.get("grupo_es"):
        return f"{datos['grupo_es']} grado {datos['grado']}"
    return datos["nombre_en"]

def buscar_material(texto_busqueda):
    """Busca un material por nombre en español (aprendido o traducido), inglés o grupo.
    Devuelve (clave, datos) o None."""
    texto = texto_busqueda.lower()
    palabras_busqueda = set(texto.split())
    for clave, datos in MATERIALES_DATOS.items():
        candidatos = [MATERIALES_APRENDIDOS.get(clave), datos.get("nombre_es"),
                      datos.get("nombre_en"), datos.get("simbolo")]
        for candidato in candidatos:
            if not candidato:
                continue
            candidato_low = candidato.lower()
            if candidato_low in texto or (len(candidato_low) > 3 and candidato_low in palabras_busqueda):
                return clave, datos
    return None

# Categoría local -> valor del filtro material_trader de Spansh
CATEGORIA_SPANSH = {"Crudo": "Raw", "Fabricado": "Manufactured", "Codificado": "Encoded"}
NOMBRE_COMERCIANTE = {"Crudo": "Comerciante de Materias Crudas", "Fabricado": "Comerciante de Materiales Fabricados", "Codificado": "Comerciante de Datos Codificados"}

# --- BASE DE DATOS DE INGENIEROS (25 de nave, generada desde EDCD/FDevIDs + Inara) ---
# ruta: ingenieros_datos.json — sistemas verificados al 100% (id64 real vía EDSM), bases y
# especialidades desde inara.cz, requisitos de desbloqueo con nivel de "confianza" explícito
# (alta/media/disputado). Cuando hay contradicción real entre fuentes se marca "disputado" y
# el copiloto lo dice así en vez de inventar un número — mejor un hueco honesto que un dato falso.
RUTA_INGENIEROS_DATOS = os.path.join(os.path.dirname(__file__), 'ingenieros_datos.json')

def cargar_ingenieros_datos():
    try:
        with open(RUTA_INGENIEROS_DATOS, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        log_error("No se pudo cargar ingenieros_datos.json (¿falta el archivo?)", e)
        return {}

DB_INGENIEROS = cargar_ingenieros_datos()

# --- BASE DE DATOS DE INGENIEROS DE ODYSSEY (13, trajes y armas de infantería) ---
# ruta: ingenieros_odyssey_datos.json — sistemas verificados al 100% vía EDSM (igual que los
# de nave). Los requisitos de desbloqueo tienen MENOS confianza que los de nave: Inara y la
# wiki estuvieron bloqueados durante la investigación, así que la mayoría viene de fuentes
# comunitarias cruzadas (confianza "media") y dos campos quedan explícitamente "no_verificado"
# en vez de rellenarse con una suposición.
RUTA_INGENIEROS_ODYSSEY_DATOS = os.path.join(os.path.dirname(__file__), 'ingenieros_odyssey_datos.json')

def cargar_ingenieros_odyssey_datos():
    try:
        with open(RUTA_INGENIEROS_ODYSSEY_DATOS, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        log_error("No se pudo cargar ingenieros_odyssey_datos.json (¿falta el archivo?)", e)
        return {}

DB_INGENIEROS_ODYSSEY = cargar_ingenieros_odyssey_datos()

def buscar_ingeniero(texto_busqueda, base_datos=None):
    """Busca un ingeniero por cualquier palabra de más de 3 letras de su nombre. Devuelve (clave, datos) o None.
    Si no se indica base_datos, busca primero entre los de nave y luego entre los de Odyssey."""
    texto = texto_busqueda.lower()
    palabras_busqueda = set(texto.split())
    bases = [base_datos] if base_datos is not None else [DB_INGENIEROS, DB_INGENIEROS_ODYSSEY]
    for base in bases:
        for clave, datos in base.items():
            palabras_nombre = [p for p in clave.split() if len(p) > 3]
            if any(p in palabras_busqueda for p in palabras_nombre) or clave in texto:
                return clave, datos
    return None

GUIA_COMERCIANTES = {
    "Crudo": "Comerciante de Materias Crudas. Se encuentran en estaciones de economía de Refinería o Extracción.",
    "Fabricado": "Comerciante de Materiales Fabricados. Se encuentran en estaciones de economía Industrial.",
    "Codificado": "Comerciante de Datos Codificados. Se encuentran en estaciones de economía de Alta Tecnología o Extracción."
}

# Mercancías reales que se compran con créditos. "commodity_en" permite buscar la estación
# más cercana en tiempo real vía Spansh; los datos fijos son el plan B si no hay internet.
DB_ESTACIONES = {
    "aleación meta": {"item": "Aleación Meta", "commodity_en": "Meta-Alloys", "sistema": "Maia", "estacion": "Darnielle's Progress", "saltos": "Variable"},
    "reliquias soontill": {"item": "Reliquias de Soontill", "commodity_en": "Soontill Relics", "sistema": "Ngurii", "estacion": "Cheranovsky City", "saltos": "Variable"},
    "circuitos imperiales": {"item": "Circuitos Imperiales", "sistema": "LTT 9810", "estacion": "Cleve Hub", "saltos": "Variable"},
    "conductores biotecnología": {"item": "Conductores de Biotecnología", "sistema": "Ngalinn", "estacion": "Gehry Gateway", "saltos": "Variable"},
    "componentes placas": {"item": "Componentes de Placas", "sistema": "HR 7321", "estacion": "Kingsbury Hub", "saltos": "Variable"}
}

# Mercancías comunes ES -> nombre en Spansh, para "dónde vendo [mercancía]".
# Cubre sobre todo minería (lo que más se vende) y comercio básico.
DB_MERCANCIAS = {
    "platino": "Platinum", "painita": "Painite", "painite": "Painite", "osmio": "Osmium",
    "oro": "Gold", "plata": "Silver", "paladio": "Palladium", "alexandrita": "Alexandrite",
    "ópalo": "Void Opals", "opalo": "Void Opals", "tritio": "Tritium",
    "diamante": "Low Temperature Diamonds", "bromelita": "Bromellite", "monacita": "Monazite",
    "musgravita": "Musgravite", "benitoita": "Benitoite", "benitoíta": "Benitoite",
    "grandidierita": "Grandidierite", "serendibita": "Serendibite", "rodplumsita": "Rhodplumsite",
    "bauxita": "Bauxite", "indita": "Indite", "bertrandita": "Bertrandite",
    "berilio": "Beryllium", "samario": "Samarium", "praseodimio": "Praseodymium",
    "uranio": "Uranium", "cobre": "Copper", "aluminio": "Aluminium", "titanio": "Titanium",
    "litio": "Lithium", "plomo": "Lead", "agua": "Water", "pescado": "Fish",
    "té": "Tea", "cafe": "Coffee", "café": "Coffee", "cerveza": "Beer", "vino": "Wine",
    "tabaco": "Tobacco", "explosivos": "Explosives", "hidrógeno": "Hydrogen Fuel",
    "hidrogeno": "Hydrogen Fuel", "biorresiduos": "Biowaste", "biodesechos": "Biowaste"
}

def buscar_mercancia(comando):
    """Devuelve (nombre_dicho, nombre_spansh) si el comando menciona una mercancía conocida."""
    for clave, nombre_en in DB_MERCANCIAS.items():
        if clave in comando:
            return clave, nombre_en
    return None

# --- GUÍA DE FARMEO DEL COMANDANTE (sus rutas personales, Type 8 dedicada) ---
# Regla de oro: cada recogida da 3 unidades (x3), no ocupa bodega y va al
# inventario de ingeniería. Con estas tres rutas se cubre toda la ingeniería de naves.
DB_FARMEO = {
    "Codificado": {
        "palabras": ("codificado", "datos", "antena", "jameson"),
        "metodo": ("Vuele al lugar del accidente del Cobra de Jameson, sistema HIP 12099, planeta 1 B. "
                   "Baje en SRV y escanee las cinco antenas de comunicaciones: datos de grado alto y excepciones varias."),
        "destino": {"item": "Farmeo: datos codificados", "sistema": "HIP 12099", "estacion": "Jameson Crash Site (planeta 1 B)", "saltos": "Variable"}
    },
    "Fabricado": {
        "palabras": ("fabricado", "manufacturado", "compuesto", "emisiones"),
        "metodo": ("Busque señales de Emisiones de Alta Calidad en sistemas de la Federación con más de 25 millones de habitantes: "
                   "sueltan Compuestos de Core Dynamics y Compuestos con Patente. Se recogen en el espacio con drones recolectores."),
        "destino": None
    },
    "Crudo": {
        "palabras": ("crudo", "materia prima", "materias primas", "tungsteno", "vanadio"),
        "metodo": ("Su sistema de materias primas: HIP 36601, a unos 2.500 años luz. Muchos planetas aterrizables donde "
                   "recoger tungsteno, vanadio y demás materias primas con el SRV."),
        "destino": {"item": "Farmeo: materias primas", "sistema": "HIP 36601", "estacion": "Planetas aterrizables (SRV)", "saltos": "Variable"}
    },
    "Guardián armas": {
        "palabras": ("arma guardián", "arma guardian", "armas guardián", "armas guardian", "plano de arma", "planos de arma"),
        "metodo": ("Planos de armas Guardián: vuele a un Sitio Guardián. El más farmeado está en Synuefe XR-H d11-102, "
                   "con tres estructuras juntas. Baje en SRV, active los pilares esquivando a los centinelas y recoja los "
                   "Fragmentos de Plano de Arma. Luego se desbloquean en un Intermediario Tecnológico Humano. "
                   "Aviso: confirme el cuerpo exacto en el mapa del sistema al llegar."),
        "destino": {"item": "Farmeo: planos de armas Guardián", "sistema": "Synuefe XR-H d11-102", "estacion": "Sitio Guardián (superficie)", "saltos": "Variable"}
    },
    "Guardián módulos": {
        "palabras": ("módulo guardián", "modulo guardian", "módulos guardián", "modulos guardian", "plano de módulo", "planos de módulo", "planos de modulo"),
        "metodo": ("Planos de módulos Guardián, como el potenciador de FSD: en los Sitios Guardián de la región de Synuefe, "
                   "por ejemplo Synuefe XR-H d11-102, recoja Fragmentos de Plano de Módulo y componentes tecnológicos. "
                   "Necesitará además reliquias y datos de Ruinas Guardián. Se desbloquean en un Intermediario Tecnológico Guardián. "
                   "Aviso: confirme el cuerpo exacto en el mapa del sistema al llegar."),
        "destino": {"item": "Farmeo: planos de módulos Guardián", "sistema": "Synuefe XR-H d11-102", "estacion": "Sitio Guardián (superficie)", "saltos": "Variable"}
    }
}

# --- BASE DE DATOS DE PLANOS DE INGENIERÍA (recetas de material, generada desde EDCD) ---
# ruta: planos_datos.json — datos oficiales del repo coriolis-data (EDCD). Materiales POR TIRADA
# de cada grado, ya mapeados a la clave interna del juego y su categoría. NO son cantidades
# inventadas: vienen de la fuente comunitaria de referencia. Aviso importante: cada grado
# necesita VARIAS tiradas en la práctica; esto es el mínimo de una tirada por grado.
RUTA_PLANOS_DATOS = os.path.join(os.path.dirname(__file__), 'planos_datos.json')

def cargar_planos_datos():
    try:
        with open(RUTA_PLANOS_DATOS, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        log_error("No se pudo cargar planos_datos.json", e)
        return {}

DB_PLANOS = cargar_planos_datos()

# Disparadores de voz (español) -> nombre interno del plano (fdname de EDCD). Los más usados;
# el primero que coincida gana, así que van de más específico a más genérico.
DISPARADORES_PLANO = [
    (("propulsores sucios", "motores sucios", "sucio"), "Engine_Dirty"),
    (("propulsores reforzados", "motores reforzados"), "Engine_Reinforced"),
    (("propulsores afinados", "motores afinados", "afinado"), "Engine_Tuned"),
    (("hipermotor", "fsd", "motor de salto", "largo alcance del fsd"), "FSD_LongRange"),
    (("interdictor",), "FSDinterdictor_LongRange"),
    (("escudo térmico", "escudo termico"), "ShieldGenerator_Thermic"),
    (("escudo cinético", "escudo cinetico"), "ShieldGenerator_Kinetic"),
    (("escudo optimizado", "escudo enhanced"), "ShieldGenerator_Optimised"),
    (("escudo reforzado", "generador de escudo"), "ShieldGenerator_Reinforced"),
    (("potenciador de escudo", "amplificador de escudo", "booster de escudo"), "ShieldBooster_HeavyDuty"),
    (("planta blindada", "reactor blindado", "planta de energía blindada"), "PowerPlant_Armoured"),
    (("planta sobrealimentada", "reactor sobrealimentado"), "PowerPlant_Boosted"),
    (("distribuidor de alta frecuencia", "distribuidor cargado"), "PowerDistributor_HighFrequency"),
    (("distribuidor de energía", "distribuidor de alta capacidad", "distribuidor"), "PowerDistributor_HighCapacity"),
    (("arma sobrecargada", "sobrecargada"), "Weapon_Overcharged"),
    (("arma de largo alcance", "cañón de largo alcance"), "Weapon_LongRange"),
    (("arma eficiente", "eficiente"), "Weapon_Efficient"),
    (("cadencia rápida", "disparo rápido"), "Weapon_RapidFire"),
    (("blindaje pesado", "coraza pesada", "blindaje reforzado", "blindaje"), "Armour_HeavyDuty"),
    (("refuerzo de casco",), "HullReinforcement_HeavyDuty"),
    (("sensores de largo alcance", "sensores largo alcance"), "Sensor_LongRange"),
    (("recolector blindado", "fuel scoop", "recolector de combustible"), "FuelScoop_Shielded"),
]

def buscar_plano_por_voz(comando):
    for claves, fdname in DISPARADORES_PLANO:
        if any(k in comando for k in claves):
            return fdname
    return None

def grado_de_comando(comando):
    m = re.search(r"grado\s+(\d)", comando) or re.search(r"nivel\s+(\d)", comando) or re.search(r"\bg\s?(\d)\b", comando)
    if m:
        return max(1, min(5, int(m.group(1))))
    for palabra, val in {"uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5}.items():
        if f"grado {palabra}" in comando or f"nivel {palabra}" in comando:
            return val
    return 5

def analizar_plano(fdname, grado):
    """Materiales que faltan para llegar a 'grado' (mínimo de una tirada por grado, 1..grado).
    Cruza con el inventario vivo. Devuelve dict o None."""
    plano = DB_PLANOS.get(fdname)
    if not plano:
        return None
    necesita = {}
    for g in range(1, grado + 1):
        for c in plano["grados"].get(str(g), []):
            if c.get("clave"):
                necesita[c["clave"]] = necesita.get(c["clave"], 0) + c["cantidad"]
    faltan = []
    for clave, req in necesita.items():
        tengo = conteo_materiales.get(clave, 0)
        if tengo < req:
            datos = MATERIALES_DATOS.get(clave, {})
            faltan.append({"nombre": nombre_mostrar_material(clave, datos),
                           "categoria": datos.get("categoria", "?"), "faltan": req - tengo})
    faltan.sort(key=lambda x: -x["faltan"])
    return {"nombre": plano["nombre"], "faltan": faltan, "total": len(necesita)}

# Vista para el panel /ingenieros — derivada de DB_INGENIEROS, sin datos duplicados
def construir_informe_ingenieros():
    informe = {}
    for clave, datos in DB_INGENIEROS.items():
        informe[clave.title()] = {"Sistema": datos["sistema"], "Base": datos["base"], "Especialidad": datos["especialidad"]}
    return informe

INFORME_INGENIEROS = construir_informe_ingenieros()

def construir_informe_ingenieros_odyssey():
    informe = {}
    for clave, datos in DB_INGENIEROS_ODYSSEY.items():
        informe[clave.title()] = {"Sistema": datos["sistema"], "Base": datos["base"], "Especialidad": datos["especialidad"]}
    return informe

INFORME_INGENIEROS_ODYSSEY = construir_informe_ingenieros_odyssey()

# --- GESTIÓN DE CONFIGURACIÓN DE TECLAS ---
def cargar_config_automatica():
    """Lee las teclas reales del archivo .binds del juego (carpeta Options\\Bindings).
    Formato real: <LandingGearToggle><Primary Device="Keyboard" Key="Key_L"/></LandingGearToggle>"""
    try:
        archivos_binds = glob.glob(os.path.join(RUTA_BINDINGS_DIR, '*.binds'))
        if not archivos_binds:
            return None
        archivo_mas_reciente = max(archivos_binds, key=os.path.getmtime)
        tree = ET.parse(archivo_mas_reciente)
        root = tree.getroot()
        config_auto = {}
        for accion, xml_tag in MAPEO_XML.items():
            nodo = root.find(xml_tag)
            if nodo is None:
                continue
            for binding in ('Primary', 'Secondary'):
                b = nodo.find(binding)
                if b is not None and b.get('Device') == 'Keyboard' and b.get('Key', '').startswith('Key_'):
                    config_auto[accion] = b.get('Key').replace('Key_', '').lower()
                    break
        if config_auto:
            print(f"Teclas cargadas automáticamente desde: {os.path.basename(archivo_mas_reciente)} ({len(config_auto)} acciones)")
            return config_auto
        return None
    except Exception as e:
        log_error("No se pudieron leer los .binds del juego", e)
        return None

def cargar_config():
    config_auto = cargar_config_automatica()
    if config_auto:
        return config_auto
    config_por_defecto = {"tren de aterrizaje": "l", "luces": "insert", "bodega": "home", "armas": "u", "silencio": "delete", "flight assist": "z", "mapa galáctico": "m", "mapa de sistema": "n", "panel de rol": "1", "cámara externa": "v", "disipador": "x", "chaff": "c"}
    if not os.path.exists(RUTA_CONFIG):
        try:
            with open(RUTA_CONFIG, 'w', encoding='utf-8') as f:
                json.dump(config_por_defecto, f, ensure_ascii=False, indent=4)
        except Exception as e:
            log_error("No se pudo crear config.json", e)
        return config_por_defecto
    try:
        with open(RUTA_CONFIG, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        log_error("config.json ilegible, usando valores por defecto", e)
        return config_por_defecto

ACCIONES_JUEGO = cargar_config()

# --- TECLAS DE INTERFAZ (paneles/menús) para macros como "solicitar aterrizaje" ---
# El juego NO tiene tecla directa de "solicitar atraque": se hace navegando el panel
# izquierdo (pestaña Contactos). Leemos las teclas UI reales de los .binds; si alguna
# no está asignada a teclado, usamos los valores por defecto del juego (WASD + espacio).
MAPEO_XML_UI = {
    "panel_izquierdo": "FocusLeftPanel", "siguiente_pestana": "CycleNextPanel",
    "ui_arriba": "UI_Up", "ui_abajo": "UI_Down", "ui_seleccionar": "UI_Select", "ui_atras": "UI_Back"
}
TECLAS_UI_DEFECTO = {
    "panel_izquierdo": "1", "siguiente_pestana": "e",
    "ui_arriba": "w", "ui_abajo": "s", "ui_seleccionar": "space", "ui_atras": "backspace"
}

def cargar_teclas_ui():
    teclas = dict(TECLAS_UI_DEFECTO)
    try:
        archivos_binds = glob.glob(os.path.join(RUTA_BINDINGS_DIR, '*.binds'))
        if not archivos_binds:
            return teclas
        root = ET.parse(max(archivos_binds, key=os.path.getmtime)).getroot()
        for accion, xml_tag in MAPEO_XML_UI.items():
            nodo = root.find(xml_tag)
            if nodo is None:
                continue
            for binding in ('Primary', 'Secondary'):
                b = nodo.find(binding)
                if b is not None and b.get('Device') == 'Keyboard' and b.get('Key', '').startswith('Key_'):
                    teclas[accion] = b.get('Key').replace('Key_', '').lower()
                    break
    except Exception as e:
        log_error("No se pudieron leer las teclas de interfaz de los .binds", e)
    return teclas

TECLAS_UI = cargar_teclas_ui()

# --- TECLAS DE DISPARO (para el "honk" automático del Escáner de Descubrimiento) ---
# Acepta teclado o botones del ratón (Mouse_1/Mouse_2), que es lo habitual; si el
# disparador solo está en el HOTAS, no podemos pulsarlo por software.
MAPEO_XML_DISPARO = {"primario": "PrimaryFire", "secundario": "SecondaryFire"}

def cargar_teclas_disparo():
    teclas = {}
    try:
        archivos_binds = glob.glob(os.path.join(RUTA_BINDINGS_DIR, '*.binds'))
        if not archivos_binds:
            return teclas
        root = ET.parse(max(archivos_binds, key=os.path.getmtime)).getroot()
        for nombre, xml_tag in MAPEO_XML_DISPARO.items():
            nodo = root.find(xml_tag)
            if nodo is None:
                continue
            for binding in ('Primary', 'Secondary'):
                b = nodo.find(binding)
                if b is None:
                    continue
                if b.get('Device') == 'Keyboard' and b.get('Key', '').startswith('Key_'):
                    teclas[nombre] = b.get('Key').replace('Key_', '').lower()
                    break
                if b.get('Device') == 'Mouse' and b.get('Key') in ('Mouse_1', 'Mouse_2'):
                    teclas[nombre] = 'raton:' + ('izquierdo' if b.get('Key') == 'Mouse_1' else 'derecho')
                    break
    except Exception as e:
        log_error("No se pudieron leer las teclas de disparo de los .binds", e)
    return teclas

TECLAS_DISPARO = cargar_teclas_disparo()
_aviso_honk_sin_tecla = [False]

# mouse_event: flags de pulsar/soltar cada botón
_RATON_EVENTOS = {"izquierdo": (0x0002, 0x0004), "derecho": (0x0008, 0x0010)}

def mantener_disparador(control, segundos):
    """Mantiene pulsado un disparador: tecla de teclado o botón del ratón ('raton:izquierdo')."""
    if control.startswith("raton:"):
        down, up = _RATON_EVENTOS[control.split(":", 1)[1]]
        try:
            ctypes.windll.user32.mouse_event(down, 0, 0, 0, 0)
            time.sleep(segundos)
        finally:
            ctypes.windll.user32.mouse_event(up, 0, 0, 0, 0)
    else:
        enviar_tecla(control, mantener=segundos)

def ejecutar_honk():
    """Mantiene pulsado el disparador del Escáner de Descubrimiento tras llegar a un
    sistema (el clásico "honk"). Se lanza en hilo aparte para no bloquear el monitor.
    Nota: el honk solo funciona si el escáner está en el grupo de disparo activo; en
    supercrucero es seguro aunque haya armas en ese botón (no pueden desplegarse)."""
    boton = AJUSTES.get("boton_escaneo", "secundario")
    control = TECLAS_DISPARO.get(boton)
    if not control:
        if not _aviso_honk_sin_tecla[0]:
            _aviso_honk_sin_tecla[0] = True
            hablar(f"Para el escaneo automático, asigne el disparador {boton} a una tecla del teclado o a un botón del ratón en los controles del juego.")
        return
    time.sleep(2.5)  # dejar terminar la animación de salida del hiperespacio
    try:
        mantener_disparador(control, 7)  # el escáner tarda unos 6 segundos en cargar
    except Exception as e:
        log_error("No se pudo ejecutar el escaneo automático", e)

# --- ENVÍO DE TECLAS ROBUSTO PARA ELITE DANGEROUS (scancodes vía SendInput) ---
# Elite lee el teclado por DirectInput: solo reconoce pulsaciones enviadas como
# "scancode" de hardware Y mantenidas un instante. keyboard.send() manda teclas
# "virtuales" demasiado rápido y el juego las ignora (sobre todo en menús). Esto
# reproduce una pulsación física real, que es lo que ED espera.
_KEYEVENTF_EXTENDED = 0x0001
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_SCANCODE = 0x0008

class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT)]
    _anonymous_ = ("u",)
    _fields_ = [("type", ctypes.c_ulong), ("u", _U)]

# Teclas "extendidas": la librería devuelve un scancode ambiguo (p. ej. 'insert'->82,
# igual que Numpad-0). Hay que forzar el flag extendido o Elite recibe la tecla numérica.
_TECLAS_EXTENDIDAS = {
    "insert", "delete", "supr", "home", "inicio", "end", "fin",
    "page up", "pageup", "re pag", "page down", "pagedown", "av pag",
    "up", "down", "left", "right", "arriba", "abajo", "izquierda", "derecha",
    "right ctrl", "right alt", "right menu", "ctrl derecho", "alt derecho",
}

def _pulsar_scancode(scan, presionar, extendida=False):
    flags = _KEYEVENTF_SCANCODE | (0 if presionar else _KEYEVENTF_KEYUP)
    if scan & 0xE000 == 0xE000:  # ya viene marcada como extendida
        extendida = True
        scan &= 0xFF
    if extendida:
        flags |= _KEYEVENTF_EXTENDED
    inp = _INPUT(type=1, u=_INPUT._U(ki=_KEYBDINPUT(0, scan, flags, 0, None)))
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))

def enviar_tecla(nombre, mantener=0.06):
    """Pulsa una tecla como un teclado físico (scancode) y la mantiene un instante,
    para que Elite Dangerous la registre. Devuelve False si no reconoce la tecla."""
    try:
        scan = keyboard.key_to_scan_codes(nombre)[0]
    except Exception as e:
        log_error(f"No conozco el scancode de la tecla '{nombre}'", e)
        return False
    extendida = nombre.lower() in _TECLAS_EXTENDIDAS
    try:
        _pulsar_scancode(scan, True, extendida)
        time.sleep(mantener)
        _pulsar_scancode(scan, False, extendida)
        return True
    except Exception as e:
        log_error(f"No se pudo enviar la tecla '{nombre}' por scancode", e)
        return False

def solicitar_atraque():
    """Abre el panel de contactos y deja que el comandante remate la solicitud.
    Automatizar toda la navegación del menú es frágil (Elite recuerda la última
    pestaña que abriste, así que el conteo de pestañas no es fiable). Abrir el
    panel sí es fiable, y desde ahí son dos toques manuales."""
    st = leer_status()
    if st and st["acoplado"]:
        hablar("Ya estamos acoplados, comandante.")
        return
    if st and st["supercrucero"]:
        hablar("Salga a vuelo normal cerca de la estación antes de solicitar atraque.")
        return
    if enviar_tecla(TECLAS_UI["panel_izquierdo"]):
        hablar("Panel abierto. Vaya a la pestaña de Contactos y solicite atraque, comandante.")
    else:
        hablar("No he podido abrir el panel. Ábralo usted y solicite atraque.")

# --- ESTADO GLOBAL ---
estado_nave = {
    "cmdr": "Esperando...", "sistema": "Esperando...", "estacion": "Esperando...", "estado": "Iniciando sistemas...",
    "nave": "Desconocida", "creditos": "0",
    "rango_combate": "--", "rango_comercio": "--", "rango_exploracion": "--",
    "rango_combate_num": 0, "rango_comercio_num": 0, "rango_exploracion_num": 0,
    "rango_combate_prog": 0, "rango_comercio_prog": 0, "rango_exploracion_prog": 0,
    "objetivo": "Ninguno", "hablando": False, "inventario": "",
    "ingenieros_desbloqueados": [], "modulos_nave": [],
    "ruta_destino": None, "ruta_timestamp": 0,
    "ruta_neutron": [], "ruta_neutron_indice": 0, "ruta_neutron_destino": "",
    "descubrimientos": [],
    "vuelo": {}
}
voz_lock = threading.Lock()
cache_edsm = {}
cache_coords = {}          # coordenadas de sistemas (EDSM), para calcular distancias
rango_salto_nave = [0.0]   # años luz por salto (MaxJumpRange del último Loadout)
capacidad_fuel = [0.0]     # toneladas del depósito principal (FuelCapacity.Main del Loadout)

# Tope del inventario de ingeniería por grado del material (mismo límite para crudos,
# fabricados y codificados). Al llegar al tope, recoger más no sirve de nada.
CAPS_MATERIAL_POR_GRADO = {1: 300, 2: 250, 3: 200, 4: 150, 5: 100}
conteo_materiales = {}         # nombre_interno -> cantidad actual (se mantiene en vivo)
materiales_tope_avisado = set()

# --- MOTOR DE VOZ (se inicializa UNA sola vez) ---
def crear_motor_voz():
    engine = pyttsx3.init()
    try:
        for voice in engine.getProperty('voices'):
            nombre = (voice.name or "").lower()
            idioma = ""
            try:
                if voice.languages:
                    idioma = str(voice.languages[0]).lower()
            except Exception:
                pass
            if 'spanish' in idioma or 'spanish' in nombre or 'español' in nombre or 'helena' in nombre or 'pablo' in nombre or 'sabina' in nombre:
                engine.setProperty('voice', voice.id)
                break
    except Exception as e:
        log_error("No se pudo seleccionar voz en español", e)
    engine.setProperty('rate', 160)
    engine.setProperty('volume', 1.0)
    return engine

motor_voz = crear_motor_voz()

# --- VOZ NEURONAL ONLINE (Edge TTS) con respaldo automático a voz local ---
# La voz y velocidad se configuran en ajustes.json o desde el panel CONFIG.
# Lista de voces disponibles: python -m edge_tts --list-voices (filtra por es-)
try:
    import edge_tts
    from playsound import playsound
    EDGE_TTS_DISPONIBLE = True
except ImportError:
    EDGE_TTS_DISPONIBLE = False
    print("[AVISO] edge-tts o playsound no instalados. Usando voz local (pyttsx3). Instala con: pip install edge-tts playsound")

# Frases fijas que se pre-generan al arrancar para que suenen al instante
FRASES_FRECUENTES = [
    "Desacoplados. Buen viaje, comandante.",
    "Objetivo guardado.", "Objetivo borrado.", "Cancelando anotación.",
    "Listo para anotar. Diga su objetivo ahora.",
    "Consultando la red galáctica. Un momento.",
    "Consultando mercados galácticos. Un momento.",
    "Aviso: nivel de combustible por debajo del 25 por ciento. Recomiendo repostar.",
    "¡Alerta! Sobrecalentamiento de la nave. Despliegue un disipador.",
    "¡Alerta! Nos están interceptando. Someterse o luchar, comandante.",
    "He mostrado la lista de comandos en su panel visual.",
    "He desplegado la base de datos de ingenieros en su panel visual.",
    "Solicitando permiso de atraque.",
    "Ya estamos acoplados, comandante.",
    "¡Alerta! Escudos caídos. Maniobras evasivas, comandante.",
    "Escudos restablecidos.",
    "Asteroide sin interés.",
    "Asteroide ya explotado. Busque otro.",
    "Bodega de carga llena, comandante.",
    "Sistema completamente cartografiado. Todos los cuerpos identificados.",
    "¡Salud crítica! Use un botiquín o repliéguese, comandante.",
    "Depósito lleno, comandante. Puede continuar el salto.",
]

def _ruta_cache_voz(texto):
    clave = hashlib.md5(f"{AJUSTES['voz']}|{AJUSTES['velocidad_voz']}|{texto}".encode('utf-8')).hexdigest()
    return os.path.join(RUTA_CACHE_VOZ, f"{clave}.mp3")

def _generar_audio(texto, ruta_destino):
    async def generar():
        comm = edge_tts.Communicate(texto, AJUSTES['voz'], rate=AJUSTES['velocidad_voz'])
        await comm.save(ruta_destino)
    asyncio.run(generar())

# Reproducción por MCI de Windows (winmm, sin dependencias): permite CORTAR la voz
# en mitad de una frase pulsando la tecla PTT. playsound queda como plan B.
_contador_mci = [0]

def _mci(comando):
    buf = ctypes.create_unicode_buffer(255)
    err = ctypes.windll.winmm.mciSendStringW(comando, buf, 254, 0)
    return err, buf.value

# Tras cortar la voz con PTT se descartan las frases que esperaban en cola durante
# un instante: cortar significa "silencio", no "dime lo siguiente que tenías pendiente".
VOZ_DESCARTAR_HASTA = [0.0]

def reproducir_interrumpible(ruta):
    """Reproduce un mp3 y lo corta si el comandante pulsa la tecla PTT. True si terminó entero."""
    _contador_mci[0] += 1
    alias = f"voz{_contador_mci[0]}"
    err, _ = _mci(f'open "{ruta}" type mpegvideo alias {alias}')
    if err != 0:
        playsound(ruta)  # MCI no disponible en este equipo
        return True
    try:
        _mci(f'play {alias}')
        tecla = AJUSTES.get("tecla_ptt", "f4")
        while True:
            _, modo = _mci(f'status {alias} mode')
            if modo != 'playing':
                return True
            try:
                if keyboard.is_pressed(tecla):
                    _mci(f'stop {alias}')
                    VOZ_DESCARTAR_HASTA[0] = time.time() + 1.5
                    print("[Voz interrumpida por el comandante]")
                    return False
            except Exception:
                pass  # nombre de tecla raro: seguimos reproduciendo sin opción de corte
            time.sleep(0.05)
    finally:
        _mci(f'close {alias}')

def hablar_edge_tts(texto):
    os.makedirs(RUTA_CACHE_VOZ, exist_ok=True)
    ruta_cache = _ruta_cache_voz(texto)
    if not os.path.exists(ruta_cache):
        fd, ruta_temp = tempfile.mkstemp(suffix='.mp3', prefix='voz_', dir=RUTA_CACHE_VOZ)
        os.close(fd)
        try:
            _generar_audio(texto, ruta_temp)
            os.replace(ruta_temp, ruta_cache)
        except Exception:
            try:
                os.remove(ruta_temp)
            except OSError:
                pass
            raise
    reproducir_interrumpible(ruta_cache)

def pregenerar_frases():
    """Genera en segundo plano el audio de las frases fijas para eliminar la latencia."""
    if not EDGE_TTS_DISPONIBLE:
        return
    os.makedirs(RUTA_CACHE_VOZ, exist_ok=True)
    for frase in FRASES_FRECUENTES:
        ruta = _ruta_cache_voz(frase)
        if not os.path.exists(ruta):
            try:
                _generar_audio(frase, ruta)
            except Exception:
                return  # sin internet; se generarán cuando haga falta

def hablar_local(texto):
    """Voz local (pyttsx3). Se habla frase a frase para poder cortarla con la tecla PTT."""
    global motor_voz
    tecla = AJUSTES.get("tecla_ptt", "f4")
    frases = [f for f in re.split(r'(?<=[.!?;])\s+', texto) if f.strip()] or [texto]
    try:
        for i, frase in enumerate(frases):
            if i > 0:
                try:
                    if keyboard.is_pressed(tecla):
                        VOZ_DESCARTAR_HASTA[0] = time.time() + 1.5
                        print("[Voz interrumpida por el comandante]")
                        return
                except Exception:
                    pass
            motor_voz.say(frase)
            motor_voz.runAndWait()
    except Exception as e:
        log_error("Fallo del motor de voz local, reiniciándolo", e)
        try:
            motor_voz = crear_motor_voz()
            motor_voz.say(texto)
            motor_voz.runAndWait()
        except Exception as e2:
            log_error("El motor de voz local no responde", e2)

def hablar(texto):
    with voz_lock:
        if time.time() < VOZ_DESCARTAR_HASTA[0]:
            print(f"[Voz descartada tras el corte]: {texto}")
            return
        estado_nave["hablando"] = True
        print(f"Ordenador: {texto}")
        if EDGE_TTS_DISPONIBLE:
            try:
                hablar_edge_tts(texto)
            except Exception as e:
                log_error("Edge TTS no disponible (¿sin conexión?), usando voz local", e)
                hablar_local(texto)
        else:
            hablar_local(texto)
        estado_nave["hablando"] = False

# --- RECONOCIMIENTO OFFLINE OPCIONAL (Vosk) ---
# Para activarlo: pip install vosk, descarga el modelo español pequeño de
# https://alphacephei.com/vosk/models (vosk-model-small-es-0.42) y descomprímelo
# en una carpeta llamada "modelo_vosk" junto a este script.
VOSK_MODEL = None
try:
    from vosk import Model as VoskModel, KaldiRecognizer
    ruta_modelo = os.path.join(os.path.dirname(__file__), 'modelo_vosk')
    if os.path.isdir(ruta_modelo):
        VOSK_MODEL = VoskModel(ruta_modelo)
        print("Reconocimiento de voz OFFLINE disponible (Vosk).")
except ImportError:
    pass
except Exception as e:
    log_error("No se pudo cargar el modelo Vosk", e)

def reconocer_offline(audio):
    try:
        rec = KaldiRecognizer(VOSK_MODEL, 16000)
        rec.AcceptWaveform(audio.get_raw_data(convert_rate=16000, convert_width=2))
        resultado = json.loads(rec.FinalResult())
        return resultado.get("text", "").lower()
    except Exception as e:
        log_error("Fallo en reconocimiento offline", e)
        return ""

# --- RECONOCIMIENTO LOCAL OPCIONAL (Whisper) ---
# Mucho más preciso que Vosk en español y funciona sin internet. Para activarlo:
# pip install faster-whisper, y en el panel CONFIG elige "whisper" como motor de voz.
# La primera vez descarga el modelo (~500 MB con "small"); después todo es local.
WHISPER_MODEL = None       # se carga perezosamente la primera vez que se usa
WHISPER_DISPONIBLE = False
try:
    from faster_whisper import WhisperModel as _WhisperModel
    WHISPER_DISPONIBLE = True
except ImportError:
    pass

def _cargar_whisper():
    """Carga el modelo Whisper una sola vez (tarda unos segundos la primera vez)."""
    global WHISPER_MODEL
    if WHISPER_MODEL is None and WHISPER_DISPONIBLE:
        tamano = AJUSTES.get("whisper_modelo", "small")
        print(f"[Cargando modelo Whisper '{tamano}'... (solo la primera vez)]")
        WHISPER_MODEL = _WhisperModel(tamano, device="cpu", compute_type="int8")
        print("[Whisper listo]")
    return WHISPER_MODEL

def reconocer_whisper(audio):
    """Transcribe el audio con Whisper local. Devuelve texto en minúsculas o ''."""
    try:
        modelo = _cargar_whisper()
        if modelo is None:
            return ""
        fd, ruta_wav = tempfile.mkstemp(suffix='.wav')
        os.close(fd)
        try:
            with open(ruta_wav, 'wb') as f:
                f.write(audio.get_wav_data(convert_rate=16000, convert_width=2))
            segmentos, _ = modelo.transcribe(ruta_wav, language="es", beam_size=5, vad_filter=True)
            return " ".join(s.text.strip() for s in segmentos).strip().lower()
        finally:
            try:
                os.remove(ruta_wav)
            except OSError:
                pass
    except Exception as e:
        log_error("Fallo en reconocimiento Whisper", e)
        return ""

# --- SERVIDOR WEB LOCAL ---
class MiServidor(BaseHTTPRequestHandler):
    def _responder_json(self, datos):
        self.send_response(200)
        self.send_header('Content-type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(json.dumps(datos).encode('utf-8'))

    def do_GET(self):
        if self.path == '/datos':
            self._responder_json(estado_nave)
        elif self.path == '/config':
            self._responder_json(ACCIONES_JUEGO)
        elif self.path == '/ajustes':
            publicos = {k: v for k, v in AJUSTES.items() if k not in ('api_key_claude', 'api_key_groq')}
            publicos['api_key_claude_configurada'] = bool(AJUSTES.get('api_key_claude') or os.getenv('ANTHROPIC_API_KEY'))
            publicos['api_key_groq_configurada'] = bool(AJUSTES.get('api_key_groq'))
            self._responder_json(publicos)
        elif self.path == '/ingenieros':
            self._responder_json(INFORME_INGENIEROS)
        elif self.path == '/ingenieros_odyssey':
            self._responder_json(INFORME_INGENIEROS_ODYSSEY)
        elif self.path == '/diario':
            self._responder_json(DIARIO)
        elif self.path == '/reportes':
            self._responder_json({"feedback": cargar_feedback(), "errores": leer_log_errores()})
        elif self.path == '/':
            ruta_html = os.path.join(os.path.dirname(__file__), 'panel.html')
            if os.path.exists(ruta_html):
                self.send_response(200)
                self.send_header('Content-type', 'text/html')
                self.end_headers()
                with open(ruta_html, 'rb') as f:
                    self.wfile.write(f.read())
            else:
                self.send_error(404, "panel.html no encontrado")
        else:
            self.send_error(404)

    def do_POST(self):
        global ACCIONES_JUEGO, cliente_ia
        # Reportes (sugerencias/bugs): permitido también desde el móvil de tu red.
        # Solo añade a un archivo local, con tope, así que el riesgo es mínimo.
        if self.path == '/feedback':
            try:
                content_length = min(int(self.headers.get('Content-Length', 0)), 20000)
                datos = json.loads(self.rfile.read(content_length).decode('utf-8'))
                texto = (datos.get("texto") or "").strip()[:2000]
                if not texto:
                    self.send_error(400, "Reporte vacio")
                    return
                lista = cargar_feedback()
                lista.insert(0, {"tipo": datos.get("tipo", "sugerencia"), "texto": texto,
                                 "fecha": datetime.now().strftime("%d/%m/%Y %H:%M")})
                del lista[200:]  # tope de reportes guardados
                guardar_feedback(lista)
                self._responder_json({"status": "ok"})
            except Exception as e:
                log_error("Error guardando reporte", e)
                self.send_error(400, "JSON inválido")
            return
        # Los cambios de configuración (incluidas claves API) solo se aceptan desde este PC:
        # el panel es visible desde el móvil, pero nadie de la red puede reescribir ajustes.
        if self.client_address[0] not in ('127.0.0.1', '::1'):
            self.send_error(403, "La configuracion solo puede cambiarse desde el propio PC")
            return
        if self.path == '/guardar_config':
            try:
                content_length = int(self.headers['Content-Length'])
                post_data = self.rfile.read(content_length)
                nueva_config = json.loads(post_data.decode('utf-8'))
                with open(RUTA_CONFIG, 'w', encoding='utf-8') as f:
                    json.dump(nueva_config, f, ensure_ascii=False, indent=4)
                ACCIONES_JUEGO = nueva_config
                self._responder_json({"status": "ok"})
            except Exception as e:
                log_error("Error guardando configuración", e)
                self.send_error(400, "JSON inválido")
        elif self.path == '/guardar_ajustes':
            try:
                content_length = int(self.headers['Content-Length'])
                post_data = self.rfile.read(content_length)
                nuevos = json.loads(post_data.decode('utf-8'))
                for clave in AJUSTES_POR_DEFECTO:
                    # vacío = "sin cambios", salvo en palabra_activacion (vacío = desactivarla)
                    if clave in nuevos and (nuevos[clave] != "" or clave == "palabra_activacion"):
                        AJUSTES[clave] = nuevos[clave]
                guardar_ajustes(AJUSTES)
                cliente_ia = None  # forzar re-inicialización por si cambió la clave
                self._responder_json({"status": "ok"})
            except Exception as e:
                log_error("Error guardando ajustes", e)
                self.send_error(400, "JSON inválido")
        else:
            self.send_error(404)

    def log_message(self, format, *args):
        return

def iniciar_servidor():
    # 0.0.0.0 permite abrir el panel desde el móvil u otro PC de tu red local
    server = ThreadingHTTPServer(('0.0.0.0', 5000), MiServidor)
    print("Panel visual disponible en: http://localhost:5000")
    print(f"Desde el móvil (misma WiFi): http://{obtener_ip_local()}:5000")
    server.serve_forever()

# --- APIS ONLINE: EDSM Y SPANSH ---
def consultar_edsm(nombre_sistema):
    """Información online del sistema (población, economía, alianza). Devuelve None si no hay red."""
    if nombre_sistema in cache_edsm:
        return cache_edsm[nombre_sistema]
    try:
        r = requests.get(URL_EDSM_SISTEMA, params={"systemName": nombre_sistema, "showInformation": 1},
                         headers=HEADERS_HTTP, timeout=6)
        if r.status_code != 200 or not r.text or r.text == '[]':
            return None
        info = r.json().get("information", {})
        if not info:
            return None
        partes = []
        if info.get("allegiance"): partes.append(f"Alianza: {info['allegiance']}")
        if info.get("government"): partes.append(f"Gobierno: {info['government']}")
        if info.get("economy"):
            eco = info["economy"]
            if info.get("secondEconomy"): eco += f" y {info['secondEconomy']}"
            partes.append(f"Economía: {eco}")
        if info.get("population"): partes.append(f"Población: {info['population'] / 1000000:.1f} millones")
        texto = ". ".join(partes) + "." if partes else None
        cache_edsm[nombre_sistema] = texto
        return texto
    except Exception as e:
        log_error(f"EDSM no disponible para {nombre_sistema}", e)
        return None

# Tipos de estación "de verdad" (excluye portanaves de jugadores, que suelen tener acceso restringido)
TIPOS_ESTACION_NORMALES = ["Coriolis Starport", "Orbis Starport", "Ocellus Starport", "Outpost",
                           "Planetary Outpost", "Planetary Port", "Mega ship", "Settlement", "Asteroid base"]

def _buscar_estaciones_spansh(filtros, sistema_referencia, cantidad=10):
    filtros = dict(filtros)
    filtros["type"] = {"value": TIPOS_ESTACION_NORMALES}
    body = {"filters": filtros, "sort": [{"distance": {"direction": "asc"}}],
            "size": cantidad, "page": 0, "reference_system": sistema_referencia}
    r = requests.post(URL_SPANSH_ESTACIONES, json=body, headers=HEADERS_HTTP, timeout=12)
    r.raise_for_status()
    return r.json().get("results", [])

def buscar_comerciante_cercano(categoria, sistema_referencia):
    """Comerciante de materiales más cercano vía Spansh. Devuelve dict o None."""
    tipo_spansh = CATEGORIA_SPANSH.get(categoria)
    if not tipo_spansh:
        return None
    try:
        resultados = _buscar_estaciones_spansh({"material_trader": {"value": [tipo_spansh]}}, sistema_referencia, 5)
        for r in resultados:
            if r.get("type") != "Drake-Class Carrier":
                return {"item": NOMBRE_COMERCIANTE.get(categoria, "Comerciante"),
                        "sistema": r.get("system_name"), "estacion": r.get("name"),
                        "saltos": f"{r.get('distance', 0):.1f} años luz"}
        return None
    except Exception as e:
        log_error("Spansh no disponible (comerciantes)", e)
        return None

def buscar_mercancia_cercana(nombre_ingles, sistema_referencia):
    """Estación más cercana que VENDE la mercancía, vía Spansh. Ignora portanaves. Devuelve dict o None."""
    try:
        filtros = {"market": [{"name": nombre_ingles, "supply": {"value": [1, 1000000000], "comparison": "<=>"}}]}
        resultados = _buscar_estaciones_spansh(filtros, sistema_referencia, 10)
        for r in resultados:
            if r.get("type") != "Drake-Class Carrier":
                return {"sistema": r.get("system_name"), "estacion": r.get("name"),
                        "saltos": f"{r.get('distance', 0):.1f} años luz"}
        return None
    except Exception as e:
        log_error(f"Spansh no disponible (mercancía {nombre_ingles})", e)
        return None

def buscar_venta_cercana(nombre_ingles, sistema_referencia):
    """Estación más cercana que COMPRA la mercancía (demanda > 0), vía Spansh. Devuelve dict o None."""
    try:
        filtros = {"market": [{"name": nombre_ingles, "demand": {"value": [1, 1000000000], "comparison": "<=>"}}]}
        resultados = _buscar_estaciones_spansh(filtros, sistema_referencia, 10)
        for r in resultados:
            if r.get("type") != "Drake-Class Carrier":
                return {"sistema": r.get("system_name"), "estacion": r.get("name"),
                        "saltos": f"{r.get('distance', 0):.1f} años luz"}
        return None
    except Exception as e:
        log_error(f"Spansh no disponible (venta de {nombre_ingles})", e)
        return None

# --- VENTA DEL CARGAMENTO COMPLETO ---
# Nombres internos del journal -> (nombre en Spansh, nombre hablable en español).
# Cubre minería y comercio común; lo que no esté aquí se avisa pero no se incluye.
INTERNO_A_SPANSH = {
    "platinum": ("Platinum", "platino"), "painite": ("Painite", "painita"),
    "osmium": ("Osmium", "osmio"), "gold": ("Gold", "oro"), "silver": ("Silver", "plata"),
    "palladium": ("Palladium", "paladio"), "alexandrite": ("Alexandrite", "alexandrita"),
    "opal": ("Void Opals", "ópalos del vacío"), "tritium": ("Tritium", "tritio"),
    "lowtemperaturediamond": ("Low Temperature Diamonds", "diamantes de baja temperatura"),
    "bromellite": ("Bromellite", "bromelita"), "monazite": ("Monazite", "monacita"),
    "musgravite": ("Musgravite", "musgravita"), "benitoite": ("Benitoite", "benitoíta"),
    "grandidierite": ("Grandidierite", "grandidierita"), "serendibite": ("Serendibite", "serendibita"),
    "rhodplumsite": ("Rhodplumsite", "rodplumsita"), "bauxite": ("Bauxite", "bauxita"),
    "indite": ("Indite", "indita"), "bertrandite": ("Bertrandite", "bertrandita"),
    "beryllium": ("Beryllium", "berilio"), "samarium": ("Samarium", "samario"),
    "praseodymium": ("Praseodymium", "praseodimio"), "uranium": ("Uranium", "uranio"),
    "copper": ("Copper", "cobre"), "aluminium": ("Aluminium", "aluminio"),
    "titanium": ("Titanium", "titanio"), "lithium": ("Lithium", "litio"),
    "lead": ("Lead", "plomo"), "gallite": ("Gallite", "galita"), "coltan": ("Coltan", "coltán"),
    "gallium": ("Gallium", "galio"), "indium": ("Indium", "indio"), "cobalt": ("Cobalt", "cobalto"),
    "rutile": ("Rutile", "rutilo"), "water": ("Water", "agua"), "fish": ("Fish", "pescado"),
    "tea": ("Tea", "té"), "coffee": ("Coffee", "café"), "beer": ("Beer", "cerveza"),
    "wine": ("Wine", "vino"), "tobacco": ("Tobacco", "tabaco"),
    "explosives": ("Explosives", "explosivos"), "hydrogenfuel": ("Hydrogen Fuel", "combustible de hidrógeno"),
    "biowaste": ("Biowaste", "biorresiduos"),
}
CARGA_NO_VENDIBLE = {"drones"}  # los drones (limpets) se venden en cualquier lanzadera, no cuentan

def leer_cargo_completo():
    """Inventario de bodega con nombres. Lee Cargo.json (en vivo); si no existe, el último
    evento Cargo del journal. Devuelve lista de dicts {interno, nombre, cantidad}."""
    datos = None
    try:
        with open(os.path.join(RUTA_JOURNAL_DIR, 'Cargo.json'), 'r', encoding='utf-8') as f:
            contenido = f.read().strip()
        if contenido:
            datos = json.loads(contenido)
    except Exception:
        datos = None
    if not datos or not datos.get("Inventory"):
        datos = buscar_ultimo_evento(["Cargo"]) or {}
    inventario = []
    for item in datos.get("Inventory", []):
        interno = (item.get("Name") or "").lower()
        cantidad = item.get("Count", 0)
        if interno and cantidad > 0:
            inventario.append({"interno": interno,
                               "nombre": item.get("Name_Localised") or interno.capitalize(),
                               "cantidad": cantidad})
    return inventario

def vender_carga_completa(sistema_referencia):
    """Busca la estación más cercana que compre TODO el cargamento de golpe (con demanda
    suficiente de cada mercancía). Si no existe, recurre a la mercancía más voluminosa.
    Devuelve (texto_hablable, destino_para_el_panel_o_None)."""
    carga = [c for c in leer_cargo_completo() if c["interno"] not in CARGA_NO_VENDIBLE]
    if not carga:
        return "La bodega está vacía, comandante. No hay nada que vender.", None
    conocidas = [c for c in carga if c["interno"] in INTERNO_A_SPANSH]
    desconocidas = [c for c in carga if c["interno"] not in INTERNO_A_SPANSH]
    if not conocidas:
        nombres = ", ".join(d["nombre"] for d in desconocidas[:5])
        return f"No reconozco las mercancías de la bodega ({nombres}). Pruebe a venderlas una a una.", None
    aviso_desconocidas = ""
    if desconocidas:
        aviso_desconocidas = " Ojo: llevo mercancías que no he incluido en la búsqueda: " + ", ".join(d["nombre"] for d in desconocidas[:5]) + "."
    filtros_market = [{"name": INTERNO_A_SPANSH[c["interno"]][0],
                       "demand": {"value": [c["cantidad"], 1000000000], "comparison": "<=>"}}
                      for c in conocidas]
    try:
        resultados = _buscar_estaciones_spansh({"market": filtros_market}, sistema_referencia, 10)
        for r in resultados:
            if r.get("type") != "Drake-Class Carrier":
                lista = ", ".join(f"{c['cantidad']} de {INTERNO_A_SPANSH[c['interno']][1]}" for c in conocidas[:6])
                texto = (f"Lleva {lista}. La estación más cercana que compra todo el cargamento es "
                         f"{r.get('name')}, sistema {r.get('system_name')}, a {r.get('distance', 0):.1f} años luz."
                         + aviso_desconocidas)
                destino = {"item": "Vender cargamento completo", "sistema": r.get("system_name"),
                           "estacion": r.get("name"), "saltos": f"{r.get('distance', 0):.1f} años luz"}
                return texto, destino
    except Exception as e:
        log_error("Spansh no disponible (venta de carga completa)", e)
        return "No he podido consultar la red de mercados. Inténtelo de nuevo en un momento.", None
    # Sin estación única: al menos resolver la mercancía de más volumen
    principal = max(conocidas, key=lambda c: c["cantidad"])
    nombre_es = INTERNO_A_SPANSH[principal["interno"]][1]
    destino_venta = buscar_venta_cercana(INTERNO_A_SPANSH[principal["interno"]][0], sistema_referencia)
    if destino_venta:
        texto = (f"Ninguna estación cercana compra el cargamento entero de una vez. Para lo más voluminoso, "
                 f"{principal['cantidad']} toneladas de {nombre_es}, la más cercana es {destino_venta['estacion']}, "
                 f"sistema {destino_venta['sistema']}, a {destino_venta['saltos']}. Venda el resto por separado."
                 + aviso_desconocidas)
        destino = dict(destino_venta, item=f"Vender: {nombre_es}")
        return texto, destino
    return "No he encontrado demanda cercana para el cargamento. Pruebe desde un sistema más poblado.", None

# --- PLANIFICADOR DE RUTAS COMERCIALES (Spansh, asíncrono como el plotter) ---
def planificar_ruta_comercial(sistema, estacion, capital, bodega, rango_salto):
    """Pide a Spansh un bucle de comercio rentable desde la estación actual.
    Devuelve la lista de tramos del resultado, o None si falla."""
    try:
        params = {"system": sistema, "station": estacion,
                  "starting_capital": max(int(capital), 100000),
                  "max_cargo": max(int(bodega), 4),
                  "max_hop_distance": round(max(rango_salto, 10), 2),
                  "max_hops": 4, "max_system_distance": 800,
                  "max_price_age": 7 * 24 * 3600,  # mercados actualizados esta semana
                  "unique": False, "permit": False, "requires_large_pad": False,
                  "allow_prohibited": False, "allow_planetary": True}
        r = requests.post(URL_SPANSH_RUTA_COMERCIO, params=params, headers=HEADERS_HTTP, timeout=15)
        if r.status_code != 200:
            log_error(f"Planner comercial Spansh respondió {r.status_code}", Exception(r.text[:300]))
            return None
        job = r.json().get("job")
        if not job:
            return None
        for _ in range(20):
            time.sleep(1.5)
            rr = requests.get(URL_SPANSH_RESULTADO + job, headers=HEADERS_HTTP, timeout=15)
            if rr.status_code != 200:
                continue
            datos = rr.json()
            if datos.get("status") == "queued":
                continue
            resultado = datos.get("result")
            if resultado:
                return resultado
        return None
    except Exception as e:
        log_error("Spansh no disponible (ruta comercial)", e)
        return None

def describir_ruta_comercial(tramos):
    """Convierte el resultado del planner comercial en texto hablable y texto para el panel.
    Devuelve (texto_voz, texto_panel, primer_destino_o_None). Tolerante con el formato."""
    if not isinstance(tramos, list) or not tramos:
        return None, None, None
    lineas_panel, beneficio_total = [], 0
    primer_destino = None
    for i, t in enumerate(tramos, 1):
        if not isinstance(t, dict):
            continue
        origen = t.get("source") or {}
        destino = t.get("destination") or {}
        if not origen.get("system") and not destino.get("system"):
            continue  # tramo sin datos útiles (formato inesperado de la API)
        mercancias = t.get("commodities") or []
        nombres = ", ".join(m.get("name", "?") for m in mercancias[:3] if isinstance(m, dict))
        beneficio = t.get("total_profit") or sum(m.get("total_profit", 0) for m in mercancias if isinstance(m, dict))
        beneficio_total += beneficio or 0
        lineas_panel.append(f"{i}. {origen.get('station', '?')} ({origen.get('system', '?')}) → "
                            f"{destino.get('station', '?')} ({destino.get('system', '?')}): "
                            f"{nombres} · +{(beneficio or 0):,.0f} cr".replace(",", "."))
        if primer_destino is None and destino.get("system"):
            compra = nombres if nombres else "mercancías"
            primer_destino = {"item": f"Ruta comercial: comprar {compra}",
                              "sistema": destino.get("system"), "estacion": destino.get("station", ""),
                              "saltos": "ver panel"}
    if not lineas_panel:
        return None, None, None
    primero = tramos[0] if isinstance(tramos[0], dict) else {}
    mercancias1 = primero.get("commodities") or []
    compra1 = ", ".join(m.get("name", "?") for m in mercancias1[:2] if isinstance(m, dict))
    dest1 = (primero.get("destination") or {})
    texto_voz = (f"Ruta comercial calculada, {len(lineas_panel)} tramos, beneficio estimado "
                 f"{beneficio_total / 1000000:.1f} millones. Primer tramo: compre {compra1 or 'la carga indicada'} "
                 f"aquí y venda en {dest1.get('station', 'la estación indicada')}, sistema {dest1.get('system', '?')}. "
                 f"Detalles en el panel.")
    return texto_voz, "\n".join(lineas_panel), primer_destino

# --- BÚSQUEDA DE MÓDULOS (outfitting) ---
# Nombre hablado en español -> nombre del módulo en Spansh (inglés).
DB_MODULOS = {
    "fsd": "Frame Shift Drive", "motor de salto": "Frame Shift Drive", "frame shift": "Frame Shift Drive",
    "motor de distorsión": "Frame Shift Drive", "hiperimpulsor": "Frame Shift Drive",
    "planta de energía": "Power Plant", "planta energética": "Power Plant", "reactor": "Power Plant",
    "propulsores": "Thrusters", "impulsores": "Thrusters",
    "generador de escudo": "Shield Generator", "escudo": "Shield Generator",
    "distribuidor": "Power Distributor", "distribuidor de energía": "Power Distributor",
    "sensores": "Sensors", "depósito de combustible": "Fuel Tank",
    "recogedor de combustible": "Fuel Scoop", "recolector de combustible": "Fuel Scoop", "fuel scoop": "Fuel Scoop",
    "refinería": "Refinery", "refineria": "Refinery",
    "bodega de carga": "Cargo Rack", "rack de carga": "Cargo Rack",
    "controlador de prospección": "Prospector Limpet Controller", "dron de prospección": "Prospector Limpet Controller",
    "controlador de recolección": "Collector Limpet Controller", "dron de recolección": "Collector Limpet Controller",
    "escáner de superficie": "Detailed Surface Scanner", "escáner detallado": "Detailed Surface Scanner",
    "intérprete de vehículos": "Planetary Vehicle Hangar", "hangar de vehículos": "Planetary Vehicle Hangar",
    "célula de escudo": "Shield Cell Bank", "banco de células": "Shield Cell Bank",
    "refuerzo de casco": "Hull Reinforcement Package", "refuerzo de escudo": "Shield Booster",
    "potenciador de escudo": "Shield Booster",
    "unidad de transferencia": "Fuel Transfer Limpet Controller",
    "interdictor": "Frame Shift Drive Interdictor", "escáner de estela": "Frame Shift Wake Scanner",
    "escáner de cazarrecompensas": "Kill Warrant Scanner", "escáner de manifiesto": "Manifest Scanner",
    "cabina de pasajeros": "Economy Class Passenger Cabin",
    "potenciador guardián": "Guardian FSD Booster", "potenciador de fsd": "Guardian FSD Booster",
}
LETRAS_MODULO = {"a": "A", "be": "B", "b": "B", "ce": "C", "c": "C", "de": "D", "d": "D", "e": "E"}

def detectar_modulo(comando):
    """Si el comando menciona un módulo conocido devuelve (nombre_dicho, nombre_en, clase, letra).
    Clase y letra pueden ser None si no se dijeron."""
    encontrado = None
    for clave in sorted(DB_MODULOS, key=len, reverse=True):  # primero los nombres largos
        if clave in comando:
            encontrado = (clave, DB_MODULOS[clave])
            break
    if not encontrado:
        return None
    clase = None
    m = re.search(r"(?:clase|tamaño|tamano)\s+(\d)", comando)
    if m:
        clase = m.group(1)
    else:
        m = re.search(r"\b([1-8])\s*([a-e])\b", comando)  # "5a", "5 a"
        if m:
            clase, letra = m.group(1), m.group(2).upper()
            return encontrado[0], encontrado[1], clase, letra
    letra = None
    m = re.search(r"(?:grado|calidad|letra)\s+(\w+)", comando)
    if m and m.group(1) in LETRAS_MODULO:
        letra = LETRAS_MODULO[m.group(1)]
    return encontrado[0], encontrado[1], clase, letra

def buscar_modulo_cercano(nombre_en, clase, letra, sistema_referencia):
    """Estación más cercana que vende el módulo (opcionalmente clase/calidad concretas)."""
    try:
        filtro_modulo = {"name": [nombre_en]}
        if clase:
            filtro_modulo["class"] = [str(clase)]
        if letra:
            filtro_modulo["rating"] = [letra]
        resultados = _buscar_estaciones_spansh({"modules": [filtro_modulo]}, sistema_referencia, 10)
        for r in resultados:
            if r.get("type") != "Drake-Class Carrier":
                return {"sistema": r.get("system_name"), "estacion": r.get("name"),
                        "saltos": f"{r.get('distance', 0):.1f} años luz"}
        return None
    except Exception as e:
        log_error(f"Spansh no disponible (módulo {nombre_en})", e)
        return None

def buscar_factores_cercanos(sistema_referencia):
    """Estación más cercana con Factores Interestelares (pagar multas de cualquier facción)."""
    try:
        filtros = {"services": {"value": ["Interstellar Factors Contact"]}}
        resultados = _buscar_estaciones_spansh(filtros, sistema_referencia, 5)
        for r in resultados:
            if r.get("type") != "Drake-Class Carrier":
                return {"item": "Factores Interestelares (pagar multas)",
                        "sistema": r.get("system_name"), "estacion": r.get("name"),
                        "saltos": f"{r.get('distance', 0):.1f} años luz"}
        return None
    except Exception as e:
        log_error("Spansh no disponible (Factores Interestelares)", e)
        return None

def sistema_referencia_actual():
    sis = estado_nave.get("sistema", "")
    return sis if sis and sis not in ("Esperando...", "Desconocido") else None

# --- PLOTTER DE NEUTRONES (autopista de neutrones vía Spansh; saltos supercargados x4) ---
def trazar_ruta_neutron(origen, destino, rango_salto):
    """Calcula la ruta por estrellas de neutrones entre dos sistemas. El plotter de
    Spansh es asíncrono: se pide el trabajo y se sondea el resultado. Devuelve lista de
    nombres de sistema (waypoints) o None."""
    try:
        params = {"efficiency": 60, "range": round(rango_salto, 2), "from": origen, "to": destino}
        r = requests.post(URL_SPANSH_RUTA_NEUTRON, params=params, headers=HEADERS_HTTP, timeout=15)
        if r.status_code != 200:
            log_error(f"Spansh plotter respondió {r.status_code}", Exception(r.text[:200]))
            return None
        job = r.json().get("job")
        if not job:
            return None
        for _ in range(20):  # hasta ~30 s: rutas largas tardan en calcularse
            time.sleep(1.5)
            rr = requests.get(URL_SPANSH_RESULTADO + job, headers=HEADERS_HTTP, timeout=15)
            if rr.status_code != 200:
                continue
            datos = rr.json()
            if datos.get("status") == "queued":
                continue
            saltos = datos.get("result", {}).get("system_jumps", [])
            if saltos:
                return [s.get("system") for s in saltos if s.get("system")]
        return None
    except Exception as e:
        log_error("Spansh no disponible (plotter de neutrones)", e)
        return None

# --- COORDENADAS Y DISTANCIAS ENTRE SISTEMAS (EDSM) ---
def obtener_coords(nombre_sistema):
    """Coordenadas x,y,z del sistema (EDSM), cacheadas. Devuelve dict o None."""
    if nombre_sistema in cache_coords:
        return cache_coords[nombre_sistema]
    try:
        r = requests.get(URL_EDSM_SISTEMA, params={"systemName": nombre_sistema, "showCoordinates": 1},
                         headers=HEADERS_HTTP, timeout=6)
        if r.status_code != 200 or not r.text or r.text == "[]":
            return None
        coords = r.json().get("coords")
        if coords:
            cache_coords[nombre_sistema] = coords
            return coords
        return None
    except Exception as e:
        log_error(f"EDSM no disponible (coordenadas de {nombre_sistema})", e)
        return None

def distancia_entre(sistema_a, sistema_b):
    """Distancia en años luz entre dos sistemas, o None si falta alguna coordenada."""
    ca, cb = obtener_coords(sistema_a), obtener_coords(sistema_b)
    if not ca or not cb:
        return None
    return ((ca["x"] - cb["x"]) ** 2 + (ca["y"] - cb["y"]) ** 2 + (ca["z"] - cb["z"]) ** 2) ** 0.5

def consultar_peligro(nombre_sistema):
    """Muertes y tráfico de comandantes en el sistema (EDSM). Devuelve texto o None."""
    try:
        r_muertes = requests.get("https://www.edsm.net/api-system-v1/deaths",
                                 params={"systemName": nombre_sistema}, headers=HEADERS_HTTP, timeout=6)
        r_trafico = requests.get("https://www.edsm.net/api-system-v1/traffic",
                                 params={"systemName": nombre_sistema}, headers=HEADERS_HTTP, timeout=6)
        muertes = r_muertes.json().get("deaths", {}) if r_muertes.status_code == 200 and r_muertes.text not in ("", "[]") else {}
        trafico = r_trafico.json().get("traffic", {}) if r_trafico.status_code == 200 and r_trafico.text not in ("", "[]") else {}
        if not muertes and not trafico:
            return None
        m_dia, m_semana = muertes.get("day", 0), muertes.get("week", 0)
        t_dia = trafico.get("day", 0)
        if m_semana == 0:
            valoracion = "Sin muertes registradas esta semana. Parece tranquilo."
        elif m_semana < 5:
            valoracion = "Actividad hostil baja."
        elif m_semana < 20:
            valoracion = "Precaución: actividad hostil moderada."
        else:
            valoracion = "¡Peligro! Alta actividad hostil. Recomiendo entrar en modo Solo o con escudos cargados."
        return (f"En las últimas 24 horas: {t_dia} naves de tráfico y {m_dia} comandantes muertos. "
                f"Muertes esta semana: {m_semana}. {valoracion}")
    except Exception as e:
        log_error(f"EDSM no disponible (peligro de {nombre_sistema})", e)
        return None

# --- IA DE A BORDO (API de Claude) para preguntas libres ---
cliente_ia = None

def obtener_cliente_ia():
    """Inicializa el cliente de Claude una sola vez. Lee la clave de ajustes.json o ANTHROPIC_API_KEY."""
    global cliente_ia
    if cliente_ia is not None:
        return cliente_ia
    try:
        import anthropic
    except ImportError:
        return None
    api_key = AJUSTES.get("api_key_claude") or os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    cliente_ia = anthropic.Anthropic(api_key=api_key)
    return cliente_ia

INSTRUCCIONES_IA = (
    "Eres el ordenador de a bordo de una nave en el videojuego Elite Dangerous. "
    "El comandante te hace preguntas por voz sobre el juego: lore, ingenieros, materiales, "
    "estrategia, naves, exploración. Responde SIEMPRE en español, en 2 a 4 frases cortas "
    "pensadas para ser leídas en voz alta. Sin listas, sin markdown, sin preámbulos. "
    "Si no estás seguro de un dato del juego, dilo brevemente."
)

# Memoria conversacional: últimos intercambios con la IA, para que "¿y dónde los
# consigo?" sepa de qué se estaba hablando. Compartida entre Claude y Groq.
HISTORIAL_IA = []
MAX_HISTORIAL_IA = 8  # 4 intercambios (usuario + asistente)

def _recordar_intercambio(pregunta_usuario, respuesta_ia):
    HISTORIAL_IA.append({"role": "user", "content": pregunta_usuario})
    HISTORIAL_IA.append({"role": "assistant", "content": respuesta_ia})
    del HISTORIAL_IA[:-MAX_HISTORIAL_IA]

def consultar_groq(mensajes):
    """Respaldo gratuito (sin tarjeta) vía Groq — API compatible con OpenAI, sin SDK, solo requests.
    Se activa si el jugador no tiene (o no quiere pagar) una clave de Claude."""
    api_key = AJUSTES.get("api_key_groq", "")
    if not api_key:
        return None
    try:
        r = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": AJUSTES.get("modelo_groq", "llama-3.3-70b-versatile"),
                "max_tokens": 300,
                "messages": [{"role": "system", "content": INSTRUCCIONES_IA}] + mensajes,
            },
            timeout=15,
        )
        if r.status_code != 200:
            log_error(f"Groq respondió {r.status_code}", Exception(r.text[:200]))
            return None
        texto = r.json()["choices"][0]["message"]["content"].strip()
        return texto if texto else None
    except Exception as e:
        log_error("Consulta a Groq fallida", e)
        return None

def consultar_ia(pregunta):
    """Pregunta libre con respaldo en cadena: Claude (si hay clave) -> Groq gratis (si hay clave) -> aviso local.
    Así cualquier jugador puede usar 'consulta [pregunta]' aunque no quiera pagar una API."""
    contexto = f"[Situación actual: sistema {estado_nave.get('sistema')}, nave {estado_nave.get('nave')}] "
    mensajes = HISTORIAL_IA + [{"role": "user", "content": contexto + pregunta}]

    cliente = obtener_cliente_ia()
    if cliente is not None:
        try:
            respuesta = cliente.messages.create(
                model=AJUSTES.get("modelo_ia", "claude-opus-4-8"),
                max_tokens=300,
                system=INSTRUCCIONES_IA,
                messages=mensajes,
            )
            texto = " ".join(b.text for b in respuesta.content if b.type == "text").strip()
            if texto:
                _recordar_intercambio(contexto + pregunta, texto)
                return texto
        except Exception as e:
            log_error("Claude falló, probando respaldo gratuito", e)

    respuesta_groq = consultar_groq(mensajes)
    if respuesta_groq:
        _recordar_intercambio(contexto + pregunta, respuesta_groq)
        return respuesta_groq

    if AJUSTES.get("api_key_claude") or os.getenv("ANTHROPIC_API_KEY") or AJUSTES.get("api_key_groq"):
        return "El enlace con la inteligencia artificial no responde. Compruebe su clave API y su conexión."
    return ("El enlace con la inteligencia artificial no está configurado. Añada una clave API de Claude "
            "o, gratis, de Groq, en el panel de configuración.")

# --- NAVEGACIÓN: NavRoute.json (ruta trazada en el mapa galáctico) ---
ESTRELLAS_REPOSTABLES = ("K", "G", "B", "F", "O", "A", "M")  # clases con fuel scoop

def es_estrella_repostable(clase):
    if not clase:
        return False
    clase = clase.upper()
    if clase.startswith("AEBE"):  # Herbig Ae/Be: no repostable pese a empezar por A
        return False
    return clase[0] in ESTRELLAS_REPOSTABLES

def leer_navroute():
    """Lista de saltos de la ruta trazada, o [] si no hay ruta."""
    ruta = os.path.join(RUTA_JOURNAL_DIR, 'NavRoute.json')
    try:
        with open(ruta, 'r', encoding='utf-8') as f:
            datos = json.load(f)
        return datos.get("Route", [])
    except Exception:
        return []

def info_ruta_navegacion():
    """Resumen hablable de la ruta activa desde la posición actual. Devuelve texto o None."""
    ruta = leer_navroute()
    if len(ruta) < 2:
        return None
    sistema_actual = estado_nave.get("sistema", "")
    destino = ruta[-1].get("StarSystem", "destino desconocido")
    indice = next((i for i, salto in enumerate(ruta) if salto.get("StarSystem") == sistema_actual), None)
    if indice is None:
        return f"Ruta trazada hacia {destino}, {len(ruta) - 1} saltos en total."
    restantes = len(ruta) - 1 - indice
    if restantes <= 0:
        return f"Hemos llegado al destino de la ruta: {destino}."
    texto = f"Quedan {restantes} salto{'s' if restantes != 1 else ''} hasta {destino}."
    siguiente = ruta[indice + 1]
    clase = siguiente.get("StarClass", "")
    if clase:
        repostable = "repostable" if es_estrella_repostable(clase) else "NO repostable"
        texto += f" Siguiente: {siguiente.get('StarSystem')}, estrella clase {clase}, {repostable}."
    return texto

# --- MISIONES ACTIVAS (journal) ---
def _parsear_fecha_journal(texto):
    """Fecha ISO del journal (UTC, '2026-07-04T22:00:00Z') a datetime, o None."""
    try:
        return datetime.strptime(texto, "%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        return None

def obtener_misiones():
    """Misiones activas leyendo el journal completo de la sesión. Devuelve lista de dicts
    con id, nombre, destino, recompensa y expira (datetime UTC o None)."""
    archivo = journal_mas_reciente()
    if not archivo:
        return []
    activas = {}
    with open(archivo, 'r', encoding='utf-8', errors='ignore') as f:
        for linea in f:
            try:
                evento = json.loads(linea)
            except json.JSONDecodeError:
                continue
            tipo = evento.get("event")
            if tipo == "Missions":
                # Estado al iniciar sesión: misiones aceptadas en sesiones anteriores.
                # "Expires" son los segundos que le quedan a la misión en ese momento.
                base = _parsear_fecha_journal(evento.get("timestamp", ""))
                for m in evento.get("Active", []):
                    mid = m.get("MissionID")
                    if mid is not None and mid not in activas:
                        nombre = m.get("Name", "").replace("Mission_", "").replace("_", " ")
                        expira = None
                        if base and m.get("Expires", 0) > 0:
                            expira = base + timedelta(seconds=m["Expires"])
                        activas[mid] = {"id": mid, "nombre": nombre, "destino": "", "recompensa": 0, "expira": expira}
            elif tipo == "MissionAccepted":
                mid = evento.get("MissionID")
                if mid is not None:
                    activas[mid] = {
                        "id": mid,
                        "nombre": evento.get("LocalisedName", evento.get("Name", "Misión")),
                        "destino": evento.get("DestinationSystem", ""),
                        "recompensa": evento.get("Reward", 0),
                        "expira": _parsear_fecha_journal(evento.get("Expiry", "")),
                    }
            elif tipo in ("MissionCompleted", "MissionAbandoned", "MissionFailed"):
                activas.pop(evento.get("MissionID"), None)
    return list(activas.values())

# --- CONTEO VIVO DE MATERIALES (para avisar cuando uno llega al tope al farmear) ---
def inicializar_conteo_materiales():
    """Rellena conteo_materiales con la última foto de inventario del journal (event Materials)."""
    evento = buscar_ultimo_evento(["Materials"])
    if not evento:
        return
    conteo_materiales.clear()
    for cat in ("Raw", "Manufactured", "Encoded"):
        for item in evento.get(cat, []):
            conteo_materiales[item.get("Name", "").lower()] = item.get("Count", 0)

def cap_material(clave):
    """Tope del material según su grado (o None si no está en la base de datos)."""
    datos = MATERIALES_DATOS.get(clave)
    if not datos:
        return None
    return CAPS_MATERIAL_POR_GRADO.get(datos.get("grado"))

def leer_mercado_local():
    """Precios reales de la estación acoplada (Market.json). Devuelve lista de items o []."""
    ruta = os.path.join(RUTA_JOURNAL_DIR, 'Market.json')
    try:
        with open(ruta, 'r', encoding='utf-8') as f:
            contenido = f.read()
        if not contenido.strip():
            return []
        return json.loads(contenido).get("Items", [])
    except Exception:
        return []

def buscar_precio_mercado(comando):
    """Busca en Market.json una mercancía citada en el comando. Devuelve texto hablable o None."""
    items = leer_mercado_local()
    if not items:
        return None
    encontrado = buscar_mercancia(comando)  # (nombre_dicho, nombre_en) si es una mercancía conocida
    objetivo_en = encontrado[1].lower() if encontrado else None
    palabras = set(comando.split())
    for item in items:
        nombre_local = (item.get("Name_Localised") or "").lower()
        nombre_en = (item.get("Name") or "").lower()
        coincide = (objetivo_en and objetivo_en in nombre_en) or \
                   (nombre_local and (nombre_local in comando or nombre_local in palabras))
        if coincide:
            nombre = item.get("Name_Localised") or (encontrado[0] if encontrado else item.get("Name", "mercancía"))
            venta, compra = item.get("SellPrice", 0), item.get("BuyPrice", 0)
            demanda, stock = item.get("Demand", 0), item.get("Stock", 0)
            if stock > 0 and compra > 0:
                return f"{nombre}: se compra aquí a {compra:,} créditos la tonelada. Stock disponible: {stock}."
            if venta > 0:
                return f"{nombre}: la estación lo paga a {venta:,} créditos la tonelada. Demanda: {demanda}."
            return f"{nombre} figura en el mercado, pero sin precio de venta relevante."
    return None

# --- RESUMEN DE SESIÓN (se verbaliza al decir "apagar") ---
def estadisticas_sesion():
    """Cifras de la sesión actual leyendo el journal completo. Devuelve dict (todo a cero si no hay journal)."""
    s = {"saltos": 0, "distancia": 0.0, "recompensas_caza": 0, "misiones": 0,
         "creditos_misiones": 0, "exploracion": 0, "bonos_cobrados": 0, "exobiologia": 0}
    archivo = journal_mas_reciente()
    if not archivo:
        return s
    with open(archivo, 'r', encoding='utf-8', errors='ignore') as f:
        for linea in f:
            try:
                evento = json.loads(linea)
            except json.JSONDecodeError:
                continue
            tipo = evento.get("event")
            if tipo == "FSDJump":
                s["saltos"] += 1
                s["distancia"] += evento.get("JumpDist", 0)
            elif tipo == "Bounty":
                s["recompensas_caza"] += evento.get("TotalReward", 0)
            elif tipo == "MissionCompleted":
                s["misiones"] += 1
                s["creditos_misiones"] += evento.get("Reward", 0)
            elif tipo in ("SellExplorationData", "MultiSellExplorationData"):
                s["exploracion"] += evento.get("TotalEarnings", 0)
            elif tipo == "RedeemVoucher":
                s["bonos_cobrados"] += evento.get("Amount", 0)
            elif tipo == "SellOrganicData":
                for bio in evento.get("BioData", []):
                    s["exobiologia"] += bio.get("Value", 0) + bio.get("Bonus", 0)
    return s

def _frases_stats(s):
    """Convierte un dict de estadísticas en frases hablables (lista, puede ir vacía)."""
    partes = []
    if s["saltos"]:
        partes.append(f"{s['saltos']} salto{'s' if s['saltos'] != 1 else ''}, {s['distancia']:.0f} años luz recorridos")
    if s["misiones"]:
        partes.append(f"{s['misiones']} misiones completadas por {s['creditos_misiones'] / 1000000:.1f} millones")
    if s["recompensas_caza"]:
        partes.append(f"recompensas de caza: {s['recompensas_caza'] / 1000000:.1f} millones")
    if s["bonos_cobrados"]:
        partes.append(f"bonos cobrados: {s['bonos_cobrados'] / 1000000:.1f} millones")
    if s["exploracion"]:
        partes.append(f"datos de exploración vendidos por {s['exploracion'] / 1000000:.1f} millones")
    if s["exobiologia"]:
        partes.append(f"exobiología vendida por {s['exobiologia'] / 1000000:.1f} millones")
    return partes

def resumen_sesion():
    """Texto hablable del resumen de la sesión actual, o None si no hubo actividad."""
    partes = _frases_stats(estadisticas_sesion())
    if not partes:
        return None
    return "Resumen de la sesión: " + ". ".join(partes) + "."

# --- DIARIO DEL COMANDANTE (persistente entre reinicios) ---
RUTA_DIARIO = os.path.join(os.path.dirname(__file__), 'diario.json')

def cargar_diario():
    if os.path.exists(RUTA_DIARIO):
        try:
            with open(RUTA_DIARIO, 'r', encoding='utf-8') as f:
                d = json.load(f)
                d.setdefault("descubrimientos", [])
                d.setdefault("sesiones", [])
                return d
        except Exception as e:
            log_error("diario.json ilegible", e)
    return {"descubrimientos": [], "sesiones": []}

DIARIO = cargar_diario()

def guardar_diario():
    try:
        with open(RUTA_DIARIO, 'w', encoding='utf-8') as f:
            json.dump(DIARIO, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log_error("No se pudo guardar el diario", e)

def registrar_descubrimiento(entrada):
    """Añade un hallazgo al panel Y al diario persistente (sin duplicar por cuerpo)."""
    registro = estado_nave["descubrimientos"]
    if any(r.get("cuerpo") == entrada.get("cuerpo") for r in registro):
        return
    registro.insert(0, entrada)
    del registro[30:]
    DIARIO["descubrimientos"].insert(0, dict(entrada, fecha=datetime.now().strftime("%d/%m/%Y")))
    del DIARIO["descubrimientos"][200:]  # tope generoso en el histórico
    guardar_diario()

# --- COPIA DE SEGURIDAD DE DATOS PERSONALES (git protege el código, esto lo tuyo) ---
# ajustes.json (claves API), diario.json (bitácora), materiales_aprendidos.json y
# memoria.json están fuera de git a propósito. Al apagar se copian aquí, con fecha,
# conservando las 5 más recientes. Si el disco falla, al menos hay copias locales.
RUTA_BACKUPS = os.path.join(os.path.dirname(__file__), 'backups')
ARCHIVOS_PERSONALES = ['ajustes.json', 'diario.json', 'materiales_aprendidos.json', 'memoria.json', 'feedback.json']

def respaldar_datos_personales():
    """Copia los archivos personales a backups/<fecha>/. Devuelve nº de archivos copiados."""
    base = os.path.dirname(__file__)
    presentes = [n for n in ARCHIVOS_PERSONALES if os.path.exists(os.path.join(base, n))]
    if not presentes:
        return 0
    try:
        sello = datetime.now().strftime('%Y-%m-%d_%H%M%S')
        destino = os.path.join(RUTA_BACKUPS, sello)
        os.makedirs(destino, exist_ok=True)
        for nombre in presentes:
            shutil.copy2(os.path.join(base, nombre), os.path.join(destino, nombre))
        # conservar solo las 5 copias más recientes
        carpetas = sorted(d for d in glob.glob(os.path.join(RUTA_BACKUPS, '*')) if os.path.isdir(d))
        for vieja in carpetas[:-5]:
            shutil.rmtree(vieja, ignore_errors=True)
        return len(presentes)
    except Exception as e:
        log_error("No se pudo respaldar los datos personales", e)
        return 0

def registrar_sesion(stats):
    """Guarda las cifras de la sesión en el diario si hubo actividad."""
    if not any(v for v in stats.values()):
        return
    DIARIO["sesiones"].insert(0, dict(stats, fecha=datetime.now().strftime("%Y-%m-%d %H:%M")))
    del DIARIO["sesiones"][100:]
    guardar_diario()

def resumen_periodo(dias=7):
    """Suma las sesiones de los últimos N días desde el diario. Texto hablable o None."""
    limite = datetime.now() - timedelta(days=dias)
    total = {"saltos": 0, "distancia": 0.0, "recompensas_caza": 0, "misiones": 0,
             "creditos_misiones": 0, "exploracion": 0, "bonos_cobrados": 0, "exobiologia": 0}
    n_sesiones = 0
    for ses in DIARIO["sesiones"]:
        try:
            fecha = datetime.strptime(ses.get("fecha", ""), "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        if fecha < limite:
            continue
        n_sesiones += 1
        for k in total:
            total[k] += ses.get(k, 0)
    if not n_sesiones:
        return None
    partes = _frases_stats(total)
    creditos = (total["recompensas_caza"] + total["creditos_misiones"] + total["exploracion"]
                + total["bonos_cobrados"] + total["exobiologia"])
    cabecera = f"En los últimos {dias} días, {n_sesiones} sesion{'es' if n_sesiones != 1 else ''}"
    if creditos:
        cabecera += f", unos {creditos / 1000000:.1f} millones ganados"
    if not partes:
        return cabecera + "."
    return cabecera + ". " + ". ".join(partes) + "."

def _fmt_creditos(v):
    """Formatea créditos grandes de forma hablable."""
    if v >= 1_000_000_000:
        return f"{v / 1_000_000_000:.2f} mil millones".replace(".", " coma ")
    if v >= 1_000_000:
        return f"{v / 1_000_000:.0f} millones"
    return f"{v:,} créditos"

def estadisticas_carrera():
    """Recita hitos de toda la carrera desde el evento Statistics del journal. Texto o None."""
    evento = buscar_ultimo_evento(["Statistics"])
    if not evento:
        return None
    banco = evento.get("Bank_Account", {})
    expl = evento.get("Exploration", {})
    combate = evento.get("Combat", {})
    partes = []
    if banco.get("Current_Wealth"):
        partes.append(f"patrimonio total: {_fmt_creditos(banco['Current_Wealth'])}")
    if expl.get("Systems_Visited"):
        partes.append(f"{expl['Systems_Visited']:,} sistemas visitados")
    if expl.get("Total_Hyperspace_Distance"):
        partes.append(f"{expl['Total_Hyperspace_Distance']:,} años luz recorridos en total")
    if expl.get("Exploration_Profits"):
        partes.append(f"beneficio de exploración: {_fmt_creditos(expl['Exploration_Profits'])}")
    if combate.get("Bounty_Hunting_Profit"):
        partes.append(f"beneficio de caza: {_fmt_creditos(combate['Bounty_Hunting_Profit'])}")
    if not partes:
        return None
    return "Hoja de servicios del comandante. " + ". ".join(partes) + "."

# --- MINERÍA AVANZADA (rendimiento de la sesión y valor estimado) ---
mineria_stats = {"inicio": None, "refinado": {}, "nombres": {}}  # interno -> toneladas / nombre visible

# Precios ORIENTATIVOS de venta (créditos/tonelada) para estimar valor sin estar acoplado.
# Si estamos acoplados se usa el precio real del mercado local (Market.json).
PRECIOS_MINERIA = {
    "platinum": 270000, "painite": 350000, "lowtemperaturediamond": 600000, "opal": 900000,
    "alexandrite": 250000, "grandidierite": 220000, "musgravite": 200000, "monazite": 200000,
    "serendibite": 170000, "benitoite": 150000, "rhodplumsite": 170000, "bromellite": 60000,
    "tritium": 50000, "osmium": 45000, "gold": 48000, "silver": 37000, "palladium": 50000,
    "bertrandite": 18000, "indite": 11000, "gallite": 10000, "coltan": 6000, "uranium": 3000,
    "bauxite": 8000, "rutile": 3000, "cobalt": 4000, "copper": 700, "aluminium": 400,
}

def _normalizar_nombre_journal(nombre):
    """'$platinum_name;' -> 'platinum' (formato de MiningRefined y Market.json)."""
    return (nombre or "").strip("$").replace("_name;", "").lower()

def registrar_refinado(evento):
    """Anota una tonelada refinada (evento MiningRefined)."""
    interno = _normalizar_nombre_journal(evento.get("Type"))
    if not interno:
        return
    if mineria_stats["inicio"] is None:
        mineria_stats["inicio"] = time.time()
    mineria_stats["refinado"][interno] = mineria_stats["refinado"].get(interno, 0) + 1
    mineria_stats["nombres"][interno] = evento.get("Type_Localised") or interno.capitalize()

def informe_mineria():
    """Resumen hablable de la minería de la sesión: toneladas, ritmo y valor estimado."""
    refinado = mineria_stats["refinado"]
    if not refinado:
        return "No ha refinado nada en esta sesión, comandante."
    total = sum(refinado.values())
    # Valor: precio real del mercado local si estamos acoplados; si no, tabla orientativa
    precios_locales = {}
    for item in leer_mercado_local():
        clave = _normalizar_nombre_journal(item.get("Name"))
        if item.get("SellPrice"):
            precios_locales[clave] = item["SellPrice"]
    valor, valorado = 0, True
    for interno, toneladas in refinado.items():
        precio = precios_locales.get(interno) or PRECIOS_MINERIA.get(interno)
        if precio:
            valor += precio * toneladas
        else:
            valorado = False
    detalle = ", ".join(f"{t} de {mineria_stats['nombres'].get(i, i)}"
                        for i, t in sorted(refinado.items(), key=lambda x: -x[1])[:4])
    partes = [f"Lleva {total} tonelada{'s' if total != 1 else ''} refinadas: {detalle}"]
    horas = (time.time() - mineria_stats["inicio"]) / 3600 if mineria_stats["inicio"] else 0
    if horas >= 0.15:
        partes.append(f"ritmo de {total / horas:.0f} toneladas por hora")
    if valor:
        origen = "a precio del mercado local" if precios_locales else "estimado"
        aviso = "" if valorado else " (sin contar lo que no sé valorar)"
        partes.append(f"valor {origen}: {valor / 1000000:.1f} millones de créditos{aviso}")
    return ". ".join(partes) + "."

# --- MISIONES DE MASACRE APILADAS (contador de bajas por facción) ---
# Las bajas del objetivo cuentan A LA VEZ para una misión de cada facción que da la misión.
masacre_misiones = {}  # MissionID -> {faccion, objetivo, requeridos, hechos, completa, nombre}

def _masacre_procesar(evento):
    """Procesa un evento del journal para el contador de masacre. Devuelve la lista de
    misiones que se acaban de completar (para avisar por voz solo en vivo)."""
    tipo = evento.get("event")
    recien_completas = []
    if tipo == "MissionAccepted" and "Massacre" in (evento.get("Name") or ""):
        mid = evento.get("MissionID")
        if mid is not None and evento.get("KillCount"):
            masacre_misiones[mid] = {
                "faccion": evento.get("Faction", "?"),
                "objetivo": evento.get("TargetFaction", "?"),
                "requeridos": evento.get("KillCount", 0),
                "hechos": 0, "completa": False,
                "nombre": evento.get("LocalisedName", "Misión de masacre"),
            }
    elif tipo in ("MissionCompleted", "MissionAbandoned", "MissionFailed"):
        masacre_misiones.pop(evento.get("MissionID"), None)
    elif tipo == "MissionRedirected":
        m = masacre_misiones.get(evento.get("MissionID"))
        if m and not m["completa"]:  # el juego confirma: lista para cobrar
            m["completa"] = True
            m["hechos"] = m["requeridos"]
            recien_completas.append(m)
    elif tipo == "Bounty":
        victima = evento.get("VictimFaction", "")
        if victima:
            por_faccion = {}
            for m in masacre_misiones.values():  # orden de aceptación
                if m["completa"] or m["objetivo"] != victima or m["faccion"] in por_faccion:
                    continue
                por_faccion[m["faccion"]] = m
            for m in por_faccion.values():
                m["hechos"] += 1
                if m["hechos"] >= m["requeridos"]:
                    m["completa"] = True
                    recien_completas.append(m)
    return recien_completas

def inicializar_masacre():
    """Reconstruye el estado de las misiones de masacre releyendo el journal de la sesión."""
    archivo = journal_mas_reciente()
    if not archivo:
        return
    with open(archivo, 'r', encoding='utf-8', errors='ignore') as f:
        for linea in f:
            try:
                _masacre_procesar(json.loads(linea))
            except json.JSONDecodeError:
                continue

def informe_masacre():
    """Resumen hablable del progreso de masacre + detalle para el panel. Devuelve (voz, panel)."""
    if not masacre_misiones:
        return ("No tiene misiones de masacre activas. Acepte varias de facciones distintas "
                "contra el mismo objetivo: las bajas cuentan para todas a la vez."), ""
    lineas = []
    faltan_por_faccion = {}
    total_req = total_hechos = 0
    for m in masacre_misiones.values():
        total_req += m["requeridos"]
        total_hechos += m["hechos"]
        marca = "✔" if m["completa"] else f"{m['hechos']}/{m['requeridos']}"
        lineas.append(f"[{marca}] {m['faccion']} contra {m['objetivo']} ({m['requeridos']} bajas)")
        if not m["completa"]:
            faltan_por_faccion[m["faccion"]] = faltan_por_faccion.get(m["faccion"], 0) + (m["requeridos"] - m["hechos"])
    pendientes = [m for m in masacre_misiones.values() if not m["completa"]]
    if not pendientes:
        voz = f"Las {len(masacre_misiones)} misiones de masacre están completas. Vuelva a cobrarlas, comandante."
    else:
        faltan_reales = max(faltan_por_faccion.values())  # las bajas cuentan en paralelo entre facciones
        voz = (f"Progreso de masacre: {total_hechos} de {total_req} bajas contando todas las misiones. "
               f"Con el apilado, faltan unas {faltan_reales} bajas reales para completarlo todo. "
               f"{len(pendientes)} de {len(masacre_misiones)} misiones pendientes. Detalle en el panel.")
    return voz, "\n".join(lineas)

# --- FUNCIÓN PARA LIMPIAR NOMBRES RAROS DEL JUEGO ---
def limpiar_nombre(texto):
    if not texto:
        return texto
    if "name:#index" in texto or "$" in texto:
        if "Megaship" in texto: return "MegaShip"
        if "FleetCarrier" in texto: return "Portaaviones"
        return "Estructura Espacial"
    return texto

# --- LECTURA DEL JOURNAL ---
def journal_mas_reciente():
    archivos = glob.glob(os.path.join(RUTA_JOURNAL_DIR, 'Journal.*.log'))
    return max(archivos, key=os.path.getmtime) if archivos else None

# Progreso (%) hacia el siguiente rango de cada disciplina; lo rellena obtener_estado_nave
RANGO_PROGRESO = {"Combate": 0, "Comercio": 0, "Exploración": 0}

def obtener_estado_nave():
    archivo = journal_mas_reciente()
    if not archivo:
        return None, None, None, None, None, [], {"Combate": 0, "Comercio": 0, "Exploración": 0}, []
    sistema_actual, estacion_actual, nombre_comandante, nave_actual, creditos = "Desconocido", "En el espacio profundo", "Comandante", "Desconocida", 0
    ingenieros_desbloqueados, rangos, modulos_nave = [], {"Combate": 0, "Comercio": 0, "Exploración": 0}, []
    loadout_encontrado, eng_prog_encontrado, ubicacion_encontrada = False, False, False
    rango_encontrado, progreso_encontrado = False, False

    with open(archivo, 'r', encoding='utf-8', errors='ignore') as f:
        lineas = f.readlines()
    for linea in reversed(lineas):
        try:
            evento = json.loads(linea)
        except json.JSONDecodeError:
            continue
        tipo_evento = evento.get("event", "Unknown")
        if tipo_evento == "LoadGame" and nombre_comandante == "Comandante":
            nombre_comandante = evento.get("Commander", "Comandante")
            creditos = evento.get("Credits", 0)
            ship_id = evento.get("Ship", "").lower()
            nave_actual = NAVES_DICT.get(ship_id, evento.get("Ship_Localised", evento.get("Ship", "Desconocida")))
        if tipo_evento == "Rank" and not rango_encontrado and "Combat" in evento:
            # Los rangos vienen en su propio evento (LoadGame NO los trae)
            rango_encontrado = True
            rangos = {"Combate": evento.get("Combat", 0), "Comercio": evento.get("Trade", 0), "Exploración": evento.get("Explore", 0)}
        if tipo_evento == "Progress" and not progreso_encontrado and "Combat" in evento:
            # Porcentaje de avance hacia el SIGUIENTE rango (para las barras del panel)
            progreso_encontrado = True
            RANGO_PROGRESO.update({"Combate": evento.get("Combat", 0), "Comercio": evento.get("Trade", 0), "Exploración": evento.get("Explore", 0)})
        if tipo_evento == "EngineerProgress" and not eng_prog_encontrado and "Engineers" in evento:
            eng_prog_encontrado = True
            ingenieros_desbloqueados = [eng.get("Engineer") for eng in evento.get("Engineers", []) if eng.get("Progress") == "Unlocked"]
        if tipo_evento == "Loadout" and not loadout_encontrado:
            loadout_encontrado = True
            modulos_nave = []
            for mod in evento.get("Modules", []):
                if "Engineering" in mod:
                    eng_data = mod["Engineering"]
                    nivel, calidad = eng_data.get("Level", 0), int(eng_data.get("Quality", 0) * 100)
                    plano = eng_data.get("BlueprintName", "Desconocido").replace("_", " ")
                    ingeniero = eng_data.get("Engineer", "Desconocido")
                    sugerencia = f"Visita a {ingeniero} para subir a G{nivel + 1}." if nivel < 5 else (f"Visita a {ingeniero} para aplicar rollos." if calidad < 100 else "Módulo al máximo.")
                    modulos_nave.append({"slot": mod.get("Slot", ""), "plano": plano, "nivel": f"G{nivel} ({calidad}%)", "ingeniero": ingeniero, "sugerencia": sugerencia})
        if tipo_evento in ["FSDJump", "Location", "CarrierJump", "Embark", "Docked"] and not ubicacion_encontrada:
            ubicacion_encontrada = True
            if "StarSystem" in evento: sistema_actual = evento.get("StarSystem")
            if "StationName" in evento: estacion_actual = limpiar_nombre(evento.get("StationName"))
        if nombre_comandante != "Comandante" and eng_prog_encontrado and loadout_encontrado and ubicacion_encontrada and rango_encontrado and progreso_encontrado:
            break
    return sistema_actual, estacion_actual, nombre_comandante, nave_actual, creditos, ingenieros_desbloqueados, rangos, modulos_nave

def buscar_ultimo_evento(nombres_evento):
    """Devuelve el último evento del journal cuyo tipo esté en nombres_evento, o None."""
    archivo = journal_mas_reciente()
    if not archivo:
        return None
    with open(archivo, 'r', encoding='utf-8', errors='ignore') as f:
        lineas = f.readlines()
    for linea in reversed(lineas):
        try:
            evento = json.loads(linea)
            if evento.get("event") in nombres_evento:
                return evento
        except json.JSONDecodeError:
            continue
    return None

def obtener_info_sistema_local():
    evento = buscar_ultimo_evento(["FSDJump", "Location", "CarrierJump"])
    if not evento:
        return "Sin datos."
    faccion_data = evento.get("SystemFaction", {})
    faccion = faccion_data.get("Name", "Sin facción") if isinstance(faccion_data, dict) else "Sin facción"
    seguridad = evento.get("SystemSecurity", "Desconocida")
    if "$SYSTEM_SECURITY_high" in seguridad: seguridad = "Alta"
    elif "$SYSTEM_SECURITY_medium" in seguridad: seguridad = "Media"
    elif "$SYSTEM_SECURITY_low" in seguridad: seguridad = "Baja"
    elif "$SYSTEM_SECURITY_anarchy" in seguridad or "$GAlAXY_MAP_INFO_state_anarchy" in seguridad: seguridad = "Anarquía"
    return f"Controlado por {faccion}. Seguridad: {seguridad}."

def obtener_inventario():
    inventario_data = buscar_ultimo_evento(["Materials"])
    if not inventario_data:
        return "No hay materiales registrados.", ""
    texto_voz, texto_panel = "", ""
    categorias = {"Raw": "Crudos", "Manufactured": "Fabricados", "Encoded": "Codificados"}
    for cat_key, cat_name in categorias.items():
        items = inventario_data.get(cat_key, [])
        if items:
            total_cat = sum(item.get("Count", 0) for item in items)
            texto_voz += f"{total_cat} {cat_name}. "
            texto_panel += f"\n[{cat_name} ({total_cat})]\n"
            for item in items:
                nombre_interno = item.get("Name", "")
                nombre = item.get("Name_Localised", nombre_interno)
                aprender_nombre_material(nombre_interno, nombre)  # aprende el nombre real en español
                cantidad = item.get("Count", 0)
                texto_panel += f"  - {nombre}: {cantidad}\n"
    return texto_voz if texto_voz else "Inventario vacío.", texto_panel

def obtener_cargo():
    evento = buscar_ultimo_evento(["Cargo"])
    if not evento:
        return {}
    return {item.get("Name", "").lower(): item.get("Count", 0) for item in evento.get("Inventory", [])}

# --- Status.json: estado de la nave en TIEMPO REAL ---
def leer_status():
    """Lee Status.json (flags en vivo: tren, luces, combustible...). Devuelve dict o None."""
    ruta = os.path.join(RUTA_JOURNAL_DIR, 'Status.json')
    try:
        with open(ruta, 'r', encoding='utf-8') as f:
            contenido = f.read()
        if not contenido.strip():
            return None
        datos = json.loads(contenido)
        flags = datos.get("Flags", 0)
        estado = {nombre: bool(flags & bit) for nombre, bit in FLAGS_STATUS.items()}
        fuel = datos.get("Fuel", {})
        estado["fuel_principal"] = round(fuel.get("FuelMain", 0), 1)
        estado["fuel_reserva"] = round(fuel.get("FuelReservoir", 0), 2)
        # Estado a pie (Odyssey): el campo Flags2 y los medidores solo aparecen fuera de la nave
        flags2 = datos.get("Flags2", 0)
        for nombre, bit in FLAGS2_PIE.items():
            estado[nombre] = bool(flags2 & bit)
        estado["oxigeno"] = datos.get("Oxygen", -1)      # 0..1, o -1 si no estás a pie
        estado["salud"] = datos.get("Health", -1)        # 0..1
        estado["temperatura"] = datos.get("Temperature", None)  # kelvin, o None
        # Posición en superficie (para el radar de muestras de exobiología)
        estado["latitud"] = datos.get("Latitude")        # grados, o None si no en superficie
        estado["longitud"] = datos.get("Longitude")
        estado["radio_planeta"] = datos.get("PlanetRadius")  # metros, o None
        return estado
    except FileNotFoundError:
        return None
    except Exception:
        return None  # el juego reescribe el archivo constantemente; a veces pilla una escritura a medias

def describir_estado_vuelo(st):
    partes = []
    if st["acoplado"]: partes.append("Nave acoplada en estación")
    elif st["aterrizado"]: partes.append("Nave aterrizada en superficie")
    elif st["supercrucero"]: partes.append("En supercrucero")
    else: partes.append("En vuelo normal")
    partes.append("tren de aterrizaje desplegado" if st["tren"] else "tren replegado")
    if st["armas"]: partes.append("armas desplegadas")
    if st["bodega"]: partes.append("bodega de carga abierta")
    if st["luces"]: partes.append("luces encendidas")
    if st["silencio"]: partes.append("modo silencioso activo")
    if not st["escudos"]: partes.append("¡escudos caídos!")
    if st["masa_bloqueada"]: partes.append("motor de salto bloqueado por masa")
    partes.append(f"combustible principal: {st['fuel_principal']} toneladas")
    if st["combustible_bajo"]: partes.append("¡nivel de combustible bajo!")
    if st["sobrecalentamiento"]: partes.append("¡sobrecalentamiento!")
    return ". ".join(partes) + "."

def describir_estado_pie(st):
    """Estado a pie (Odyssey): oxígeno, salud, entorno."""
    partes = []
    if st["a_pie_en_estacion"]: partes.append("A pie en una estación")
    elif st["a_pie_en_planeta"]: partes.append("A pie en la superficie del planeta")
    else: partes.append("A pie")
    if st["oxigeno"] >= 0: partes.append(f"oxígeno al {st['oxigeno'] * 100:.0f} por ciento")
    if st["salud"] >= 0: partes.append(f"salud al {st['salud'] * 100:.0f} por ciento")
    partes.append("atmósfera respirable" if st["atmosfera_respirable"] else "sin atmósfera respirable: necesita el traje")
    if st["muy_frio"] or st["frio"]: partes.append("entorno frío")
    if st["muy_calor"] or st["calor"]: partes.append("entorno caluroso")
    return ". ".join(partes) + "."

# --- VOZ Y ESCUCHA ---
# --- PALABRA DE ACTIVACIÓN (opcional): di "ordenador" en vez de pulsar la tecla ---
# Requiere el modelo Vosk (carpeta modelo_vosk) y ajustes.json: "palabra_activacion": "ordenador".
# El hilo escucha en continuo con una gramática limitada a esa palabra (pocos falsos
# positivos) y se pausa cuando el copiloto habla o el micrófono está en uso.
EVENTO_WAKE = threading.Event()   # el hilo la activa al oír la palabra
MIC_OCUPADO = threading.Event()   # el bucle principal la activa mientras usa el micro

def hilo_palabra_activacion():
    palabra = AJUSTES.get("palabra_activacion", "").strip().lower()
    if not palabra:
        return
    if VOSK_MODEL is None:
        print(f"[AVISO] palabra_activacion='{palabra}' configurada pero falta el modelo Vosk (carpeta modelo_vosk). Solo funcionará la tecla.")
        return
    try:
        import pyaudio
        rec = KaldiRecognizer(VOSK_MODEL, 16000, json.dumps([palabra, "[unk]"]))
        pa = pyaudio.PyAudio()
        stream = pa.open(format=pyaudio.paInt16, channels=1, rate=16000,
                         input=True, frames_per_buffer=4000)
        print(f"[Palabra de activación en escucha: '{palabra}']")
    except Exception as e:
        log_error("No se pudo iniciar la palabra de activación", e)
        return
    activo = True
    while True:
        try:
            if MIC_OCUPADO.is_set() or estado_nave["hablando"]:
                if activo:
                    stream.stop_stream()
                    activo = False
                time.sleep(0.15)
                continue
            if not activo:
                stream.start_stream()
                rec.Reset()
                activo = True
            data = stream.read(4000, exception_on_overflow=False)
            if rec.AcceptWaveform(data):
                texto = json.loads(rec.Result()).get("text", "")
            else:
                texto = json.loads(rec.PartialResult()).get("partial", "")
            if palabra in texto:
                rec.Reset()
                EVENTO_WAKE.set()
                time.sleep(0.5)
        except Exception as e:
            log_error("Hilo de palabra de activación", e)
            time.sleep(1)

def esperar_orden(tecla):
    """Espera a que el comandante pulse la tecla PTT o diga la palabra de activación.
    Devuelve 'tecla' o 'voz' según cómo se haya activado."""
    tecla_valida = tecla
    while True:
        try:
            if keyboard.is_pressed(tecla_valida):
                return "tecla"
        except ValueError as e:
            if tecla_valida != "f4":
                log_error(f"Tecla '{tecla_valida}' no reconocida, usando F4", e)
                tecla_valida = "f4"
                continue
            raise
        if EVENTO_WAKE.is_set():
            EVENTO_WAKE.clear()
            return "voz"
        time.sleep(0.05)

def escuchar_comandante():
    recognizer = sr.Recognizer()
    tecla = AJUSTES.get("tecla_ptt", "f4")
    palabra = AJUSTES.get("palabra_activacion", "").strip()
    aviso = f"Pulsa {tecla.upper()}" + (f" o di '{palabra}'" if palabra and VOSK_MODEL else "") + " para hablar"
    estado_nave["estado"] = aviso
    print(f"\n[{aviso}]")
    modo = esperar_orden(tecla)
    if modo == "voz":
        winsound.Beep(1200, 120)  # pitido corto: "te escucho"
    print("[Escuchando...]")
    estado_nave["estado"] = "Escuchando..."
    MIC_OCUPADO.set()
    try:
        with sr.Microphone() as source:
            recognizer.adjust_for_ambient_noise(source, duration=0.2)
            audio = recognizer.listen(source, timeout=5, phrase_time_limit=5)
    except sr.WaitTimeoutError:
        return ""
    except Exception as e:
        log_error("Problema con el micrófono", e)
        return ""
    finally:
        MIC_OCUPADO.clear()
    # Motor elegido en CONFIG: Whisper (local, más preciso) o Google (online, por defecto)
    if AJUSTES.get("stt_motor") == "whisper":
        if WHISPER_DISPONIBLE:
            texto = reconocer_whisper(audio)
            if texto:
                print(f"Tú has dicho (Whisper): {texto}")
            return texto
        print("[Whisper elegido pero no instalado (pip install faster-whisper). Usando Google.]")
    try:
        texto = recognizer.recognize_google(audio, language="es-ES").lower()
        print(f"Tú has dicho: {texto}")
        return texto
    except sr.UnknownValueError:
        return ""
    except sr.RequestError as e:
        if WHISPER_DISPONIBLE:
            print("[Sin conexión con Google, usando Whisper local...]")
            texto = reconocer_whisper(audio)
            if texto:
                print(f"Tú has dicho (Whisper): {texto}")
            return texto
        if VOSK_MODEL:
            print("[Sin conexión con Google, usando reconocimiento offline...]")
            texto = reconocer_offline(audio)
            if texto:
                print(f"Tú has dicho (offline): {texto}")
            return texto
        log_error("Reconocimiento de voz online no disponible y Vosk no instalado", e)
        return ""

def analizar_progresion(rangos, ingenieros):
    cat_max = max(rangos, key=rangos.get)
    val_max = rangos[cat_max]
    cat_min = min(rangos, key=rangos.get)
    val_min = rangos[cat_min]
    rango_max_txt = nombre_rango(cat_max, val_max)
    rango_min_txt = nombre_rango(cat_min, val_min)
    consejos = {
        "Combate": "busca zonas de conflicto (Conflict Zones) o misiones de caza.",
        "Comercio": "realice rutas de comercio de minerales o misiones de transporte.",
        "Exploración": "viaje hacia sistemas no explorados en el vacío galáctico."
    }
    if val_max < 3: fase = "Fase 1: Iniciación."
    elif val_max < 5: fase = "Fase 2: Especialización."
    elif val_max < 7: fase = "Fase 3: Ingeniería Avanzada."
    else: fase = "Fase 4: Endgame."
    return (f"Análisis de progresión. {fase} Su especialidad más alta es {cat_max} con rango {rango_max_txt}. "
            f"Su especialidad más baja es {cat_min} con rango {rango_min_txt}. Si desea centrarnos en {cat_min}, le recomiendo que {consejos[cat_min]}")

# --- RECORDATORIOS POR VOZ (temporizador) ---
NUMEROS_PALABRA = {"un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5,
                   "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "quince": 15,
                   "veinte": 20, "treinta": 30, "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "noventa": 90}

def crear_recordatorio(comando):
    """Parsea 'recuérdame en N [segundos/minutos/horas] [texto]' y programa el aviso.
    Devuelve el texto de confirmación, o None si no entiende el tiempo."""
    cantidad, unidad, resto = None, None, ""
    m = re.search(r"en\s+(\d+)\s*(segundo|minuto|hora)", comando)
    if m:
        cantidad, unidad, resto = int(m.group(1)), m.group(2), comando[m.end():]
    else:
        for palabra, val in NUMEROS_PALABRA.items():
            mm = re.search(r"en\s+" + palabra + r"\s+(segundo|minuto|hora)", comando)
            if mm:
                cantidad, unidad, resto = val, mm.group(1), comando[mm.end():]
                break
    if cantidad is None:
        return None
    segundos = cantidad * (3600 if unidad == "hora" else 60 if unidad == "minuto" else 1)
    resto = resto.lstrip("s ").strip(" ,.").strip()
    mensaje = resto if resto else "el recordatorio que pediste"

    def _disparar():
        hablar(f"Recordatorio, comandante: {mensaje}.")

    t = threading.Timer(segundos, _disparar)
    t.daemon = True  # no debe impedir el cierre del programa si sigue pendiente
    t.start()
    unidad_txt = {"hora": "hora", "minuto": "minuto", "segundo": "segundo"}[unidad] + ("s" if cantidad != 1 else "")
    return f"De acuerdo. Le avisaré en {cantidad} {unidad_txt}."

def guardar_objetivo(texto):
    memoria = {"objetivo": texto, "fecha": datetime.now().strftime("%d/%m/%Y %H:%M")}
    ruta_memoria = os.path.join(os.path.dirname(__file__), 'memoria.json')
    try:
        with open(ruta_memoria, 'w', encoding='utf-8') as f:
            json.dump(memoria, f, ensure_ascii=False, indent=4)
    except Exception as e:
        log_error("No se pudo guardar el objetivo", e)
    estado_nave["objetivo"] = texto if texto else "Ninguno"

def cargar_objetivo():
    ruta_memoria = os.path.join(os.path.dirname(__file__), 'memoria.json')
    if os.path.exists(ruta_memoria):
        try:
            with open(ruta_memoria, 'r', encoding='utf-8') as f:
                return json.load(f).get("objetivo", "")
        except Exception as e:
            log_error("memoria.json ilegible", e)
            return ""
    return ""

def fijar_ruta(destino, texto_voz):
    """Guarda la ruta para el panel (auto-abre el modal), copia el sistema al portapapeles y la verbaliza."""
    estado_nave["ruta_destino"] = destino
    estado_nave["ruta_timestamp"] = time.time()
    if destino.get("sistema") and copiar_al_portapapeles(destino["sistema"]):
        texto_voz += " Sistema copiado al portapapeles: péguelo en el mapa galáctico."
    estado_nave["estado"] = texto_voz
    hablar(texto_voz)

# --- MONITOR PROACTIVO (lee solo lo NUEVO del journal, estilo tail -f) ---
RAZONES_ATRAQUE_DENEGADO = {
    "NoSpace": "no hay plataformas libres", "TooLarge": "nuestra nave es demasiado grande para sus plataformas",
    "Hostile": "la estación nos considera hostiles", "Offences": "tenemos infracciones pendientes con la estación",
    "Distance": "estamos demasiado lejos. Acérquese a menos de 7 kilómetros y medio",
    "ActiveFighter": "tenemos un caza desplegado. Recupérelo primero", "RestrictedAccess": "el acceso está restringido"
}

# Clases de planeta que merecen aviso al escanear (los que más pagan en Cartografía Universal)
CUERPOS_VALIOSOS = {
    "Earthlike body": "un mundo similar a la Tierra",
    "Water world": "un mundo acuático",
    "Ammonia world": "un mundo de amoníaco"
}
cuerpos_anunciados = set()
senales_bio_anunciadas = set()  # cuerpos con biología ya anunciados (FSSBodySignals repite)
hge_anunciadas = set()          # Emisiones de Alta Calidad ya cantadas en el sistema actual
ultimo_escaneo_carga = [0.0]    # marca de tiempo del último aviso "nos escanean la carga"
vales_sin_cobrar = [0]          # créditos en bonos de caza/combate pendientes de canjear
vales_umbral_avisado = [False]  # ya avisamos al superar el umbral gordo
UMBRAL_VALES = 3_000_000        # a partir de aquí recordamos cobrar
multas_pendientes = {}          # facción -> créditos en multas (de esta sesión)
recompensas_sobre_mi = {}       # facción -> recompensa puesta sobre el jugador

# Tipos de delito del journal -> descripción hablable
DELITOS = {
    "fireinnofirezone": "disparar en zona de no fuego", "assault": "agresión",
    "murder": "asesinato", "piracy": "piratería",
    "collidedatspeedinnofirezone": "colisión a velocidad en zona de no fuego",
    "collidedatspeedinnofirezone_hulldamage": "colisión con daños en zona de no fuego",
    "dockingminortrespass": "intrusión en plataforma ajena",
    "dockingmajortrespass": "intrusión grave en plataforma",
    "dumpingdangerous": "vertido peligroso", "dumpingnearstation": "vertido cerca de la estación",
    "recklessweaponsdischarge": "disparo imprudente", "illegalcargo": "carga ilegal",
    "stolengoodsmarket": "venta de bienes robados",
}
capacidad_carga = [0]          # toneladas de bodega (del último Loadout)
bodega_llena_avisada = [False]

# Exobiología (Odyssey): valor aproximado por GÉNERO en millones de créditos (mín, máx).
# El valor real depende de la especie; damos un rango para decidir si merece la pena escanear.
# El primer descubridor cobra x5 (bonus de primer registro).
DB_EXOBIO_VALORES = {
    "aleoida": (3.4, 12.9), "amphora plant": (1.6, 1.6), "anemone": (1.4, 3.9),
    "bacterium": (0.5, 9.5), "bark mound": (1.5, 1.5), "brain tree": (1.6, 3.9),
    "cactoida": (2.4, 7.8), "clypeus": (8.4, 16.2), "concha": (2.4, 19.0),
    "crystalline shard": (1.6, 1.6), "electricae": (6.3, 6.3), "fonticulua": (1.6, 20.0),
    "frutexa": (1.6, 5.7), "fumerola": (6.3, 16.2), "fungoida": (1.6, 3.7),
    "osseus": (1.0, 12.9), "recepta": (8.4, 16.2), "sinuous tubers": (1.5, 3.5),
    "stratum": (1.3, 19.2), "tubus": (2.5, 7.8), "tussock": (1.4, 8.4),
}

def _fmt_millones(v):
    return f"{v:.1f}".rstrip("0").rstrip(".")

def _valor_exobio(genero_localizado):
    if not genero_localizado:
        return ""
    for genero, (lo, hi) in DB_EXOBIO_VALORES.items():
        if genero in genero_localizado.lower():
            if lo == hi:
                return f" Valor aproximado: {_fmt_millones(lo)} millones."
            return f" Valor estimado entre {_fmt_millones(lo)} y {_fmt_millones(hi)} millones según especie."
    return ""

# ScanType del evento ScanOrganic -> número de muestra (de 3)
_MUESTRA_EXOBIO = {"Log": 1, "Sample": 2, "Analyse": 3}

# Distancia mínima (metros) entre muestras del mismo género. El juego apenas lo indica;
# el radar avisa cuando el comandante se ha alejado lo suficiente. Fuente: comunidad ED.
DB_EXOBIO_DISTANCIA = {
    "aleoida": 150, "amphora plant": 100, "anemone": 100, "bacterium": 500,
    "bark mound": 100, "brain tree": 100, "cactoida": 300, "clypeus": 150,
    "concha": 150, "crystalline shard": 100, "electricae": 1000, "fonticulua": 500,
    "frutexa": 150, "fumerola": 100, "fungoida": 300, "osseus": 800,
    "recepta": 150, "sinuous tubers": 100, "stratum": 500, "tubus": 800, "tussock": 200,
}
_DISTANCIA_EXOBIO_DEFECTO = 150

def _distancia_muestra(genero_localizado):
    if genero_localizado:
        for gen, dist in DB_EXOBIO_DISTANCIA.items():
            if gen in genero_localizado.lower():
                return dist
    return _DISTANCIA_EXOBIO_DEFECTO

def distancia_superficie(lat1, lon1, lat2, lon2, radio):
    """Distancia sobre la superficie del planeta (haversine, metros)."""
    from math import radians, sin, cos, asin, sqrt
    la1, lo1, la2, lo2 = map(radians, (lat1, lon1, lat2, lon2))
    h = sin((la2 - la1) / 2) ** 2 + cos(la1) * cos(la2) * sin((lo2 - lo1) / 2) ** 2
    return 2 * radio * asin(sqrt(h))

_ROSA_VIENTOS = ["norte", "noreste", "este", "sureste", "sur", "suroeste", "oeste", "noroeste"]

def rumbo_brujula(lat1, lon1, lat2, lon2):
    """Rumbo desde el punto 1 al 2, como punto cardinal en español (8 direcciones)."""
    from math import radians, degrees, sin, cos, atan2
    la1, la2, dlon = radians(lat1), radians(lat2), radians(lon2 - lon1)
    y = sin(dlon) * cos(la2)
    x = cos(la1) * sin(la2) - sin(la1) * cos(la2) * cos(dlon)
    grados = (degrees(atan2(y, x)) + 360) % 360
    return _ROSA_VIENTOS[round(grados / 45) % 8]

# Estado del muestreo de exobiología en curso (radar de distancia entre muestras)
muestreo_exobio = {"genero": None, "lat": None, "lon": None, "num": 0, "distancia_req": 0, "avisado": False}
# Posición de la nave en superficie (evento Touchdown), para "¿dónde está mi nave?"
posicion_nave = {"lat": None, "lon": None}

# Pitidos de minería (modo silencioso): tono según el interés del asteroide
_TONOS_MINERIA = {"nada": (400, 90), "alto": (900, 120), "nucleo": (1400, 200), "agotado": (250, 150)}

def _pitido_mineria(tipo):
    freq, dur = _TONOS_MINERIA.get(tipo, (600, 100))
    try:
        winsound.Beep(freq, dur)
        if tipo == "alto":
            winsound.Beep(freq, dur)  # doble pitido para "contenido alto"
    except Exception:
        pass

def avanzar_ruta_neutron(sistema_actual):
    """Al llegar a un sistema de una ruta de neutrones, copia el SIGUIENTE waypoint al
    portapapeles y lo anuncia. Devuelve texto hablable o None si no hay ruta activa."""
    ruta = estado_nave.get("ruta_neutron", [])
    if not ruta:
        return None
    try:
        idx = ruta.index(sistema_actual)
    except ValueError:
        return None  # no es un waypoint de la ruta (desvío puntual): no molestamos
    estado_nave["ruta_neutron_indice"] = idx
    if idx >= len(ruta) - 1:
        estado_nave["ruta_neutron"] = []
        return f"Ha llegado al destino de la ruta de neutrones: {sistema_actual}."
    siguiente = ruta[idx + 1]
    restantes = len(ruta) - 1 - idx
    copiado = " Copiado al portapapeles." if copiar_al_portapapeles(siguiente) else ""
    return f"Siguiente salto de neutrones: {siguiente}. Quedan {restantes}.{copiado}"

def procesar_evento_monitor(evento):
    tipo_evento = evento.get("event")
    # Contador de masacre: se alimenta de misiones y bajas en vivo, y avisa al completar cada una
    if tipo_evento in ("MissionAccepted", "MissionCompleted", "MissionAbandoned",
                       "MissionFailed", "MissionRedirected", "Bounty"):
        for m in _masacre_procesar(evento):
            hablar(f"Masacre para {m['faccion']} completada: {m['requeridos']} bajas. Puede cobrarla.")
    if tipo_evento == "MiningRefined":
        registrar_refinado(evento)
    if tipo_evento == "FSDJump":
        nuevo_sistema = evento.get("StarSystem")
        if nuevo_sistema and nuevo_sistema != estado_nave.get("sistema"):
            estado_nave["sistema"] = nuevo_sistema
            estado_nave["estacion"] = "En el espacio profundo"
            hge_anunciadas.clear()  # las HGE son de cada sistema
            # Honk automático: en paralelo, mientras se anuncia la llegada
            if AJUSTES.get("auto_escaneo") and not evento.get("Taxi"):
                threading.Thread(target=ejecutar_honk, daemon=True).start()
            info = obtener_info_sistema_local()
            # Ruta de neutrones activa: tiene prioridad sobre la ruta normal del mapa
            info_neutron = avanzar_ruta_neutron(nuevo_sistema)
            if info_neutron:
                info += " " + info_neutron
            else:
                ruta_info = info_ruta_navegacion()
                if ruta_info:
                    info += " " + ruta_info
            estado_nave["estado"] = info
            hablar(f"Llegada al sistema {nuevo_sistema}. {info}")
    elif tipo_evento == "StartJump" and evento.get("JumpType") == "Hyperspace":
        # Aviso de seguridad: saltando a estrella NO repostable con el depósito bajo
        clase = evento.get("StarClass", "")
        st = leer_status()
        if clase and not es_estrella_repostable(clase) and st and st["combustible_bajo"]:
            hablar(f"¡Atención! Combustible bajo y la estrella de destino, clase {clase}, no es repostable. Revise su ruta.")
    elif tipo_evento == "Docked":
        nueva_estacion = limpiar_nombre(evento.get("StationName"))
        if nueva_estacion and nueva_estacion != estado_nave.get("estacion"):
            estado_nave["estacion"] = nueva_estacion
            estado_nave["estado"] = "Acoplado con éxito"
            aviso_vales = ""
            if vales_sin_cobrar[0] >= UMBRAL_VALES:
                aviso_vales = f" Recuerde: tiene {vales_sin_cobrar[0] / 1000000:.1f} millones en vales sin cobrar; canjéelos en Contactos."
            # Multas pendientes: ¿se pueden pagar aquí? (Factores Interestelares = "facilitator")
            deuda = sum(multas_pendientes.values()) + sum(recompensas_sobre_mi.values())
            if deuda > 0:
                servicios = [s.lower() for s in evento.get("StationServices", [])]
                if "facilitator" in servicios:
                    aviso_vales += f" Esta estación tiene Factores Interestelares: puede saldar aquí sus {deuda:,} créditos en multas, en Contactos."
                else:
                    aviso_vales += f" Debe {deuda:,} créditos en multas, pero aquí no hay Factores Interestelares. Pregúnteme dónde pagarlas."
            hablar(f"Acoplados en {nueva_estacion}. Maniobra completada.{aviso_vales}")
    elif tipo_evento == "Undocked":
        if estado_nave.get("estacion") != "En el espacio profundo":
            estado_nave["estacion"] = "En el espacio profundo"
            estado_nave["estado"] = "Navegando en espacio abierto"
            hablar("Desacoplados. Buen viaje, comandante.")
    elif tipo_evento == "Touchdown":
        # La nave aterriza en un planeta: guardamos dónde para "¿dónde está mi nave?"
        if evento.get("Latitude") is not None:
            posicion_nave.update({"lat": evento["Latitude"], "lon": evento["Longitude"]})
    elif tipo_evento == "Liftoff":
        posicion_nave.update({"lat": None, "lon": None})  # ya no está en el suelo
    elif tipo_evento == "DockingGranted":
        plataforma = evento.get("LandingPad", "desconocida")
        estado_nave["estado"] = f"Permiso de atraque concedido. Plataforma {plataforma}."
        hablar(f"Permiso de atraque concedido. Diríjase a la plataforma {plataforma}.")
    elif tipo_evento == "DockingDenied":
        razon = RAZONES_ATRAQUE_DENEGADO.get(evento.get("Reason"), "motivo desconocido")
        hablar(f"Permiso de atraque denegado: {razon}.")
    elif tipo_evento == "HullDamage":
        # Solo la nave del jugador (el evento también salta para cazas y tripulación NPC)
        if evento.get("PlayerPilot", True) and not evento.get("Fighter", False):
            salud = int(evento.get("Health", 1) * 100)
            hablar(f"¡Impacto! Integridad del casco al {salud} por ciento.")
    elif tipo_evento == "Scan":
        clase = evento.get("PlanetClass", "")
        terraformable = evento.get("TerraformState", "") == "Terraformable"
        if (clase in CUERPOS_VALIOSOS or terraformable):
            nombre_cuerpo = evento.get("BodyName", "")
            if nombre_cuerpo and nombre_cuerpo not in cuerpos_anunciados:
                cuerpos_anunciados.add(nombre_cuerpo)
                descripcion = CUERPOS_VALIOSOS.get(clase, "un planeta")
                extra = ", y es terraformable" if terraformable else ""
                primicia = " Además, somos los primeros en descubrirlo." if not evento.get("WasDiscovered", True) else ""
                texto = f"Descubrimiento valioso: {nombre_cuerpo} es {descripcion}{extra}.{primicia} Recomiendo mapearlo con sondas."
                estado_nave["estado"] = texto
                # Registro para el panel y el diario: no perder de vista los cuerpos valiosos
                registrar_descubrimiento({"cuerpo": nombre_cuerpo, "tipo": descripcion + extra,
                                          "primicia": not evento.get("WasDiscovered", True)})
                hablar(texto)
    elif tipo_evento == "FSSDiscoveryScan":
        cuerpos = evento.get("BodyCount", 0)
        texto = f"Escaneo de descubrimiento completado: {cuerpos} cuerpo{'s' if cuerpos != 1 else ''} en el sistema."
        estado_nave["estado"] = texto
        hablar(texto)
    elif tipo_evento == "FSSAllBodiesFound":
        hablar("Sistema completamente cartografiado. Todos los cuerpos identificados.")
    elif tipo_evento == "ScanOrganic":
        # Exobiología a pie: muestreo de plantas con el Muestreador Genético (3 muestras)
        muestra = _MUESTRA_EXOBIO.get(evento.get("ScanType", ""), 0)
        genero = evento.get("Genus_Localised")
        especie = evento.get("Species_Localised") or genero or "forma de vida"
        st_pos = leer_status()  # posición actual para el radar de distancia
        if muestra in (1, 2) and st_pos and st_pos.get("latitud") is not None:
            # Registrar dónde se tomó esta muestra y cuánto hay que alejarse para la siguiente
            muestreo_exobio.update({"genero": genero, "lat": st_pos["latitud"], "lon": st_pos["longitud"],
                                    "num": muestra, "distancia_req": _distancia_muestra(genero), "avisado": False})
        if muestra == 1:
            valor = _valor_exobio(genero)
            dist = _distancia_muestra(genero)
            texto = f"{especie} detectada.{valor} Muestra 1 de 3. Aléjese unos {dist} metros para la siguiente."
            estado_nave["estado"] = texto
            hablar(texto)
        elif muestra == 2:
            hablar(f"{especie}, muestra 2 de 3. Aléjese otra vez para la última.")
        elif muestra == 3:
            muestreo_exobio.update({"genero": None, "num": 0})  # ciclo completo
            texto = f"{especie}, muestra 3 de 3. Análisis completo. Véndalo en Vista Genomics."
            estado_nave["estado"] = texto
            hablar(texto)
    elif tipo_evento == "CodexEntry":
        # Primer registro personal de una especie biológica: cuenta para el bonus x5
        if evento.get("IsNewEntry") and "Codex_Ent" in evento.get("Name", ""):
            nombre_bio = evento.get("Name_Localised", "una nueva forma de vida")
            hablar(f"¡Primer registro en el códice: {nombre_bio}! Bonus de primer descubridor.")
    elif tipo_evento == "FSSBodySignals":
        # Señales detectadas desde el FSS (aún sin mapear): aviso ligero si hay biología
        cuerpo = evento.get("BodyName", "")
        if cuerpo and cuerpo not in senales_bio_anunciadas:
            for s in evento.get("Signals", []):
                if "Biological" in s.get("Type", ""):
                    senales_bio_anunciadas.add(cuerpo)
                    n = s.get("Count", 0)
                    plural = "es" if n != 1 else ""
                    hablar(f"{cuerpo}: {n} señal{plural} biológica{'s' if n != 1 else ''}. Mapéelo con sondas para identificar los géneros.")
                    break
    elif tipo_evento == "SAASignalsFound":
        # Tras mapear con sondas: géneros biológicos concretos y su valor potencial
        generos = [g.get("Genus_Localised") or g.get("Genus", "") for g in evento.get("Genuses", [])]
        generos = [g for g in generos if g and not g.startswith("$")]
        if generos:
            cuerpo = evento.get("BodyName", "El planeta")
            mejores = []
            for g in generos:
                for gen, (lo, hi) in DB_EXOBIO_VALORES.items():
                    if gen in g.lower():
                        mejores.append(hi)
                        break
            valor = f" Valor potencial: hasta {_fmt_millones(max(mejores))} millones por planta." if mejores else ""
            texto = f"{cuerpo} mapeado: {len(generos)} género{'s' if len(generos) != 1 else ''} biológico{'s' if len(generos) != 1 else ''}: {', '.join(generos)}.{valor} Recomiendo aterrizar con el traje Artemis."
            estado_nave["estado"] = texto
            registrar_descubrimiento({"cuerpo": cuerpo, "tipo": "Biología: " + ", ".join(generos), "primicia": False})
            hablar(texto)
    elif tipo_evento == "ProspectedAsteroid":
        # Minería: el dron prospector revela el contenido del asteroide.
        # En modo pitidos, un tono corto sustituye a la voz salvo para el núcleo (lo mejor).
        pitidos = AJUSTES.get("mineria_pitidos")
        nucleo = evento.get("MotherlodeMaterial_Localised") or evento.get("MotherlodeMaterial")
        materiales = sorted(evento.get("Materials", []), key=lambda m: -m.get("Proportion", 0))
        contenido_alto = "High" in evento.get("Content", "")
        agotado = evento.get("Remaining", 100) < 100
        if agotado:
            _pitido_mineria("agotado") if pitidos else hablar("Asteroide ya explotado. Busque otro.")
        elif nucleo:
            # El núcleo siempre se anuncia por voz: es lo que no quieres perderte
            if pitidos:
                _pitido_mineria("nucleo")
            hablar(f"¡Objetivo de minería! Núcleo de {nucleo} detectado. Prepare los cargadores sísmicos.")
        elif materiales and (contenido_alto or materiales[0].get("Proportion", 0) >= 20):
            if pitidos:
                _pitido_mineria("alto")
            else:
                nombre_mat = materiales[0].get("Name_Localised") or materiales[0].get("Name", "material")
                hablar(f"Prospección: {nombre_mat} al {materiales[0].get('Proportion', 0):.0f} por ciento.")
        else:
            _pitido_mineria("nada") if pitidos else hablar("Asteroide sin interés.")
    elif tipo_evento == "Loadout":
        capacidad_carga[0] = evento.get("CargoCapacity", capacidad_carga[0])
        rango_salto_nave[0] = evento.get("MaxJumpRange", rango_salto_nave[0])
        fuel_cap = evento.get("FuelCapacity", {})
        if isinstance(fuel_cap, dict) and fuel_cap.get("Main"):
            capacidad_fuel[0] = fuel_cap["Main"]
        ship_id = (evento.get("Ship") or "").lower()  # nave en vivo si la cambias
        if ship_id:
            estado_nave["nave"] = NAVES_DICT.get(ship_id, evento.get("Ship_Localised", evento.get("Ship", estado_nave["nave"])))
    elif tipo_evento == "Cargo" and evento.get("Vessel", "Ship") == "Ship":
        total = evento.get("Count", 0)
        if capacidad_carga[0] > 0 and total >= capacidad_carga[0]:
            if not bodega_llena_avisada[0]:
                bodega_llena_avisada[0] = True
                hablar("Bodega de carga llena, comandante.")
        else:
            bodega_llena_avisada[0] = False
    elif tipo_evento == "Materials":
        # Foto completa del inventario (al iniciar sesión): resincroniza el conteo
        conteo_materiales.clear()
        for cat in ("Raw", "Manufactured", "Encoded"):
            for item in evento.get(cat, []):
                conteo_materiales[item.get("Name", "").lower()] = item.get("Count", 0)
    elif tipo_evento == "MaterialCollected":
        clave = evento.get("Name", "").lower()
        conteo_materiales[clave] = conteo_materiales.get(clave, 0) + evento.get("Count", 1)
        tope = cap_material(clave)
        if tope and conteo_materiales[clave] >= tope and clave not in materiales_tope_avisado:
            materiales_tope_avisado.add(clave)
            nombre = nombre_mostrar_material(clave, MATERIALES_DATOS[clave])
            hablar(f"{nombre} al máximo, {tope} unidades. Deje de recogerlo, comandante.")
    elif tipo_evento in ("MaterialDiscarded", "MaterialTrade"):
        # Al gastar/tirar material baja del tope: rearmamos el aviso para la próxima
        if tipo_evento == "MaterialDiscarded":
            clave = evento.get("Name", "").lower()
            conteo_materiales[clave] = max(0, conteo_materiales.get(clave, 0) - evento.get("Count", 0))
        else:
            pagado = evento.get("Paid", {})
            clave = (pagado.get("Material") or "").lower()
            if clave:
                conteo_materiales[clave] = max(0, conteo_materiales.get(clave, 0) - pagado.get("Quantity", 0))
        if clave and cap_material(clave) and conteo_materiales.get(clave, 0) < cap_material(clave):
            materiales_tope_avisado.discard(clave)
    elif tipo_evento == "Bounty":
        vales_sin_cobrar[0] += evento.get("TotalReward", evento.get("Reward", 0))
        if vales_sin_cobrar[0] >= UMBRAL_VALES and not vales_umbral_avisado[0]:
            vales_umbral_avisado[0] = True
            hablar(f"Lleva {vales_sin_cobrar[0] / 1000000:.1f} millones en vales sin cobrar. No muera sin canjearlos, comandante.")
    elif tipo_evento == "FactionKillBond":
        vales_sin_cobrar[0] += evento.get("Reward", 0)
        if vales_sin_cobrar[0] >= UMBRAL_VALES and not vales_umbral_avisado[0]:
            vales_umbral_avisado[0] = True
            hablar(f"Lleva {vales_sin_cobrar[0] / 1000000:.1f} millones en bonos de combate sin cobrar. Canjéelos pronto.")
    elif tipo_evento == "RedeemVoucher":
        vales_sin_cobrar[0] = 0
        vales_umbral_avisado[0] = False
    elif tipo_evento == "FSSSignalDiscovered":
        # Emisiones de Alta Calidad (para el farmeo de fabricados de Core Dynamics)
        nombre = evento.get("SignalName", "")
        localizado = (evento.get("SignalName_Localised") or "").lower()
        es_hge = "HighGradeEmissions" in nombre or "alta calidad" in localizado or "high grade" in localizado
        if es_hge:
            restante = evento.get("TimeRemaining")
            clave = round(restante / 300) if restante else nombre  # evita repetir la misma señal
            if clave not in hge_anunciadas:
                hge_anunciadas.add(clave)
                cola = ""
                if restante:
                    cola = f" Expira en unos {int(restante / 60)} minutos."
                texto = f"Emisión de Alta Calidad detectada en el sistema.{cola} Fabricados de Core Dynamics a la vista."
                estado_nave["estado"] = texto
                hablar(texto)
    elif tipo_evento == "Interdicted":
        # Nos han sacado de supercrucero: distinguir jugador real de NPC
        if evento.get("IsPlayer"):
            quien = evento.get("Interdictor", "un comandante")
            hablar(f"¡Alerta máxima! Le intercepta un jugador real, {quien}. Decida rápido: someterse o huir.")
        else:
            hablar("Interceptados por un NPC. Someterse o luchar, comandante.")
    elif tipo_evento == "Scanned" and evento.get("ScanType") == "Cargo":
        # Un NPC (posible pirata) nos escanea la carga: solo avisamos si llevamos algo
        ahora = time.time()
        if capacidad_carga[0] and ahora - ultimo_escaneo_carga[0] > 30:
            cargo = obtener_cargo()
            if sum(cargo.values()) > 0:
                ultimo_escaneo_carga[0] = ahora
                hablar("Nos están escaneando la carga. Posible pirata; prepárese para huir o defenderse.")
    elif tipo_evento == "CommitCrime":
        # Delito cometido (a veces sin querer): avisar al momento para que no pille de sorpresa
        tipo_delito = DELITOS.get(evento.get("CrimeType", "").lower(), evento.get("CrimeType", "delito"))
        faccion = evento.get("Faction", "")
        multa = evento.get("Fine", 0)
        recompensa = evento.get("Bounty", 0)
        if multa:
            multas_pendientes[faccion] = multas_pendientes.get(faccion, 0) + multa
            hablar(f"Atención: multa de {multa:,} créditos por {tipo_delito}, impuesta por {faccion}.")
        if recompensa:
            recompensas_sobre_mi[faccion] = recompensas_sobre_mi.get(faccion, 0) + recompensa
            hablar(f"¡Cuidado! {faccion} ha puesto una recompensa de {recompensa:,} créditos sobre usted por {tipo_delito}. Ahora es un objetivo legal.")
    elif tipo_evento == "PayFines":
        multas_pendientes.clear()
        hablar("Multas saldadas, comandante. Expediente limpio.")
    elif tipo_evento == "PayBounties":
        recompensas_sobre_mi.clear()
        hablar("Recompensas sobre usted saldadas. Vuelve a ser un ciudadano respetable.")
    elif tipo_evento in ("LoadGame", "ShipyardSwap"):
        # Nave y saldo en vivo: al cambiar de nave o reentrar en la partida
        ship_id = (evento.get("Ship") or "").lower()
        if ship_id:
            estado_nave["nave"] = NAVES_DICT.get(ship_id, evento.get("Ship_Localised", evento.get("Ship", estado_nave["nave"])))
        if "Credits" in evento:  # solo LoadGame trae el saldo total
            estado_nave["creditos"] = f"{evento['Credits'] / 1000000:.1f}M Créditos"
            estado_nave["creditos_num"] = evento["Credits"]

def monitorizar_journal():
    archivo_actual, f = None, None
    avisado = {"combustible_bajo": False, "sobrecalentamiento": False, "interdiccion": False}
    escudos_caidos_avisado = False
    deposito_lleno_avisado = False
    pie_avisado = {"oxigeno_bajo": False, "salud_baja": False, "temp_extrema": False}
    ultima_revision_misiones = 0.0
    misiones_avisadas = set()
    while True:
        try:
            mas_reciente = journal_mas_reciente()
            if mas_reciente and mas_reciente != archivo_actual:
                if f:
                    f.close()
                f = open(mas_reciente, 'r', encoding='utf-8', errors='ignore')
                if archivo_actual is None:
                    f.seek(0, os.SEEK_END)  # al arrancar, no repetir el historial
                archivo_actual = mas_reciente
                print(f"[Monitor] Siguiendo journal: {os.path.basename(mas_reciente)}")
            if f:
                for linea in f.readlines():  # solo devuelve lo escrito desde la última lectura
                    try:
                        procesar_evento_monitor(json.loads(linea))
                    except json.JSONDecodeError:
                        continue

            # Estado en tiempo real (Status.json): panel + avisos proactivos
            st = leer_status()
            if st:
                estado_nave["vuelo"] = st
                # (la interdicción se anuncia por el evento Interdicted, con detalle jugador/NPC)
                for clave, mensaje in [("combustible_bajo", "Aviso: nivel de combustible por debajo del 25 por ciento. Recomiendo repostar."),
                                       ("sobrecalentamiento", "¡Alerta! Sobrecalentamiento de la nave. Despliegue un disipador.")]:
                    if st[clave] and not avisado[clave]:
                        avisado[clave] = True
                        hablar(mensaje)
                    elif not st[clave]:
                        avisado[clave] = False
                # Escudos: solo alertamos en vuelo (acoplado o aterrizado el flag no es fiable)
                en_vuelo = not st["acoplado"] and not st["aterrizado"]
                if en_vuelo and not st["escudos"] and not escudos_caidos_avisado:
                    escudos_caidos_avisado = True
                    hablar("¡Alerta! Escudos caídos. Maniobras evasivas, comandante.")
                elif st["escudos"] and escudos_caidos_avisado:
                    escudos_caidos_avisado = False
                    hablar("Escudos restablecidos.")
                # Repostaje en estrella: avisar cuando el depósito principal se llena
                if st["recogiendo_fuel"] and capacidad_fuel[0] > 0:
                    if st["fuel_principal"] >= capacidad_fuel[0] - 0.1 and not deposito_lleno_avisado:
                        deposito_lleno_avisado = True
                        hablar("Depósito lleno, comandante. Puede continuar el salto.")
                elif not st["recogiendo_fuel"]:
                    deposito_lleno_avisado = False

                # Supervivencia A PIE (Odyssey): oxígeno, salud y temperatura extrema
                if st["a_pie"]:
                    if st["oxigeno_bajo"] and not pie_avisado["oxigeno_bajo"]:
                        pie_avisado["oxigeno_bajo"] = True
                        pct = f" al {st['oxigeno'] * 100:.0f} por ciento" if st["oxigeno"] >= 0 else ""
                        hablar(f"¡Oxígeno bajo{pct}, comandante! Busque atmósfera respirable o una consola de recarga.")
                    elif not st["oxigeno_bajo"]:
                        pie_avisado["oxigeno_bajo"] = False
                    if st["salud_baja"] and not pie_avisado["salud_baja"]:
                        pie_avisado["salud_baja"] = True
                        hablar("¡Salud crítica! Use un botiquín o repliéguese, comandante.")
                    elif not st["salud_baja"]:
                        pie_avisado["salud_baja"] = False
                    if (st["muy_frio"] or st["muy_calor"]) and not pie_avisado["temp_extrema"]:
                        pie_avisado["temp_extrema"] = True
                        cual = "calor" if st["muy_calor"] else "frío"
                        hablar(f"¡Temperatura extrema, {cual} peligroso! Su traje se está dañando.")
                    elif not st["muy_frio"] and not st["muy_calor"]:
                        pie_avisado["temp_extrema"] = False

                    # Radar de muestras de exobiología: avisar al alejarse lo suficiente
                    if (muestreo_exobio["genero"] and not muestreo_exobio["avisado"]
                            and st.get("latitud") is not None and st.get("radio_planeta")):
                        d = distancia_superficie(muestreo_exobio["lat"], muestreo_exobio["lon"],
                                                 st["latitud"], st["longitud"], st["radio_planeta"])
                        if d >= muestreo_exobio["distancia_req"]:
                            muestreo_exobio["avisado"] = True
                            siguiente = muestreo_exobio["num"] + 1
                            hablar(f"Distancia suficiente. Puede tomar la muestra {siguiente} de 3, comandante.")

            # Misiones a punto de caducar: revisión cada 2 minutos, solo con el juego en marcha
            if st and time.time() - ultima_revision_misiones > 120:
                ultima_revision_misiones = time.time()
                ahora = ahora_utc()
                for m in obtener_misiones():
                    if m.get("expira") and m["id"] not in misiones_avisadas:
                        restante = (m["expira"] - ahora).total_seconds()
                        if 0 < restante <= 3600:
                            misiones_avisadas.add(m["id"])
                            minutos = int(restante // 60)
                            hablar(f"Atención: la misión {m['nombre']} caduca en {minutos} minutos.")
        except Exception as e:
            log_error("Monitor del journal", e)
        time.sleep(1)

# --- EJECUCIÓN PRINCIPAL ---
if __name__ == "__main__":
    hilo_servidor = threading.Thread(target=iniciar_servidor, daemon=True)
    hilo_servidor.start()
    hilo_monitor = threading.Thread(target=monitorizar_journal, daemon=True)
    hilo_monitor.start()
    hilo_pregen = threading.Thread(target=pregenerar_frases, daemon=True)
    hilo_pregen.start()
    hilo_wake = threading.Thread(target=hilo_palabra_activacion, daemon=True)
    hilo_wake.start()

    # Capacidad de bodega inicial (para el aviso de "bodega llena" al minar/comerciar)
    evento_loadout = buscar_ultimo_evento(["Loadout"])
    if evento_loadout:
        capacidad_carga[0] = evento_loadout.get("CargoCapacity", 0)
        rango_salto_nave[0] = evento_loadout.get("MaxJumpRange", 0)
        _fc = evento_loadout.get("FuelCapacity", {})
        if isinstance(_fc, dict) and _fc.get("Main"):
            capacidad_fuel[0] = _fc["Main"]
    inicializar_conteo_materiales()  # base para el aviso de "material al máximo"
    inicializar_masacre()            # reconstruye el progreso de masacre de la sesión
    estado_nave["descubrimientos"] = [  # los hallazgos sobreviven a reinicios (desde el diario)
        {k: v for k, v in d.items() if k != "fecha"} for d in DIARIO["descubrimientos"][:30]
    ]

    ping_estadisticas()
    print("Iniciando protocolos del Copiloto...")
    print("Abre tu navegador en http://localhost:5000 para ver el panel.")

    sis, est, cmd, nave, creds, engs, rangos, mods = obtener_estado_nave()
    if cmd is None:
        print("[AVISO] No se encontraron journals de Elite Dangerous. ¿Has iniciado el juego alguna vez?")
        sis, est, cmd, nave, creds = "Desconocido", "Desconocida", "Comandante", "Desconocida", 0
        engs, mods = [], []
        rangos = {"Combate": 0, "Comercio": 0, "Exploración": 0}
    r_combate = nombre_rango("Combate", rangos["Combate"])
    r_comercio = nombre_rango("Comercio", rangos["Comercio"])
    r_exploracion = nombre_rango("Exploración", rangos["Exploración"])
    objetivo_pendiente = cargar_objetivo()

    estado_nave.update({
        "cmdr": cmd, "sistema": sis, "estacion": est, "estado": "Sistemas en línea. En espera de órdenes.",
        "nave": nave, "creditos": f"{creds / 1000000:.1f}M Créditos", "creditos_num": creds,
        "rango_combate": r_combate, "rango_combate_num": rangos["Combate"],
        "rango_comercio": r_comercio, "rango_comercio_num": rangos["Comercio"],
        "rango_exploracion": r_exploracion, "rango_exploracion_num": rangos["Exploración"],
        "rango_combate_prog": RANGO_PROGRESO["Combate"], "rango_comercio_prog": RANGO_PROGRESO["Comercio"],
        "rango_exploracion_prog": RANGO_PROGRESO["Exploración"],
        "objetivo": objetivo_pendiente if objetivo_pendiente else "Ninguno",
        "ingenieros_desbloqueados": engs, "modulos_nave": mods
    })

    briefing = (f"Bienvenido de nuevo, Comandante {cmd}. Su nave {nave} se encuentra estacionada en {est}, sistema {sis}. "
                f"Patrimonio: {creds / 1000000:.1f} millones de créditos. "
                f"Rangos: Combate {r_combate}, Comercio {r_comercio}, Exploración {r_exploracion}.")
    if objetivo_pendiente:
        briefing += f" Tiene un objetivo pendiente: {objetivo_pendiente}."
    hablar(briefing)

    try:
        while True:
            comando = escuchar_comandante()
            if comando != "":
                if ("dónde" in comando or "donde" in comando) and "nave" in comando:
                    # "¿dónde está mi nave?" — solo tiene sentido a pie, en superficie
                    st = leer_status()
                    if not posicion_nave["lat"]:
                        hablar("No tengo registrada la posición de aterrizaje de la nave. ¿Está aterrizada en un planeta?")
                    elif not (st and st.get("latitud") is not None and st.get("radio_planeta")):
                        hablar("Solo puedo localizar la nave cuando está usted a pie en la superficie.")
                    else:
                        d = distancia_superficie(st["latitud"], st["longitud"], posicion_nave["lat"], posicion_nave["lon"], st["radio_planeta"])
                        rumbo = rumbo_brujula(st["latitud"], st["longitud"], posicion_nave["lat"], posicion_nave["lon"])
                        if d < 50:
                            texto = "Su nave está justo aquí, a menos de 50 metros."
                        else:
                            dist_txt = f"{d/1000:.1f} kilómetros" if d >= 1000 else f"{d:.0f} metros"
                            texto = f"Su nave está a {dist_txt} al {rumbo}, comandante."
                        estado_nave["estado"] = texto
                        hablar(texto)
                elif "dónde" in comando and ("estamos" in comando or "estoy" in comando):
                    sistema, estacion, cmdr, nave, creds, engs, rangos, mods = obtener_estado_nave()
                    estado_nave.update({"cmdr": cmdr, "sistema": sistema, "estacion": estacion, "estado": "Ubicación verbalizada", "modulos_nave": mods, "ingenieros_desbloqueados": engs})
                    if estacion == "En el espacio profundo": hablar(f"Estamos en el espacio profundo, sector {sistema}.")
                    else: hablar(f"Estación actual: {estacion}, sistema: {sistema}.")
                elif "información" in comando and "sistema" in comando:
                    sistema, estacion, cmdr, nave, creds, engs, rangos, mods = obtener_estado_nave()
                    if sistema != "Desconocido":
                        info = obtener_info_sistema_local()
                        info_online = consultar_edsm(sistema)
                        if info_online:
                            info += " " + info_online
                        estado_nave["estado"] = info
                        hablar(f"Analizando sistema {sistema}. {info}")
                elif ("estado" in comando and ("vuelo" in comando or "informe" in comando)) or "situación" in comando:
                    st = leer_status()
                    if st:
                        texto = describir_estado_pie(st) if st["a_pie"] else describir_estado_vuelo(st)
                        estado_nave["estado"] = texto
                        hablar(texto)
                    else:
                        hablar("No hay telemetría disponible. ¿Está el juego en marcha?")
                elif "combustible" in comando or "repostar" in comando:
                    st = leer_status()
                    if st:
                        aviso = " ¡Nivel bajo, recomiendo repostar!" if st["combustible_bajo"] else ""
                        texto = f"Combustible principal: {st['fuel_principal']} toneladas. Reserva: {st['fuel_reserva']} toneladas.{aviso}"
                        ruta_info = info_ruta_navegacion()
                        if ruta_info and "clase" in ruta_info:
                            texto += " " + ruta_info
                        hablar(texto)
                    else:
                        hablar("No hay telemetría de combustible disponible.")
                elif ("comercial" in comando or "comercio" in comando) and ("ruta" in comando or "busca" in comando):
                    # "busca ruta comercial" -> bucle de compra/venta rentable (planner de Spansh)
                    sistema, estacion = estado_nave.get("sistema"), estado_nave.get("estacion")
                    if not sistema_referencia_actual() or not estacion or estacion in ("En el espacio profundo", "Desconocida", "Esperando..."):
                        hablar("Para calcular una ruta comercial necesito que esté acoplado en una estación.")
                    elif not capacidad_carga[0]:
                        hablar("Su nave no tiene bodega de carga. Difícil comerciar así, comandante.")
                    else:
                        hablar("Calculando ruta comercial rentable desde esta estación. Deme unos segundos.")
                        capital = estado_nave.get("creditos_num", 0) or 1000000
                        tramos = planificar_ruta_comercial(sistema, estacion, capital,
                                                           capacidad_carga[0], rango_salto_nave[0] or 20)
                        voz, panel, primer_destino = describir_ruta_comercial(tramos)
                        if voz:
                            estado_nave["estado"] = "RUTA COMERCIAL:\n" + panel
                            if primer_destino:
                                fijar_ruta(primer_destino, voz)
                            else:
                                hablar(voz)
                        else:
                            hablar("No he podido calcular una ruta comercial ahora mismo. Inténtelo de nuevo o desde otra estación.")
                elif "traza" in comando and "ruta" in comando:
                    # "traza ruta a [sistema]" -> plotter de la autopista de neutrones (Spansh)
                    destino = comando.split(" a ", 1)[1].strip(" ?.") if " a " in comando else ""
                    origen = sistema_referencia_actual()
                    if not destino:
                        hablar("Diga: traza ruta a, y el nombre del sistema de destino.")
                    elif not rango_salto_nave[0]:
                        hablar("No conozco el rango de salto de su nave. Súbase a ella y reintente.")
                    elif not origen:
                        hablar("No conozco nuestra posición actual.")
                    else:
                        hablar(f"Calculando ruta de neutrones hasta {destino}. Un momento.")
                        ruta = trazar_ruta_neutron(origen, destino, rango_salto_nave[0])
                        if ruta and len(ruta) > 1:
                            estado_nave["ruta_neutron"] = ruta
                            estado_nave["ruta_neutron_indice"] = 0
                            estado_nave["ruta_neutron_destino"] = destino
                            primero = ruta[1]
                            copiado = " Sistema copiado al portapapeles." if copiar_al_portapapeles(primero) else ""
                            total = len(ruta) - 1
                            estado_nave["estado"] = f"RUTA DE NEUTRONES a {destino}: {total} saltos.\nPróximo: {primero}"
                            hablar(f"Ruta trazada: {total} saltos de neutrones hasta {destino}. Primer salto: {primero}.{copiado} Le avisaré en cada sistema.")
                        else:
                            hablar(f"No he podido trazar una ruta de neutrones hasta {destino}. Verifique el nombre del sistema.")
                elif ("cancela" in comando or "cancelar" in comando) and "ruta" in comando:
                    if estado_nave.get("ruta_neutron"):
                        estado_nave["ruta_neutron"] = []
                        hablar("Ruta de neutrones cancelada.")
                    else:
                        hablar("No hay ninguna ruta de neutrones activa.")
                elif "distancia" in comando or ("lejos" in comando and ("está" in comando or "esta" in comando)):
                    destino = comando
                    for marca in ("distancia a ", "distancia hasta ", "distancia de ", "lejos está ", "lejos esta "):
                        if marca in comando:
                            destino = comando.split(marca, 1)[1]
                            break
                    destino = destino.strip(" ?.")
                    origen = sistema_referencia_actual()
                    if not origen:
                        hablar("No conozco nuestra posición actual.")
                    elif not destino or destino == comando:
                        hablar("Diga: a qué distancia está, y el nombre del sistema.")
                    else:
                        hablar("Consultando coordenadas galácticas. Un momento.")
                        d = distancia_entre(origen, destino)
                        if d is None:
                            hablar(f"No he podido calcular la distancia a {destino}. ¿El nombre es correcto?")
                        else:
                            aprox = f", unos {int(d / rango_salto_nave[0])} saltos" if rango_salto_nave[0] else ""
                            texto = f"{destino} está a {d:.0f} años luz de {origen}{aprox}."
                            estado_nave["estado"] = texto
                            hablar(texto)
                elif "precio" in comando or "cotiza" in comando or "mercado" in comando or ("cuánto" in comando and "aquí" in comando):
                    st = leer_status()
                    if not (st and st["acoplado"]):
                        hablar("Debe estar acoplado en una estación para consultar su mercado.")
                    else:
                        info = buscar_precio_mercado(comando)
                        if info:
                            estado_nave["estado"] = info
                            hablar(info)
                        else:
                            hablar("No encuentro esa mercancía en el mercado local. Pruebe con el nombre en español que aparece en el mercado de la estación.")
                elif "saltos" in comando or ("ruta" in comando and ("queda" in comando or "navegación" in comando or "destino" in comando)):
                    ruta_info = info_ruta_navegacion()
                    if ruta_info:
                        estado_nave["estado"] = ruta_info
                        hablar(ruta_info)
                    else:
                        hablar("No hay ninguna ruta trazada en el ordenador de navegación.")
                elif ("solicita" in comando or "permiso" in comando or "pide" in comando) and ("aterriza" in comando or "atraque" in comando or "acoplar" in comando or "atracar" in comando):
                    solicitar_atraque()
                elif "masacre" in comando or "matanza" in comando:
                    voz, panel = informe_masacre()
                    if panel:
                        estado_nave["estado"] = "MISIONES DE MASACRE:\n" + panel
                    hablar(voz)
                elif ("minería" in comando or "mineria" in comando or "minado" in comando) and "pitido" not in comando:
                    texto = informe_mineria()
                    estado_nave["estado"] = texto
                    hablar(texto)
                elif "misiones" in comando or "misión" in comando:
                    misiones = obtener_misiones()
                    if not misiones:
                        hablar("No hay misiones activas en el registro.")
                    else:
                        texto_panel = ""
                        for m in misiones:
                            linea = f"  - {m['nombre']}"
                            if m['destino']: linea += f" -> {m['destino']}"
                            if m['recompensa']: linea += f" ({m['recompensa']:,} Cr)"
                            texto_panel += linea + "\n"
                        estado_nave["estado"] = f"MISIONES ACTIVAS ({len(misiones)}):\n{texto_panel}"
                        recompensa_total = sum(m['recompensa'] for m in misiones)
                        voz = f"Tiene {len(misiones)} misiones activas"
                        if recompensa_total:
                            voz += f", con una recompensa total de {recompensa_total / 1000000:.1f} millones de créditos"
                        hablar(voz + ". Detalles en el panel visual.")
                elif "multa" in comando:
                    deuda = sum(multas_pendientes.values()) + sum(recompensas_sobre_mi.values())
                    if "dónde" in comando or "donde" in comando or "pagar" in comando or "pago" in comando:
                        referencia = sistema_referencia_actual()
                        if not referencia:
                            hablar("No conozco nuestra posición actual.")
                        else:
                            hablar("Buscando Factores Interestelares cercanos. Un momento.")
                            resultado = buscar_factores_cercanos(referencia)
                            if resultado:
                                extra = f" Debe {deuda:,} créditos." if deuda else ""
                                fijar_ruta(resultado, f"Los Factores Interestelares más cercanos están en {resultado['estacion']}, sistema {resultado['sistema']}, a {resultado['saltos']}.{extra} Recuerde: cobran un recargo del 25 por ciento.")
                            else:
                                hablar("No he podido consultar la red. Busque una estación en un sistema de seguridad baja: suelen tener Factores Interestelares.")
                    elif deuda > 0:
                        detalle = ", ".join(f"{f}: {c:,}" for f, c in list(multas_pendientes.items())[:4] if f)
                        texto = f"Debe {deuda:,} créditos en multas de esta sesión." + (f" Desglose: {detalle}." if detalle else "")
                        estado_nave["estado"] = texto
                        hablar(texto)
                    else:
                        hablar("No tiene multas registradas en esta sesión. Si arrastra multas antiguas, pregúnteme dónde pagarlas.")
                elif "sin cobrar" in comando or "sin canjear" in comando or ("vales" in comando or "bonos" in comando) and "cobr" in comando:
                    if vales_sin_cobrar[0] <= 0:
                        hablar("No tiene vales pendientes registrados en esta sesión.")
                    else:
                        texto = f"Lleva {vales_sin_cobrar[0] / 1000000:.2f} millones de créditos en vales sin cobrar. Canjéelos en Contactos o en un Intermediario."
                        estado_nave["estado"] = texto
                        hablar(texto)
                elif "peligroso" in comando or "peligro" in comando or "seguro" in comando:
                    referencia = sistema_referencia_actual()
                    if not referencia:
                        hablar("No conozco nuestra posición actual.")
                    else:
                        hablar("Analizando registros de combate del sistema. Un momento.")
                        info = consultar_peligro(referencia)
                        if info:
                            estado_nave["estado"] = f"Análisis de peligrosidad de {referencia}:\n{info}"
                            hablar(f"Análisis de {referencia}. {info}")
                        else:
                            hablar("No hay datos de actividad hostil disponibles para este sistema.")
                elif comando.startswith("consulta") or comando.startswith("pregunta"):
                    pregunta = comando.replace("consulta", "", 1).replace("pregunta", "", 1).strip()
                    if not pregunta:
                        hablar("Formule su consulta después de la palabra consulta.")
                    else:
                        hablar("Procesando consulta en el enlace de datos.")
                        respuesta_ia = consultar_ia(pregunta)
                        estado_nave["estado"] = f"CONSULTA: {pregunta}\n\n{respuesta_ia}"
                        hablar(respuesta_ia)
                elif "progresión" in comando or "progreso" in comando or "fase" in comando:
                    sistema, estacion, cmdr, nave, creds, engs, rangos, mods = obtener_estado_nave()
                    analisis = analizar_progresion(rangos, engs)
                    estado_nave["estado"] = analisis
                    hablar(analisis)
                elif "estadísticas" in comando or "estadisticas" in comando or "carrera" in comando or "hoja de servicio" in comando or "trayectoria" in comando:
                    stats = estadisticas_carrera()
                    if stats:
                        estado_nave["estado"] = stats
                        hablar(stats)
                    else:
                        hablar("No he podido leer sus estadísticas de carrera del registro.")
                elif ("semana" in comando or "diario" in comando or "bitácora" in comando or "bitacora" in comando
                      or "cómo fue" in comando or "cómo ha ido" in comando or "qué tal la" in comando):
                    dias = 30 if "mes" in comando else 7
                    resumen = resumen_periodo(dias)
                    if resumen:
                        estado_nave["estado"] = resumen
                        hablar(resumen)
                    else:
                        hablar(f"No hay sesiones registradas en el diario de los últimos {dias} días.")
                elif "anota" in comando and "objetivo" in comando:
                    hablar("Listo para anotar. Diga su objetivo ahora.")
                    nuevo_objetivo = escuchar_comandante()
                    if nuevo_objetivo:
                        guardar_objetivo(nuevo_objetivo)
                        hablar("Objetivo guardado.")
                    else:
                        hablar("Cancelando anotación.")
                elif "borrar" in comando and "objetivo" in comando:
                    guardar_objetivo("")
                    hablar("Objetivo borrado.")
                elif "recuérdame" in comando or "recuerdame" in comando or ("recordatorio" in comando and " en " in comando):
                    confirmacion = crear_recordatorio(comando)
                    if confirmacion:
                        estado_nave["estado"] = confirmacion
                        hablar(confirmacion)
                    else:
                        hablar("No he entendido el tiempo. Diga, por ejemplo: recuérdame en 20 minutos comprobar el mercado.")
                elif "qué me falta" in comando or "que me falta" in comando or "receta" in comando or "materiales para" in comando or "plano de" in comando:
                    # Asistente de ingeniería: "¿qué me falta para [plano] grado N?"
                    fdname = buscar_plano_por_voz(comando)
                    if not fdname:
                        hablar("No he reconocido ese plano. Pruebe con: propulsores sucios, hipermotor de largo alcance, "
                               "escudo reforzado, planta blindada, arma sobrecargada, blindaje pesado, entre otros.")
                    else:
                        grado = grado_de_comando(comando)
                        analisis = analizar_plano(fdname, grado)
                        if not analisis:
                            hablar("No tengo la receta de ese plano.")
                        elif not analisis["faltan"]:
                            texto = f"Tiene todos los materiales para {analisis['nombre']} hasta grado {grado}. ¡A ingenierizar!"
                            estado_nave["estado"] = texto
                            hablar(texto)
                        else:
                            faltan = analisis["faltan"]
                            # Voz: cuántos y los primeros; panel: la lista entera
                            lineas = [f"{x['faltan']} de {x['nombre']} ({x['categoria']})" for x in faltan]
                            estado_nave["estado"] = (f"FALTA para {analisis['nombre']} grado {grado} "
                                                     f"(mínimo 1 tirada por grado):\n- " + "\n- ".join(lineas))
                            resumen_voz = "; ".join(lineas[:5])
                            cola = "" if len(faltan) <= 5 else f", y {len(faltan) - 5} materiales más en el panel"
                            cats = set(x["categoria"] for x in faltan)
                            pista = ""
                            if "Crudo" in cats: pista += " Los crudos, en HIP 36601 o comerciantes."
                            if "Codificado" in cats: pista += " Los codificados, en el accidente de Jameson."
                            if "Fabricado" in cats: pista += " Los fabricados, en Emisiones de Alta Calidad."
                            hablar(f"Para {analisis['nombre']} grado {grado} le falta: {resumen_voz}{cola}.{pista} "
                                   "Recuerde: es el mínimo de una tirada por grado; necesitará varias.")
                elif "farmeo" in comando or "farmear" in comando or "farmea" in comando:
                    # Guía de farmeo personal: "cómo farmeo [datos/compuestos/materias primas]"
                    categoria_farmeo = None
                    for cat, datos_f in DB_FARMEO.items():
                        if any(p in comando for p in datos_f["palabras"]):
                            categoria_farmeo = cat
                            break
                    if categoria_farmeo:
                        datos_f = DB_FARMEO[categoria_farmeo]
                        recordatorio = "" if categoria_farmeo.startswith("Guardián") else " Recuerde: cada recogida da tres unidades y no ocupa bodega."
                        texto = datos_f["metodo"] + recordatorio
                        if datos_f["destino"]:
                            fijar_ruta(datos_f["destino"], texto)
                        else:
                            estado_nave["estado"] = texto
                            hablar(texto)
                    elif "guardián" in comando or "guardian" in comando or "guardianes" in comando:
                        hablar("Para Guardianes tengo dos rutas: planos de armas y planos de módulos. "
                               "Diga: farmear armas Guardián, o farmear módulos Guardián.")
                    else:
                        resumen_farmeo = ("Rutas de farmeo disponibles: datos codificados en el accidente de Jameson, "
                                          "compuestos fabricados en Emisiones de Alta Calidad de la Federación, "
                                          "materias primas en HIP 36601, y tecnología Guardián. "
                                          "Especifique: farmear datos, compuestos, materias primas, armas Guardián o módulos Guardián.")
                        estado_nave["estado"] = resumen_farmeo
                        hablar(resumen_farmeo)
                elif "materiales" in comando and "comerciante" not in comando or "inventario" in comando:
                    voz_texto, panel_texto = obtener_inventario()
                    estado_nave["estado"] = "Mostrando inventario en el panel..."
                    estado_nave["inventario"] = panel_texto
                    hablar(f"Inventario actual. Tiene: {voz_texto} Detalles en el panel visual.")
                elif ("informe" in comando or "lista" in comando) and ("ingenieros" in comando or "odyssey" in comando or "a pie" in comando):
                    if "odyssey" in comando or "a pie" in comando or "traje" in comando:
                        estado_nave["estado"] = "He desplegado el informe de ingenieros de Odyssey en su panel visual."
                        hablar("He desplegado la base de datos de ingenieros de a pie en su panel visual.")
                    else:
                        estado_nave["estado"] = "He desplegado el informe de ingenieros en su panel visual."
                        hablar("He desplegado la base de datos de ingenieros en su panel visual.")
                elif "comerciante" in comando:
                    # "busca comerciante de [crudos/fabricados/codificados]" -> Spansh en tiempo real
                    if "crudo" in comando or "cruda" in comando: categoria = "Crudo"
                    elif "fabricado" in comando: categoria = "Fabricado"
                    elif "codificado" in comando or "dato" in comando: categoria = "Codificado"
                    else: categoria = None
                    if not categoria:
                        hablar("Especifique el tipo: comerciante de crudos, fabricados o codificados.")
                    else:
                        referencia = sistema_referencia_actual()
                        if not referencia:
                            hablar("No conozco nuestra posición actual, no puedo calcular distancias.")
                        else:
                            hablar(f"Consultando la red galáctica. Un momento.")
                            resultado = buscar_comerciante_cercano(categoria, referencia)
                            if resultado:
                                fijar_ruta(resultado, f"El {resultado['item']} más cercano está en {resultado['estacion']}, sistema {resultado['sistema']}, a {resultado['saltos']}. Ruta disponible en el panel.")
                            else:
                                hablar(f"No he podido consultar la red. {GUIA_COMERCIANTES.get(categoria, '')}")
                elif "ruta" in comando or "desbloquear" in comando:
                    encontrado = buscar_ingeniero(comando)
                    if not encontrado:
                        # "ruta" a secas (sin ingeniero): informar de la ruta trazada si la hay
                        ruta_info = info_ruta_navegacion() if "desbloquear" not in comando else None
                        if ruta_info:
                            estado_nave["estado"] = ruta_info
                            hablar(ruta_info)
                        else:
                            hablar("No he reconocido a ese ingeniero. Pruebe con su nombre o apellido.")
                    else:
                        clave_ing, datos_ing = encontrado
                        nombre_ing = clave_ing.title()
                        desb = datos_ing["desbloqueo"]
                        destino_base = {"sistema": datos_ing["sistema"], "estacion": datos_ing["base"]}

                        aviso_confianza = ""
                        if desb["confianza"] == "disputado":
                            aviso_confianza = f" Aviso: {desb.get('nota', 'los requisitos exactos están en disputa entre fuentes, verifíquelo en el juego.')}"
                        cond_previa = datos_ing.get("condicion_previa")
                        if cond_previa and cond_previa["confianza"] != "alta":
                            aviso_confianza += f" También se menciona una condición previa no confirmada: {cond_previa['texto']}"

                        if desb["tipo"] in ("creditos", "creditos_bono_recompensa"):
                            tipo_texto = "bonos de recompensa" if desb["tipo"] == "creditos_bono_recompensa" else "créditos"
                            destino = dict(destino_base, item=f"Desbloqueo: {nombre_ing}", saltos="Variable")
                            fijar_ruta(destino, f"{nombre_ing} pide {desb['cantidad_creditos']:,} {tipo_texto}. Diríjase a {datos_ing['base']}, sistema {datos_ing['sistema']}.{aviso_confianza}")

                        elif desb["tipo"] == "disputado":
                            hablar(f"Los requisitos de desbloqueo de {nombre_ing} no están confirmados con seguridad. {desb.get('nota', '')} Se encuentra en {datos_ing['base']}, sistema {datos_ing['sistema']}.")

                        elif desb["tipo"] in ("mision", "reputacion", "viaje", "venta_datos", "referidos_combinados", "no_verificado"):
                            # Ingeniero de Odyssey (traje/arma): desbloqueo por misión, reputación o venta de
                            # datos a un camarero, no por entregar mercancía. Se lee tal cual la descripción.
                            texto = f"{nombre_ing}, en {datos_ing['base']}, sistema {datos_ing['sistema']}. Requisito: {desb['descripcion']}"
                            referido = datos_ing.get("referido_de")
                            if referido and referido.get("requisito"):
                                texto += f" También se menciona un pago inicial de: {referido['requisito']}."
                            if desb["tipo"] == "no_verificado":
                                texto += " Aviso: este requisito no está confirmado con una fuente fiable, verifíquelo en el juego."
                            elif aviso_confianza:
                                texto += aviso_confianza
                            destino = dict(destino_base, item=f"Desbloqueo: {nombre_ing}", saltos="Variable")
                            fijar_ruta(destino, texto)

                        elif desb["tipo"] == "material_ingenieria":
                            # Material del inventario de ingeniería (no de carga): se consigue explorando/escaneando
                            # y se intercambia en un Comerciante de Materiales, no se compra en un mercado.
                            categoria = desb["categoria_materia"]
                            referencia = sistema_referencia_actual()
                            resultado = buscar_comerciante_cercano(categoria, referencia) if referencia else None
                            texto = f"{nombre_ing} pide {desb['cantidad']} de {desb['nombre_es']} ({categoria}, no se compra: se consigue jugando). "
                            if resultado:
                                texto += f"El {resultado['item']} más cercano para intercambiar está en {resultado['estacion']}, sistema {resultado['sistema']}. "
                            texto += f"Después vuele a {datos_ing['base']}, sistema {datos_ing['sistema']}.{aviso_confianza}"
                            if resultado:
                                fijar_ruta(resultado, texto)
                            else:
                                hablar(texto)

                        else:  # "material" = mercancía de carga, comprable en un mercado
                            cargo_actual = obtener_cargo()
                            cantidad_actual = cargo_actual.get(desb.get("commodity_simbolo", ""), 0)
                            if cantidad_actual >= desb["cantidad"]:
                                destino = dict(destino_base, item=f"Desbloqueo: {nombre_ing}", saltos="Variable")
                                fijar_ruta(destino, f"Ya tiene {desb['cantidad']} de {desb['nombre_es']}. Diríjase a {datos_ing['base']}, sistema {datos_ing['sistema']} para hablar con {nombre_ing}.{aviso_confianza}")
                            else:
                                referencia = sistema_referencia_actual()
                                destino_compra = buscar_mercancia_cercana(desb["commodity_en"], referencia) if referencia else None
                                faltan = desb["cantidad"] - cantidad_actual
                                if destino_compra:
                                    destino = {"item": desb["nombre_es"], "sistema": destino_compra["sistema"], "estacion": destino_compra["estacion"], "saltos": destino_compra["saltos"]}
                                    fijar_ruta(destino, f"Faltan {faltan} de {desb['nombre_es']}. El punto de venta más cercano es {destino_compra['estacion']}, sistema {destino_compra['sistema']}, a {destino_compra['saltos']}. Después vuele a {datos_ing['base']}, sistema {datos_ing['sistema']}.{aviso_confianza}")
                                else:
                                    hablar(f"Faltan {faltan} de {desb['nombre_es']}. No he podido consultar la red para localizar dónde comprarlo. Después vuele a {datos_ing['base']}, sistema {datos_ing['sistema']}.{aviso_confianza}")

                # --- VENTAS: estación más cercana que COMPRA la mercancía (minería/comercio) ---
                elif ("vendo" in comando or "vender" in comando) and ("carga" in comando or "cargamento" in comando or "bodega" in comando or "todo" in comando):
                    # "¿dónde vendo la carga?" -> analiza la bodega y busca UNA estación que lo compre todo
                    referencia = sistema_referencia_actual()
                    if not referencia:
                        hablar("No conozco nuestra posición actual, no puedo calcular distancias.")
                    else:
                        hablar("Analizando la bodega y consultando mercados. Un momento.")
                        texto, destino = vender_carga_completa(referencia)
                        if destino:
                            fijar_ruta(destino, texto)
                        else:
                            estado_nave["estado"] = texto
                            hablar(texto)
                elif "vendo" in comando or "vender" in comando:
                    encontrado = buscar_mercancia(comando)
                    if not encontrado:
                        hablar("No reconozco esa mercancía. Pruebe con minerales de minería como platino, painita u ópalos, o mercancías comunes. O diga: dónde vendo la carga, para venderlo todo.")
                    else:
                        nombre_dicho, nombre_en = encontrado
                        referencia = sistema_referencia_actual()
                        if not referencia:
                            hablar("No conozco nuestra posición actual, no puedo calcular distancias.")
                        else:
                            hablar("Consultando mercados galácticos. Un momento.")
                            destino_venta = buscar_venta_cercana(nombre_en, referencia)
                            if destino_venta:
                                destino = {"item": f"Vender: {nombre_dicho}", "sistema": destino_venta["sistema"],
                                           "estacion": destino_venta["estacion"], "saltos": destino_venta["saltos"]}
                                fijar_ruta(destino, f"La estación más cercana que compra {nombre_dicho} es {destino_venta['estacion']}, sistema {destino_venta['sistema']}, a {destino_venta['saltos']}. Ruta en el panel.")
                            else:
                                hablar(f"No he encontrado demanda de {nombre_dicho} cerca, o no he podido consultar la red.")

                # --- COMPRAS: primero online (Spansh), con base local como respaldo ---
                elif "compro" in comando or "comprar" in comando or "dónde hay" in comando:
                    # 1º: ¿es un MÓDULO de la nave? (FSD, planta de energía, recogedor...)
                    modulo = detectar_modulo(comando)
                    if modulo:
                        nombre_dicho, nombre_en, clase, letra = modulo
                        referencia = sistema_referencia_actual()
                        if not referencia:
                            hablar("No conozco nuestra posición actual, no puedo calcular distancias.")
                        else:
                            detalle = (f" clase {clase}" if clase else "") + (f" {letra}" if letra else "")
                            hablar(f"Buscando {nombre_dicho}{detalle} en los astilleros cercanos. Un momento.")
                            destino_mod = buscar_modulo_cercano(nombre_en, clase, letra, referencia)
                            if destino_mod:
                                destino = {"item": f"Módulo: {nombre_dicho}{detalle}", "sistema": destino_mod["sistema"],
                                           "estacion": destino_mod["estacion"], "saltos": destino_mod["saltos"]}
                                fijar_ruta(destino, f"El {nombre_dicho}{detalle} más cercano se vende en {destino_mod['estacion']}, sistema {destino_mod['sistema']}, a {destino_mod['saltos']}. Ruta en el panel.")
                            else:
                                hablar(f"No he encontrado {nombre_dicho}{detalle} cerca, o no he podido consultar la red. Pruebe sin especificar clase o calidad.")
                        continue
                    item_encontrado = None
                    comando_palabras = set(comando.split())
                    for nombre_db in DB_ESTACIONES.keys():
                        palabras = [p for p in nombre_db.split() if len(p) > 3]
                        if any(p in comando_palabras for p in palabras):
                            item_encontrado = nombre_db
                            break

                    if item_encontrado:
                        est_data = DB_ESTACIONES[item_encontrado]
                        destino_online = None
                        if est_data.get("commodity_en"):
                            referencia = sistema_referencia_actual()
                            if referencia:
                                hablar("Consultando mercados galácticos. Un momento.")
                                destino_online = buscar_mercancia_cercana(est_data["commodity_en"], referencia)
                        if destino_online:
                            destino = {"item": est_data['item'], "sistema": destino_online['sistema'], "estacion": destino_online['estacion'], "saltos": destino_online['saltos']}
                            fijar_ruta(destino, f"Punto de venta más cercano de {est_data['item']}: {destino_online['estacion']}, sistema {destino_online['sistema']}, a {destino_online['saltos']}. Ruta en el panel.")
                        else:
                            fijar_ruta(est_data, f"Para comprar {est_data['item']}, diríjase al sistema {est_data['sistema']}, estación {est_data['estacion']}. Ruta en el panel.")
                    else:
                        encontrado = buscar_material(comando)
                        if encontrado:
                            clave, datos = encontrado
                            nombre = nombre_mostrar_material(clave, datos)
                            cat = datos["categoria"]
                            referencia = sistema_referencia_actual()
                            resultado = buscar_comerciante_cercano(cat, referencia) if referencia else None
                            if resultado:
                                fijar_ruta(resultado, f"El {nombre} es un material {cat}: se intercambia, no se compra. El {resultado['item']} más cercano está en {resultado['estacion']}, sistema {resultado['sistema']}, a {resultado['saltos']}.")
                            else:
                                guia = GUIA_COMERCIANTES.get(cat, "")
                                hablar(f"El {nombre} es un material {cat}, no se compra con créditos. Debe visitarlo en un {guia} e intercambiarlo por otros materiales que ya tenga.")
                        else:
                            hablar("No tengo ese artículo en mi base de datos. Recuerde que los materiales genéricos se intercambian en los Comerciantes de Materiales según su categoría.")

                elif "buscar" in comando:
                    encontrado = buscar_material(comando)
                    if encontrado:
                        clave, datos = encontrado
                        nombre = nombre_mostrar_material(clave, datos)
                        info = f"Material {datos['categoria']} de grado {datos['grado']}"
                        if datos.get("grupo_es"):
                            info += f", categoría {datos['grupo_es']}"
                        info += "."
                        estado_nave["estado"] = f"Búsqueda: {nombre}\n{info}"
                        hablar(f"Buscando información de {nombre}. {info}")
                    else:
                        hablar("No he reconocido ese material. Pruebe con su nombre en español o inglés.")
                elif "nave" in comando and ("ingeniería" in comando or "estado" in comando):
                    sistema, estacion, cmdr, nave, creds, engs, rangos, mods = obtener_estado_nave()
                    estado_nave["modulos_nave"] = mods
                    estado_nave["ingenieros_desbloqueados"] = engs
                    if not mods:
                        hablar("No hay módulos ingenierizados en su nave actual.")
                    else:
                        hablar(f"Tiene {len(mods)} módulos ingenierizados. Detalles en el panel visual.")
                        estado_nave["estado"] = "Mostrando estado de ingeniería de la nave en el panel..."
                elif "comandos" in comando or "ayuda" in comando:
                    cmds = ("Puede decirme: dónde estamos, información del sistema, es peligroso el sistema, estado de vuelo, combustible, "
                            "cuántos saltos quedan, qué misiones tengo, analizar progresión, listar materiales, buscar [material], "
                            "ruta para [ingeniero] (de nave o de Odyssey), informe de ingenieros de Odyssey, "
                            "dónde compro [item o módulo], dónde vendo [mercancía], dónde vendo la carga, busca ruta comercial, "
                            "informe de minería, progreso de masacre, busca comerciante de [crudos/fabricados/codificados], "
                            "cómo farmeo [datos/compuestos/materias primas/armas o módulos Guardián], traza ruta a [sistema], "
                            "a qué distancia está [sistema], precio de [mercancía] aquí, recuérdame en [N] minutos [texto], "
                            "cuánto llevo sin cobrar, cuántas multas tengo, dónde pago las multas, cómo fue la semana, "
                            "dónde está mi nave (a pie), mis estadísticas de carrera, qué me falta para [plano] grado N, "
                            "solicitar aterrizaje (cerca de una estación), estado de la nave, consulta [pregunta libre a la IA], "
                            "apagar (incluye resumen de la sesión). O maniobras: tren de aterrizaje, luces, armas, mapa. "
                            "Consejo: si hablo demasiado, pulse la tecla de hablar para cortarme.")
                    estado_nave["estado"] = cmds
                    hablar("He mostrado la lista de comandos en su panel visual.")
                else:
                    accion_encontrada = False
                    for accion, tecla in ACCIONES_JUEGO.items():
                        if accion in comando:
                            enviar_tecla(tecla)  # scancode: Elite ignora el envío normal
                            estado_nave["estado"] = f"Maniobra ejecutada: {accion.capitalize()}"
                            hablar(f"Ejecutando: {accion}.")
                            accion_encontrada = True
                            break
                    if not accion_encontrada:
                        if "apagar" in comando or "salir" in comando:
                            estado_nave["estado"] = "Apagando sistemas..."
                            stats = estadisticas_sesion()
                            registrar_sesion(stats)  # guarda la sesión en el diario persistente
                            respaldar_datos_personales()  # copia de seguridad de lo tuyo
                            partes = _frases_stats(stats)
                            if partes:
                                hablar("Resumen de la sesión: " + ". ".join(partes) + ".")
                            hablar("Apagando sistemas. Hasta pronto.")
                            break
    except KeyboardInterrupt:
        print("\nCerrando conexión manualmente...")
        print("Sistemas apagados. ¡Hasta la próxima, Comandante!")
