"""Mejora de la nitidez del texto en PDF escaneados o hechos con capturas.

Solo se sustituyen las imágenes incrustadas que contienen texto. El texto
digital, la capa OCR, los enlaces y los marcadores del PDF no se modifican, y
dentro de cada imagen las fotografías se dejan como estaban.
"""

import io
import math
import os
import tempfile
import zlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter
import pymupdf


@dataclass(frozen=True)
class _SharpeningSettings:
    # Posición del umbral entre el papel (0) y el trazo (1). Un valor menor
    # recoge más píxeles intermedios y produce letras más gruesas.
    threshold: float
    # Contraste mínimo con el papel para considerar que algo es un trazo.
    min_contrast: float
    # Ancho de la transición entre papel y trazo; 0 es blanco y negro puro.
    softness: float


DEFAULT_SHARPENING_LEVEL = "suave"

_SHARPENING_SETTINGS = {
    "suave": _SharpeningSettings(threshold=0.55, min_contrast=0.12, softness=0.6),
    "blanco_y_negro": _SharpeningSettings(
        threshold=0.47, min_contrast=0.12, softness=0
    ),
    "intenso": _SharpeningSettings(threshold=0.4, min_contrast=0.07, softness=0),
}

_TARGET_DPI = 300
_ANALYSIS_DPI = 100
_MAX_SCALE = 4
_INK_WINDOW_INCHES = 0.04
_UNSHARP_PERCENT = 200
# Cuánto se reduce el realce según el grano del papel.
_UNSHARP_NOISE = 100
# Veces que el contraste debe superar al grano: en la zona y en cada píxel.
_NOISE_FLOOR = 4.5
_NOISE_CUTOFF = 3
_JPEG_ECHO = 0.35
_MAX_OUTPUT_PIXELS = 25_000_000
# Las páginas de más de 14" suelen ser fotos o capturas guardadas a 1 px = 1 pt,
# así que su tamaño declarado no sirve para calcular la resolución real.
_MAX_PAGE_INCHES = 14
_MIN_IMAGE_PIXELS = 64
# A partir de este texto digital visible, las imágenes son ilustraciones de la
# página y no la página escaneada.
_MAX_VISIBLE_CHARACTERS = 200

_LUMA = np.array([0.299, 0.587, 0.114], dtype=np.float32)


# --- Utilidades de imagen ---------------------------------------------------


def _to_float(image: Image.Image) -> np.ndarray:
    array = np.asarray(image, dtype=np.float32) / 255
    return array[..., None] if array.ndim == 2 else array


def _to_image(array: np.ndarray) -> Image.Image:
    data = (np.clip(array, 0, 1) * 255 + 0.5).astype(np.uint8)
    if data.ndim == 3 and data.shape[2] == 1:
        data = data[..., 0]
    return Image.fromarray(data)


def _luminance(array: np.ndarray) -> np.ndarray:
    return array[..., 0] if array.shape[2] == 1 else array @ _LUMA


def _chroma(array: np.ndarray) -> np.ndarray:
    return array.max(axis=2) - array.min(axis=2)


def _extreme_filter(image: Image.Image, operation, radius: int) -> Image.Image:
    """Máximo o mínimo (``np.maximum``/``np.minimum``) en una ventana cuadrada.

    Equivale a ``MaxFilter``/``MinFilter`` de Pillow, pero duplicando la ventana
    en cada paso, lo que resulta mucho más rápido con ventanas grandes.
    """
    array = np.asarray(image)
    window = 2 * radius + 1
    for axis in (0, 1):
        padding = [(0, 0)] * array.ndim
        padding[axis] = (radius, radius)
        array = np.moveaxis(np.pad(array, padding, mode="edge"), axis, 0)
        covered = 1
        while covered < window:
            step = min(covered, window - covered)
            array = operation(array[:-step], array[step:])
            covered += step
        array = np.moveaxis(array, 0, axis)
    return Image.fromarray(np.ascontiguousarray(array))


def _resize_array(array: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    return _to_float(_to_image(array).resize(size, Image.Resampling.BILINEAR))


def _resize_mask(mask: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    return _resize_array(mask.astype(np.float32), size)[..., 0] > 0.5


# --- Análisis: papel, fondos y fotografías ----------------------------------


def _estimate_paper(background: np.ndarray) -> np.ndarray:
    """Ajusta una superficie suave al papel para compensar luz y amarilleo."""
    height, width = background.shape[:2]
    step = max(1, min(height, width) // 60)
    samples = background[::step, ::step]
    rows, columns = np.mgrid[0:height:step, 0:width:step].astype(np.float32)

    def basis(y, x):
        y = y / height - 0.5
        x = x / width - 0.5
        return np.stack([np.ones_like(x), x, y, x * y, x * x, y * y], axis=-1)

    design = basis(rows, columns)
    luminance = _luminance(samples)
    level = np.percentile(luminance, 95)
    # La iluminación cambia el brillo del papel, no su tono: con un tono fijo,
    # un relleno de color nunca se confunde con papel peor iluminado.
    brightest = np.median(samples[luminance >= level * 0.97], axis=0)
    tone = brightest / max(float(_luminance(brightest[None, None])[0, 0]), 0.05)
    coefficients = np.zeros(6, dtype=np.float32)
    coefficients[0] = level
    tolerance = 0.2
    for _ in range(6):
        surface = (design @ coefficients)[..., None] * tone
        selected = np.abs(samples - surface).max(axis=2) < tolerance
        # Sin suficiente papel repartido por la página el ajuste no es fiable.
        if selected.mean() < 0.3:
            break
        coefficients = np.linalg.lstsq(
            design[selected], luminance[selected], rcond=None
        )[0].astype(np.float32)
        tolerance = max(0.06, tolerance * 0.7)

    full_rows, full_columns = np.mgrid[0:height, 0:width].astype(np.float32)
    paper = (basis(full_rows, full_columns) @ coefficients)[..., None] * tone
    return np.clip(paper, 0.2, 1).astype(np.float32)


def _connected_components(cells: np.ndarray) -> list[list[tuple[int, int]]]:
    pending = {(int(y), int(x)) for y, x in np.argwhere(cells)}
    components = []
    while pending:
        stack = [pending.pop()]
        component = []
        while stack:
            y, x = stack.pop()
            component.append((y, x))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    neighbour = (y + dy, x + dx)
                    if neighbour in pending:
                        pending.remove(neighbour)
                        stack.append(neighbour)
        components.append(component)
    return components


def _find_pictures_and_fills(
    background: np.ndarray, dpi: float
) -> tuple[np.ndarray, np.ndarray]:
    """Localiza fotografías y rellenos a partir del fondo ya normalizado.

    Una foto es una zona sin papel cuyo fondo tiene textura. Un relleno liso
    (cabecera de tabla, resaltado) se distingue de una sombra del escáner en que
    tiene el borde nítido; las sombras no se devuelven, para poder limpiarlas.
    """
    height, width = background.shape[:2]
    smooth = _to_float(
        _to_image(background).filter(ImageFilter.GaussianBlur(1))
    )
    luminance = _luminance(smooth)
    filled = luminance < 0.9
    if smooth.shape[2] == 3:
        filled |= _chroma(smooth) > 0.12

    # El contorno de un relleno siempre es un salto: solo cuenta el interior.
    interior = np.asarray(
        _extreme_filter(_to_image(filled.astype(np.float32)), np.minimum, 4)
    ) > 127
    # Variación del fondo alrededor de cada punto, sin salir del relleno.
    radius = max(3, round(dpi * 0.12))
    luminance_image = _to_image(luminance)
    edge_step = _to_float(_extreme_filter(luminance_image, np.maximum, 3)) - _to_float(
        _extreme_filter(luminance_image, np.minimum, 3)
    )
    edge = filled & ~interior
    sharp_edge = edge & (edge_step[..., 0] > 0.08)
    highest = _extreme_filter(
        _to_image(np.where(interior, luminance, 0)), np.maximum, radius
    )
    lowest = _extreme_filter(
        _to_image(np.where(interior, luminance, 1)), np.minimum, radius
    )
    textured = (_to_float(highest) - _to_float(lowest))[..., 0] > 0.08

    cell = max(4, round(dpi * 0.1))
    grid_height = math.ceil(height / cell)
    grid_width = math.ceil(width / cell)

    def count(mask):
        padded = np.zeros((grid_height * cell, grid_width * cell), np.float32)
        padded[:height, :width] = mask
        return padded.reshape(grid_height, cell, grid_width, cell).sum((1, 3))

    interior_count = count(interior)
    textured_count = count(interior & textured)
    edge_count = count(edge)
    sharp_count = count(sharp_edge)
    pictures = np.zeros((grid_height, grid_width), dtype=bool)
    fills = np.zeros_like(pictures)
    for component in _connected_components(count(filled) > 0.25 * cell * cell):
        ys, xs = (np.array(axis) for axis in zip(*component))
        total = interior_count[ys, xs].sum()
        if total < 4 * cell * cell:
            continue
        if textured_count[ys, xs].sum() < 0.1 * total:
            fills[ys, xs] = (
                sharp_count[ys, xs].sum() > 0.5 * edge_count[ys, xs].sum()
            )
            continue
        top, bottom, left, right = ys.min(), ys.max(), xs.min(), xs.max()
        box_area = (bottom - top + 1) * (right - left + 1)
        if len(component) > 0.5 * box_area:
            # Incluye las zonas claras de la foto (cielo, ropa blanca...).
            pictures[top : bottom + 1, left : right + 1] = True
        else:
            pictures[ys, xs] = True

    def expand(grid):
        return np.repeat(np.repeat(grid, cell, 0), cell, 1)[:height, :width]

    # Las sombras muy oscuras tampoco se limpian: blanquearlas dejaría cortes.
    solid = luminance < 0.6
    if smooth.shape[2] == 3:
        solid |= _chroma(smooth) > 0.12
    return expand(pictures), solid | (filled & expand(fills))


def _is_photograph(pictures: np.ndarray) -> bool:
    """Indica si toda la imagen es una foto y no un documento con fotos."""
    covered = pictures.mean()
    # Un documento deja margen alrededor de sus fotos; una foto suelta llega al
    # borde aunque tenga zonas lisas (un cielo, por ejemplo) parecidas al papel.
    border = np.concatenate(
        [pictures[0], pictures[-1], pictures[:, 0], pictures[:, -1]]
    )
    return bool(covered > 0.85 or (covered > 0.4 and border.mean() > 0.5))


def _is_dark_mode(image: Image.Image) -> bool:
    luminance = np.asarray(image.convert("L"), dtype=np.float32) / 255
    median = np.median(luminance)
    return bool(
        median < 0.35 and (np.abs(luminance - median) < 0.06).mean() > 0.6
    )


def _measure_paper(ratio: np.ndarray) -> tuple[float, float]:
    """Nivel medio del papel y desviación típica de su grano.

    Solo mira los píxeles claros: la letra y sus bordes no son ruido.
    """
    light = ratio[ratio > 0.75]
    if not light.size:
        return 1.0, 0.0
    low, middle = np.percentile(light, (16, 50))
    return float(middle), float(middle - low)


def _estimate_ink_color(
    normalized: np.ndarray, ink: np.ndarray, pictures: np.ndarray, dpi: float
) -> np.ndarray | None:
    """Color de la tinta de cada zona, o ``None`` si todo el texto es negro.

    Se promedia por zonas para que una palabra no mezcle letras negras y de
    color, algo habitual porque el JPEG guarda el color con menos detalle.
    """
    size = (normalized.shape[1], normalized.shape[0])
    # El centro del trazo no está mezclado con el papel que lo rodea.
    core = _to_float(_to_image(normalized).filter(ImageFilter.MinFilter(3)))
    weight = _to_image(ink).resize(size, Image.Resampling.BOX)
    weight = _to_float(weight) ** 2 * ~_resize_mask(pictures, size)[..., None]

    def average(inches):
        blur = ImageFilter.GaussianBlur(max(1, dpi * inches))
        total = _to_float(_to_image(weight).filter(blur))
        color = _to_float(_to_image(core * weight).filter(blur))
        return color / np.maximum(total, 0.01), total[..., 0]

    color, total = average(0.03)
    # Si es de color o no se decide mirando la palabra entera.
    word_color, word_total = average(0.12)
    colored = (_chroma(word_color) > 0.14) & (word_total > 0.005) & (total > 0.01)
    if (colored * weight[..., 0]).mean() < 0.0002:
        return None
    # El texto desvaído se oscurece para que gane contraste sin perder el tono.
    color *= np.minimum(1, 0.45 / np.maximum(_luminance(color), 0.05))[..., None]
    return np.where(colored[..., None], color, 0)


# --- Umbral -----------------------------------------------------------------


def sharpen_text_image(
    image: Image.Image, dpi: float, level: str = DEFAULT_SHARPENING_LEVEL
) -> Image.Image | None:
    """Devuelve la imagen con el texto nítido, o ``None`` si no hay texto.

    El resultado es de 1 bit cuando solo hay texto negro sobre papel, gris o
    RGB en otro caso. Puede ser mayor que la original: la letra pequeña necesita
    más resolución para que el umbral no deje bordes dentados.
    """
    try:
        settings = _SHARPENING_SETTINGS[level]
    except KeyError as error:
        raise ValueError(f"Nivel de nitidez desconocido: {level}") from error

    image = image.convert("L" if image.mode in {"1", "L", "I;16"} else "RGB")
    if min(image.size) < 8:
        return None

    inverted = _is_dark_mode(image)
    if inverted:
        image = image.point(lambda value: 255 - value)

    # 1. Análisis a baja resolución.
    factor = min(1, _ANALYSIS_DPI / dpi)
    small_size = tuple(max(8, round(side * factor)) for side in image.size)
    small = image.resize(small_size, Image.Resampling.BOX)
    analysis_dpi = dpi * factor
    if small.mode == "RGB" and (_chroma(_to_float(small)) > 0.15).mean() < 0.0005:
        # Sin color apreciable; el papel amarillento se trata más abajo.
        image, small = image.convert("L"), small.convert("L")

    # El cierre morfológico borra los trazos finos y deja solo el fondo.
    radius = max(3, round(analysis_dpi * 0.1))
    # La mediana quita antes el eco claro del JPEG, que el cierre extendería.
    closed = small.filter(ImageFilter.MedianFilter(5))
    closed = _extreme_filter(closed, np.maximum, radius)
    closed = _extreme_filter(closed, np.minimum, radius)
    background = _to_float(closed)
    paper = _estimate_paper(background)
    background = np.minimum(background / paper, 1)
    pictures, fills = _find_pictures_and_fills(background, analysis_dpi)
    if _is_photograph(pictures):
        return None

    background_luminance = _luminance(background)

    # 2. Contraste con el fondo, todavía a la resolución original.
    scale = min(_MAX_SCALE, max(1, _TARGET_DPI / dpi))
    scale = min(
        scale,
        max(1, math.sqrt(_MAX_OUTPUT_PIXELS / (image.width * image.height))),
    )
    size = (round(image.width * scale), round(image.height * scale))
    normalized = np.minimum(
        _to_float(image) / np.maximum(_resize_array(paper, image.size), 0.05), 1
    )
    # El mínimo evita contornos falsos en los bordes de los rellenos.
    local_background = _to_float(
        _to_image(background_luminance)
        .filter(ImageFilter.MinFilter(3))
        .resize(image.size, Image.Resampling.BILINEAR)
    )[..., 0]
    ratio = _luminance(normalized) / np.maximum(local_background, 0.05)
    # El cierre se queda con el grano más claro, así que hay que recentrar el
    # blanco; si no, el papel con ruido parecería ligeramente entintado.
    white, noise = _measure_paper(ratio)
    ratio_image = _to_image(ratio / white)
    noise = min(noise / white, 0.1)
    if noise > 0.05 and pictures.mean() > 0.2:
        # Lo que parecía papel es textura (césped, asfalto): es otra foto. Ante
        # la duda es preferible no tocarla.
        return None

    # 3. Umbral local: depende de lo oscura que es la tinta de cada zona, de
    # modo que el texto tenue no desaparece junto a texto más marcado.
    window = max(1, round(dpi * _INK_WINDOW_INCHES))
    ink_level = _extreme_filter(ratio_image, np.minimum, window)
    ink_level = ink_level.filter(ImageFilter.GaussianBlur(window))
    contrast = 1 - _to_float(ink_level)[..., 0]
    # El JPEG deja un eco tenue alrededor de la letra más oscura.
    strongest = _extreme_filter(_to_image(contrast), np.maximum, 2 * window)
    echo = _JPEG_ECHO * _to_float(strongest)[..., 0]
    # Sobre un relleno oscuro, la misma diferencia de tono es menos relevante.
    floor = np.maximum(
        settings.min_contrast / np.maximum(local_background, 0.05),
        np.maximum(_NOISE_FLOOR * noise, echo),
    )
    # En un relleno muy oscuro no hay margen para separar la letra del fondo.
    floor[local_background < 0.5] = 2
    contrast[contrast < floor] = 0
    floor = _resize_array(floor, size)[..., 0]
    # Con grano, realzar menos: si no, el ruido acaba dibujado como tinta.
    unsharp_percent = round(_UNSHARP_PERCENT / (1 + _UNSHARP_NOISE * noise))
    # Realza los trazos finos y abre los huecos que el escaneo ha emborronado.
    ratio_image = ratio_image.resize(size, Image.Resampling.LANCZOS).filter(
        ImageFilter.UnsharpMask(
            radius=scale, percent=unsharp_percent, threshold=0
        )
    )
    ratio = _to_float(ratio_image)[..., 0]
    contrast = _resize_array(contrast, size)[..., 0]
    has_ink = contrast > 0.5 * floor
    # En el límite de cada zona el contraste interpolado cae a cero: sin este
    # mínimo se dibujaría un contorno alrededor del texto.
    contrast = np.maximum(contrast, floor)
    ramp = settings.softness * contrast
    # El margen del grano se cuenta desde donde empieza la transición.
    cutoff = 1 - np.maximum(
        settings.threshold * contrast, _NOISE_CUTOFF * noise + ramp / 2
    )
    if settings.softness:
        ink = np.clip((cutoff - ratio) / np.maximum(ramp, 0.02) + 0.5, 0, 1)
        ink *= has_ink
    else:
        ink = ((ratio < cutoff) & has_ink).astype(np.float32)
        if scale >= 1.5:
            # Quita motas sueltas y redondea los escalones de la ampliación. La
            # mayoría de 3 x 3 es la mediana, sin el coste de ``MedianFilter``.
            smoothed = _to_image(ink).filter(ImageFilter.BoxBlur(1))
            ink = (np.asarray(smoothed) > 127).astype(np.float32)

    picture_mask = _resize_mask(pictures, size)
    fill_mask = _resize_mask(fills, size)
    # Lo que asoma junto a una foto suele ser parte de ella, no texto.
    surroundings = _extreme_filter(
        _to_image(pictures.astype(np.float32)), np.maximum, radius
    )
    away_from_pictures = ~_resize_mask(np.asarray(surroundings) > 127, size)
    if (ink * away_from_pictures).mean() < 0.0002:
        return None

    # 4. Composición: papel blanco, tinta sólida y el resto sin tocar.
    ink_color = None
    if normalized.shape[2] == 3:
        ink_color = _estimate_ink_color(normalized, ink, pictures, dpi)

    if ink_color is None and not picture_mask.any() and not fill_mask.any():
        if settings.softness:
            result = _to_image(1 - ink)
        else:
            result = Image.fromarray(((ink < 0.5) * 255).astype(np.uint8))
        if inverted:
            result = result.point(lambda value: 255 - value)
        if settings.softness:
            return result
        return result.convert("1", dither=Image.Dither.NONE)

    pixels = _to_float(
        image if scale == 1 else image.resize(size, Image.Resampling.LANCZOS)
    )
    composed = np.where(fill_mask[..., None], pixels, 1) * (1 - ink[..., None])
    if ink_color is not None:
        composed += _resize_array(ink_color, size) * ink[..., None]
    result = _to_image(np.where(picture_mask[..., None], pixels, composed))
    if inverted:
        result = result.point(lambda value: 255 - value)
    return result


# --- Sustitución de las imágenes del PDF ------------------------------------


def _visible_text_length(page) -> int:
    """Cuenta el texto digital que se ve, sin contar capas OCR ocultas."""
    images = [
        (index, pymupdf.Rect(entry[1]))
        for index, entry in enumerate(page.get_bboxlog())
        if entry[0] == "fill-image"
    ]
    total = 0
    for span in page.get_texttrace():
        if span["type"] == 3 or span.get("opacity", 1) == 0:
            continue
        bbox = pymupdf.Rect(span["bbox"])
        center = (bbox.tl + bbox.br) / 2
        # Algunos programas de OCR ponen el texto debajo de la imagen.
        if any(index > span["seqno"] and center in rect for index, rect in images):
            continue
        total += sum(1 for char in span["chars"] if not chr(char[0]).isspace())
    return total


def _scanned_images(page) -> dict[int, float]:
    """Devuelve ``{xref: dpi}`` de las imágenes que forman la página."""
    images = [
        info
        for info in page.get_image_info(xrefs=True)
        if info["xref"] > 0
        and min(info["width"], info["height"]) >= _MIN_IMAGE_PIXELS / 4
        and max(info["width"], info["height"]) >= _MIN_IMAGE_PIXELS
    ]
    if not images or _visible_text_length(page) > _MAX_VISIBLE_CHARACTERS:
        return {}

    page_rect = page.rect
    boxes = [pymupdf.Rect(info["bbox"]) & page_rect for info in images]
    # Un escaneo puede venir partido en tiras: cuenta la suma de todas. Si no
    # llenan la página, se descartan logotipos y otras imágenes pequeñas.
    is_full_page = sum(abs(box) for box in boxes) >= 0.5 * abs(page_rect)
    page_inches = max(page_rect.width, page_rect.height) / 72
    correction = max(1, page_inches / _MAX_PAGE_INCHES)

    result = {}
    for info, box in zip(images, boxes):
        if not is_full_page and (
            box.width < 0.4 * page_rect.width
            and box.height < 0.4 * page_rect.height
        ):
            continue
        a, b, c, d = info["transform"][:4]
        width, height = math.hypot(a, b), math.hypot(c, d)
        if width <= 0 or height <= 0:
            continue
        dpi = 72 * correction * min(info["width"] / width, info["height"] / height)
        # Si la imagen se repite, manda la colocación más grande.
        result[info["xref"]] = min(dpi, result.get(info["xref"], dpi))
    return result


def _load_image(document, xref: int) -> Image.Image | None:
    if document.xref_get_key(xref, "ImageMask")[1] == "true":
        return None
    if document.xref_get_key(xref, "BitsPerComponent")[1] == "1":
        return None  # Ya es blanco y negro puro.
    if document.xref_get_key(xref, "Mask")[0] != "null":
        return None

    pixmap = pymupdf.Pixmap(document, xref)
    if pixmap.colorspace is None:
        return None
    if pixmap.colorspace.n not in (1, 3) or pixmap.colorspace.name not in (
        pymupdf.csGRAY.name,
        pymupdf.csRGB.name,
    ):
        pixmap = pymupdf.Pixmap(pymupdf.csRGB, pixmap)
    if pixmap.alpha:
        pixmap = pymupdf.Pixmap(pixmap, 0)
    image = Image.frombytes(
        "L" if pixmap.n == 1 else "RGB",
        (pixmap.width, pixmap.height),
        pixmap.samples,
    )

    kind, value = document.xref_get_key(xref, "SMask")
    if kind == "xref":
        alpha = pymupdf.Pixmap(document, int(value.split()[0]))
        if alpha.width > 1.5 * image.width:
            # Capa de color de un PDF por capas: la letra está en la máscara.
            return None
        mask = Image.frombytes("L", (alpha.width, alpha.height), alpha.samples)
        # Lo que hay bajo la transparencia no se ve y no debe contar como tinta.
        hidden = mask.resize(image.size).point(lambda value: 255 * (value < 8))
        image.paste(255 if image.mode == "L" else (255, 255, 255), mask=hidden)
    return image


def _store_image(document, xref: int, image: Image.Image) -> None:
    raw = image.tobytes()
    data = zlib.compress(raw, 6)
    image_filter = "/FlateDecode"
    if image.mode != "1":
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=92, subsampling=0)
        # Las fotos ocupan demasiado sin pérdida; el texto solo, al contrario.
        if len(data) > 2 * buffer.tell():
            data = buffer.getvalue()
            image_filter = "/DCTDecode"

    kind, smask = document.xref_get_key(xref, "SMask")
    colorspace = "/DeviceRGB" if image.mode == "RGB" else "/DeviceGray"
    document.update_object(
        xref,
        "<</Type/XObject/Subtype/Image"
        f"/Width {image.width}/Height {image.height}"
        f"/ColorSpace{colorspace}"
        f"/BitsPerComponent {1 if image.mode == '1' else 8}"
        + (f"/SMask {smask}" if kind == "xref" else "")
        + ">>",
    )
    document.update_stream(xref, data, compress=False)
    document.xref_set_key(xref, "Filter", image_filter)


def sharpen_document(
    document,
    level: str = DEFAULT_SHARPENING_LEVEL,
    progress_callback: Callable[[int, int], None] | None = None,
) -> int:
    """Mejora las imágenes con texto de un documento abierto.

    Devuelve el número de páginas en las que se ha mejorado alguna imagen.
    """
    if level not in _SHARPENING_SETTINGS:
        raise ValueError(f"Nivel de nitidez desconocido: {level}")

    results: dict[int, bool] = {}
    improved_pages = 0
    total = len(document)
    for number, page in enumerate(document, start=1):
        improved = False
        for xref, dpi in _scanned_images(page).items():
            if xref not in results:
                image = _load_image(document, xref)
                enhanced = image and sharpen_text_image(image, dpi, level)
                if enhanced:
                    _store_image(document, xref, enhanced)
                results[xref] = bool(enhanced)
            improved |= results[xref]
        improved_pages += improved
        if progress_callback:
            progress_callback(number, total)
    return improved_pages


def sharpen_pdfs(
    pdf_files: Iterable[str | Path],
    output_file: str | Path,
    level: str = DEFAULT_SHARPENING_LEVEL,
    progress_callback: Callable[[int, int], None] | None = None,
) -> tuple[int, int]:
    """Crea un PDF con el texto escaneado más nítido.

    Si se pasan varios archivos se unen en el orden dado. Devuelve
    ``(páginas mejoradas, páginas totales)``.
    """
    paths = [Path(path) for path in pdf_files]
    if not paths:
        raise ValueError("No hay archivos PDF para mejorar.")
    output_path = Path(output_file)

    def open_pdf(path):
        source = pymupdf.open(path)
        if source.needs_pass:
            source.close()
            raise ValueError(f"El archivo está protegido con contraseña: {path.name}")
        return source

    # Con un solo archivo se trabaja sobre él para conservar sus marcadores.
    document = open_pdf(paths[0]) if len(paths) == 1 else pymupdf.open()
    try:
        if len(paths) > 1:
            for path in paths:
                source = open_pdf(path)
                try:
                    document.insert_pdf(source)
                finally:
                    source.close()
        total = len(document)
        if total == 0:
            raise ValueError("Los archivos PDF seleccionados están vacíos.")
        improved = sharpen_document(document, level, progress_callback)

        # Se guarda aparte por si el destino es uno de los archivos de origen.
        with tempfile.TemporaryDirectory(
            prefix=".nitidez-", dir=output_path.parent
        ) as directory:
            temporary_output = Path(directory) / "salida.pdf"
            document.save(
                temporary_output, garbage=3, deflate=True, use_objstms=True
            )
            document.close()
            os.replace(temporary_output, output_path)
    finally:
        if not document.is_closed:
            document.close()
    return improved, total
