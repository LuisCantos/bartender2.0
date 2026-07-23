"""Generador de iconos SVG/PNG para las bebidas del menú (touch_ui.py).

Herramienta de UNA SOLA VEZ para el autor de los iconos — NO es una dependencia
en tiempo de ejecución de MIA ni del Raspberry Pi. Los SVG quedan como fuente
editable en este mismo folder; los PNG (ya rasterizados) son los que carga
touch_ui.py, usando el soporte nativo de PNG de Tkinter/Tk 8.6 — así el Pi
no necesita ninguna librería nueva para mostrarlos.

Requiere `pip install cairosvg` (solo en la máquina donde generes/edites los
iconos, no en el Pi). Vuelve a correr este script si cambias algún SVG.
"""
import os

try:
    import cairosvg
except ImportError:
    raise SystemExit(
        "Este script es solo para (re)generar los PNG a partir de los SVG.\n"
        "Instala temporalmente la herramienta con: pip install cairosvg"
    )

HERE = os.path.dirname(__file__)
SIZE = 128  # px, se muestra a 64x64 en touch_ui.py (subsample(2), 2x para que se vea nítido)

STROKE = "#f5f5f7"
STROKE_OPACITY = "0.85"


def _highball_glass():
    """Vaso alto (Gin & Tonic, Cuba Libre, Destornillador, Tequila Sunrise)."""
    return "M 36 18 L 84 18 L 76 122 Q 76 128 70 128 L 50 128 Q 44 128 44 122 Z"


def _rocks_glass():
    """Vaso bajo/ancho (Whisky Cola)."""
    return "M 26 56 L 94 56 L 87 122 Q 87 128 81 128 L 39 128 Q 33 128 33 122 Z"


def _liquid_clip(glass_path, clip_id):
    return f'<clipPath id="{clip_id}"><path d="{glass_path}"/></clipPath>'


def _ice_cube(x, y, size=14, rotation=0):
    return (
        f'<rect x="{x}" y="{y}" width="{size}" height="{size}" rx="3" '
        f'fill="#ffffff" fill-opacity="0.28" stroke="#ffffff" stroke-opacity="0.5" '
        f'transform="rotate({rotation} {x + size / 2} {y + size / 2})"/>'
    )


def _bubble(cx, cy, r=2.4):
    return f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#ffffff" fill-opacity="0.5"/>'


def _lime_wedge(cx, cy):
    return f'''
    <g transform="translate({cx} {cy}) rotate(-25)">
      <path d="M -14 0 A 14 14 0 0 1 14 0 Z" fill="#f2f5e6"/>
      <path d="M -14 0 A 14 14 0 0 1 14 0 Z" fill="none" stroke="#4c7a1f" stroke-width="2"/>
      <path d="M -9 0 A 9 9 0 0 1 9 0 Z" fill="#a8d15a"/>
      <line x1="0" y1="0" x2="0" y2="-8" stroke="#7fae3d" stroke-width="1"/>
      <line x1="-6" y1="-1" x2="-3" y2="-7" stroke="#7fae3d" stroke-width="1"/>
      <line x1="6" y1="-1" x2="3" y2="-7" stroke="#7fae3d" stroke-width="1"/>
    </g>'''


def _orange_wedge(cx, cy):
    return f'''
    <g transform="translate({cx} {cy}) rotate(-25)">
      <path d="M -14 0 A 14 14 0 0 1 14 0 Z" fill="#ffe3ad"/>
      <path d="M -14 0 A 14 14 0 0 1 14 0 Z" fill="none" stroke="#c9781f" stroke-width="2"/>
      <path d="M -9 0 A 9 9 0 0 1 9 0 Z" fill="#f5a623"/>
      <line x1="0" y1="0" x2="0" y2="-8" stroke="#e08b1a" stroke-width="1"/>
      <line x1="-6" y1="-1" x2="-3" y2="-7" stroke="#e08b1a" stroke-width="1"/>
      <line x1="6" y1="-1" x2="3" y2="-7" stroke="#e08b1a" stroke-width="1"/>
    </g>'''


def _svg(body, defs=""):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 140" width="{SIZE}" height="{SIZE}">
<defs>{defs}</defs>
{body}
</svg>'''


def gin_tonic():
    glass = _highball_glass()
    clip = _liquid_clip(glass, "clipGT")
    body = f'''
    {clip}
    <g clip-path="url(#clipGT)">
      <rect x="30" y="42" width="60" height="90" fill="#dff3e6" fill-opacity="0.55"/>
      {_bubble(52, 60)}{_bubble(64, 80)}{_bubble(56, 100)}{_bubble(70, 55)}{_bubble(60, 115)}
    </g>
    <path d="{glass}" fill="none" stroke="{STROKE}" stroke-opacity="{STROKE_OPACITY}" stroke-width="3"/>
    {_lime_wedge(80, 24)}
    '''
    return _svg(body)


def cuba_libre():
    glass = _highball_glass()
    clip = _liquid_clip(glass, "clipCL")
    body = f'''
    {clip}
    <g clip-path="url(#clipCL)">
      <rect x="30" y="46" width="60" height="86" fill="#3b2410"/>
      {_bubble(52, 62, 2)}{_bubble(66, 78, 2)}{_bubble(58, 98, 2)}
    </g>
    <path d="{glass}" fill="none" stroke="{STROKE}" stroke-opacity="{STROKE_OPACITY}" stroke-width="3"/>
    {_lime_wedge(80, 24)}
    '''
    return _svg(body)


def destornillador():
    glass = _highball_glass()
    clip = _liquid_clip(glass, "clipDT")
    body = f'''
    {clip}
    <g clip-path="url(#clipDT)">
      <rect x="30" y="40" width="60" height="92" fill="#f5a623"/>
      {_bubble(50, 58)}{_bubble(66, 72)}{_bubble(58, 92)}
    </g>
    <path d="{glass}" fill="none" stroke="{STROKE}" stroke-opacity="{STROKE_OPACITY}" stroke-width="3"/>
    {_orange_wedge(80, 24)}
    '''
    return _svg(body)


def tequila_sunrise():
    glass = _highball_glass()
    clip = _liquid_clip(glass, "clipTS")
    defs = '''
    <linearGradient id="sunrise" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#ffcf6b"/>
      <stop offset="55%" stop-color="#f5893c"/>
      <stop offset="100%" stop-color="#c1272d"/>
    </linearGradient>'''
    body = f'''
    {clip}
    <g clip-path="url(#clipTS)">
      <rect x="30" y="38" width="60" height="94" fill="url(#sunrise)"/>
    </g>
    <path d="{glass}" fill="none" stroke="{STROKE}" stroke-opacity="{STROKE_OPACITY}" stroke-width="3"/>
    <circle cx="80" cy="24" r="6" fill="#a3123a"/>
    <line x1="80" y1="18" x2="83" y2="10" stroke="#4c7a1f" stroke-width="2"/>
    '''
    return _svg(body, defs)


def whisky_cola():
    glass = _rocks_glass()
    clip = _liquid_clip(glass, "clipWC")
    body = f'''
    {clip}
    <g clip-path="url(#clipWC)">
      <rect x="20" y="70" width="80" height="60" fill="#6b3410"/>
    </g>
    <path d="{glass}" fill="none" stroke="{STROKE}" stroke-opacity="{STROKE_OPACITY}" stroke-width="3"/>
    {_ice_cube(44, 78, 16, -8)}
    {_ice_cube(64, 92, 16, 10)}
    '''
    return _svg(body)


def clean_icon():
    """Icono para 'Limpiar bombas': gota de agua + burbujas."""
    body = f'''
    <path d="M 60 18 C 40 50 28 72 28 92 A 32 32 0 0 0 92 92 C 92 72 80 50 60 18 Z"
          fill="#8ec9f0" fill-opacity="0.5" stroke="{STROKE}" stroke-opacity="{STROKE_OPACITY}" stroke-width="3"/>
    {_bubble(50, 92, 4)}{_bubble(68, 100, 3)}{_bubble(58, 108, 2.5)}
    '''
    return _svg(body)


ICONS = {
    "gin_tonic": gin_tonic,
    "cuba_libre": cuba_libre,
    "destornillador": destornillador,
    "tequila_sunrise": tequila_sunrise,
    "whisky_cola": whisky_cola,
    "clean": clean_icon,
}


def main():
    for name, builder in ICONS.items():
        svg_code = builder()
        svg_path = os.path.join(HERE, f"{name}.svg")
        png_path = os.path.join(HERE, f"{name}.png")
        with open(svg_path, "w", encoding="utf-8") as f:
            f.write(svg_code)
        cairosvg.svg2png(bytestring=svg_code.encode("utf-8"), write_to=png_path,
                          output_width=SIZE, output_height=SIZE)
        print(f"✅ {name}: {svg_path} -> {png_path}")


if __name__ == "__main__":
    main()
