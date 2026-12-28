import io
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
import pymupdf

from unidor_pdfs.pdf_sharpening import (
    sharpen_document,
    sharpen_pdfs,
    sharpen_text_image,
)

DPI = 96
PAGE_SIZE = (612, 792)
IMAGE_SIZE = (816, 1056)


def text_page(paper=(255, 255, 255), ink=(20, 20, 20), size=IMAGE_SIZE):
    image = Image.new("RGB", size, paper)
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(14)
    for y in range(60, size[1] - 60, 40):
        draw.text((60, y), "Texto de un contrato escaneado 1.284,50", ink, font)
    return image


def photograph(size):
    blocks = np.random.default_rng(3).integers(0, 200, (12, 16, 3), dtype=np.uint8)
    return Image.fromarray(blocks).resize(size, Image.Resampling.BICUBIC)


def encode(image, image_format="PNG"):
    buffer = io.BytesIO()
    image.save(buffer, format=image_format)
    return buffer.getvalue()


def scanned_pdf(image, image_format="PNG"):
    document = pymupdf.open()
    page = document.new_page(width=PAGE_SIZE[0], height=PAGE_SIZE[1])
    page.insert_image(page.rect, stream=encode(image, image_format))
    # Al reabrirlo se prueba el archivo tal como lo recibe la aplicación.
    return pymupdf.open("pdf", document.tobytes())


def gray_fraction(image):
    values = np.asarray(image.convert("L"))
    return ((values > 40) & (values < 215)).mean()


class SharpenTextImageTests(unittest.TestCase):
    def test_black_and_white_filters_return_enlarged_one_bit_images(self):
        for level in ("blanco_y_negro", "intenso"):
            with self.subTest(level=level):
                result = sharpen_text_image(text_page(), DPI, level)
                self.assertEqual(result.mode, "1")
                self.assertEqual(result.width, round(816 * 300 / DPI))

    def test_soft_filter_reduces_blurred_edges(self):
        original = text_page().resize((2550, 3300), Image.Resampling.LANCZOS)
        result = sharpen_text_image(text_page(), DPI, "suave")
        self.assertEqual(result.mode, "L")
        self.assertLess(gray_fraction(result), 0.8 * gray_fraction(original))

    def test_aged_and_unevenly_lit_paper_becomes_white(self):
        page = np.asarray(text_page(), dtype=float)
        light = np.linspace(0.6, 1, IMAGE_SIZE[0])[None, :, None]
        aged = page * light * np.array([0.95, 0.9, 0.75])
        result = sharpen_text_image(
            Image.fromarray(aged.astype(np.uint8)), DPI, "blanco_y_negro"
        )
        self.assertEqual(result.mode, "1")
        margin = np.asarray(result.convert("L"))[:150]
        self.assertEqual(margin.min(), 255)

    def test_faint_text_next_to_dark_text_is_kept(self):
        image = text_page()
        ImageDraw.Draw(image).text(
            (450, 100), "Nota a lapiz", (165, 165, 165), ImageFont.load_default(14)
        )
        for level in ("suave", "blanco_y_negro", "intenso"):
            with self.subTest(level=level):
                result = sharpen_text_image(image, DPI, level).convert("L")
                scale = result.width / image.width
                note = result.crop([round(v * scale) for v in (450, 95, 540, 125)])
                self.assertGreater((np.asarray(note) < 100).mean(), 0.05)

    def test_photographs_inside_a_page_are_not_modified(self):
        image = text_page()
        photo = photograph((300, 240))
        image.paste(photo, (450, 300))
        result = sharpen_text_image(image, DPI, "blanco_y_negro")
        scale = result.width / image.width
        crop = result.crop([round(v * scale) for v in (450, 300, 750, 540)])
        crop = np.asarray(crop.resize(photo.size, Image.Resampling.BOX), float)
        difference = np.abs(crop - np.asarray(photo, float))[8:-8, 8:-8]
        self.assertLess(difference.mean(), 3)

    def test_colored_text_and_fills_keep_their_color(self):
        image = text_page()
        draw = ImageDraw.Draw(image)
        draw.rectangle((450, 300, 750, 400), fill=(255, 240, 170))
        draw.text((450, 500), "Enlace azul", (20, 40, 210), ImageFont.load_default(20))
        result = sharpen_text_image(image, DPI, "blanco_y_negro")
        scale = result.width / image.width
        fill = result.getpixel((round(700 * scale), round(380 * scale)))
        self.assertLess(np.abs(np.subtract(fill, (255, 240, 170))).max(), 6)
        link = np.asarray(
            result.crop([round(v * scale) for v in (450, 495, 580, 530)]), int
        )
        self.assertGreater((link[..., 2] - link[..., 0] > 100).sum(), 500)

    def test_dark_mode_screenshots_stay_dark(self):
        image = text_page(paper=(30, 30, 34), ink=(225, 225, 225))
        result = sharpen_text_image(image, DPI, "blanco_y_negro").convert("L")
        self.assertEqual(result.getpixel((5, 5)), 0)
        self.assertGreater((np.asarray(result) == 255).mean(), 0.005)

    def test_images_without_text_are_skipped(self):
        self.assertIsNone(sharpen_text_image(photograph(IMAGE_SIZE), DPI))
        self.assertIsNone(
            sharpen_text_image(Image.new("RGB", IMAGE_SIZE, "white"), DPI)
        )

    def test_rejects_unknown_level(self):
        with self.assertRaisesRegex(ValueError, "desconocido"):
            sharpen_text_image(text_page(), DPI, "extrema")


class SharpenDocumentTests(unittest.TestCase):
    def test_replaced_image_renders_in_the_same_position(self):
        for image_format in ("PNG", "JPEG"):
            for rotation in (0, 90):
                with self.subTest(image_format=image_format, rotation=rotation):
                    document = scanned_pdf(text_page(), image_format)
                    document[0].set_rotation(rotation)
                    before = document[0].get_pixmap(colorspace=pymupdf.csGRAY)
                    self.assertEqual(sharpen_document(document, "blanco_y_negro"), 1)
                    after = pymupdf.open("pdf", document.tobytes())[0].get_pixmap(
                        colorspace=pymupdf.csGRAY
                    )
                    self.assertEqual(before.irect, after.irect)
                    first = np.frombuffer(before.samples, np.uint8).astype(float)
                    second = np.frombuffer(after.samples, np.uint8).astype(float)
                    self.assertGreater(np.corrcoef(first, second)[0, 1], 0.8)

    def test_hidden_ocr_layer_and_links_are_preserved(self):
        document = scanned_pdf(text_page())
        page = document[0]
        page.insert_text((50, 60), "capa OCR " * 60, render_mode=3)
        page.insert_link(
            {
                "kind": pymupdf.LINK_URI,
                "from": pymupdf.Rect(50, 50, 90, 60),
                "uri": "https://example.com",
            }
        )
        document = pymupdf.open("pdf", document.tobytes())
        self.assertEqual(sharpen_document(document), 1)
        self.assertIn("capa OCR", document[0].get_text())
        self.assertEqual(len(document[0].get_links()), 1)

    def test_digital_pages_with_figures_are_not_modified(self):
        document = pymupdf.open()
        page = document.new_page()
        page.insert_textbox((50, 50, 550, 350), "Texto digital visible. " * 20)
        page.insert_image((50, 400, 550, 750), stream=encode(text_page()))
        xref = page.get_images()[0][0]
        before = document.xref_stream(xref)
        self.assertEqual(sharpen_document(document), 0)
        self.assertEqual(document.xref_stream(xref), before)

    def test_transparent_screenshots_keep_their_mask(self):
        image = text_page().convert("RGBA")
        mask = Image.new("L", image.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((10, 10, 805, 1045), 40, fill=255)
        image.putalpha(mask)
        document = scanned_pdf(image)
        self.assertEqual(sharpen_document(document), 1)
        xref = document[0].get_images()[0][0]
        self.assertEqual(document.xref_get_key(xref, "SMask")[0], "xref")
        self.assertEqual(document[0].get_pixmap().pixel(1, 1), (255, 255, 255))


class SharpenPdfsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def save(self, name, document):
        path = self.directory / name
        document.save(path)
        document.close()
        return path

    def test_can_overwrite_its_own_input_and_keeps_bookmarks(self):
        document = scanned_pdf(text_page())
        document.set_toc([[1, "Inicio", 1]])
        path = self.save("escaneo.pdf", document)
        self.assertEqual(sharpen_pdfs([path], path), (1, 1))
        with pymupdf.open(path) as result:
            self.assertEqual(result.get_toc(), [[1, "Inicio", 1]])
        self.assertEqual(list(self.directory.iterdir()), [path])

    def test_merges_files_in_order_and_reports_progress(self):
        blank = pymupdf.open()
        blank.new_page(width=300, height=300)
        first = self.save("a.pdf", blank)
        second = self.save("b.pdf", scanned_pdf(text_page()))
        output = self.directory / "salida.pdf"
        progress = []
        result = sharpen_pdfs(
            [first, second],
            output,
            progress_callback=lambda *values: progress.append(values),
        )
        self.assertEqual(result, (1, 2))
        self.assertEqual(progress, [(1, 2), (2, 2)])
        with pymupdf.open(output) as document:
            self.assertEqual([round(p.rect.width) for p in document], [300, 612])

    def test_password_protected_files_are_rejected_without_output(self):
        document = scanned_pdf(text_page())
        path = self.directory / "protegido.pdf"
        document.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x")
        output = self.directory / "salida.pdf"
        with self.assertRaisesRegex(ValueError, "contraseña"):
            sharpen_pdfs([path], output)
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
