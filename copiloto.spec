# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec para Copiloto Elite
# Build: pyinstaller copiloto.spec

a = Analysis(
    ['leer_ubicacion.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('panel.html',                    '.'),
        ('config.json',                   '.'),
        ('ingenieros_datos.json',         '.'),
        ('ingenieros_odyssey_datos.json', '.'),
        ('materiales_datos.json',         '.'),
        ('planos_datos.json',             '.'),
    ],
    hiddenimports=[
        'pyttsx3.drivers',
        'pyttsx3.drivers.sapi5',
        'pyttsx3.drivers.nsss',
        'pyttsx3.drivers.espeak',
        'anthropic',
        'pyperclip',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['vosk', 'faster_whisper'],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='CopilotoElite',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    uac_admin=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    name='CopilotoElite',
    contents_directory='.',
)
