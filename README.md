# Unidor y compresor de PDFs

Aplicación de escritorio para unir y comprimir archivos PDF, mejorar la nitidez de documentos escaneados o convertirlos a Markdown. Permite ordenar documentos antes de procesarlos y seleccionar dónde guardar el resultado.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/ventana-principal-oscuro.png">
  <img width="520" alt="Ventana principal con tres PDF en la lista y la ayuda del botón Mejorar nitidez" src="docs/ventana-principal-claro.png">
</picture>

## Funcionalidades

- **Unir varios PDF** en el orden que elijas.
- **Comprimir un PDF** sin necesidad de combinarlo con otros.
- **Convertir uno o varios PDF a Markdown**, intentando conservar títulos, texto, listas, tablas, enlaces, estilos e imágenes. Las imágenes se guardan en una carpeta junto al archivo `.md`.
- **Mejorar la nitidez del texto** de PDF escaneados o hechos con capturas de pantalla, con tres filtros de umbral (*threshold*): suave, blanco y negro e intenso.
- **Cuatro niveles de compresión:** sin compresión, baja, media y alta.
- **Ordenar documentos** arrastrándolos en la lista antes de procesarlos.
- **Añadir archivos desde el explorador integrado**, navegar por carpetas y seleccionar varios PDF.
- **Arrastrar varios PDF desde el escritorio** directamente a la ventana de la aplicación.
- **Elegir la carpeta y el nombre del archivo de salida.** La extensión `.pdf` se añade automáticamente si hace falta y se pide confirmación antes de reemplazar un archivo existente.
- **Indicador de progreso** durante el procesamiento y la descarga de actualizaciones.
- **Ayudas en los botones:** mantén el ratón sobre un botón para ver qué hace y cómo usarlo.
- **Interfaz adaptable** al modo claro u oscuro del sistema.
- **Actualizaciones automáticas** en las versiones oficiales para Windows y Linux x86-64.

## Descargar y ejecutar

1. Abre la página de [Releases](https://github.com/alperonoberto/unidor_pdfs/releases).
2. Descarga el archivo correspondiente a tu sistema:
   - Windows de 64 bits (Intel o AMD): `unir_pdfs-windows-amd64.exe`
   - Linux de 64 bits (Intel o AMD): `unir_pdfs-linux-amd64`

   `amd64` es el nombre técnico de los 64 bits habituales (x86-64); no significa que sea solo para procesadores AMD.
3. Ejecuta el archivo descargado. La aplicación es portable y no requiere una instalación tradicional.

En Linux, dale antes permiso de ejecución:

```bash
chmod +x unir_pdfs-linux-amd64
```

En Windows, SmartScreen puede mostrar un aviso al ejecutar un archivo descargado. Asegúrate de obtenerlo desde la página oficial de Releases antes de continuar.

## Cómo usarla

1. Pulsa **Agregar PDFs** y selecciona uno o varios archivos, navega desde el explorador integrado o arrastra archivos PDF desde el escritorio a la ventana.
2. Si seleccionaste varios documentos, arrástralos en la lista para establecer el orden. Usa **Eliminar selección** o **Limpiar lista** si necesitas modificarla.
3. Pulsa **Procesar PDF(s)** para unir o comprimir y selecciona el nivel de compresión, pulsa **Mejorar nitidez** para limpiar un escaneo, o pulsa **Convertir a Markdown** para crear un `.md` con los PDF seleccionados.
4. Elige la carpeta y el nombre del archivo de salida.
5. Espera a que termine el procesamiento; la aplicación confirmará dónde guardó el resultado.

Con un único archivo seleccionado, la aplicación genera una versión comprimida. Con varios archivos, los combina y optimiza en un solo PDF.

Al convertir varios PDF, se crea un único documento Markdown en el orden de la lista. Las imágenes extraídas se guardan en una carpeta complementaria junto al `.md`. La detección de tablas, listas y encabezados es heurística y depende de la estructura del PDF; los documentos escaneados requieren OCR, que no está incluido.

### Niveles de compresión

Los niveles bajo, medio y alto vuelven a comprimir las imágenes del PDF y reducen la resolución de las que superan un límite. El texto digital no pierde calidad.

| Nivel | Reduce las imágenes de más de | Resolución final | Calidad de imagen |
| --- | --- | --- | --- |
| **Sin compresión** | No las modifica | La original | La original |
| **Baja** | 220 ppp | 180 ppp | 80 % |
| **Media** (recomendada) | 160 ppp | 120 ppp | 65 % |
| **Alta** | 150 ppp | 100 ppp | 45 % |

### Mejorar la nitidez de un escaneo

**Mejorar nitidez** limpia el papel y redibuja la letra a unos 300 ppp. Si hay varios PDF en la lista, los une en ese orden.

| Filtro | Cuándo usarlo |
| --- | --- |
| **Suave** (recomendado) | Bordes suavizados. Es el que mejor conserva la letra pequeña. |
| **Blanco y negro** | Máximo contraste y archivos más pequeños. |
| **Intenso** | Trazo más grueso, para letra fina o muy tenue. |

- Solo cambia el texto de las imágenes: las fotografías, los rellenos de color, el texto digital, la capa OCR y los enlaces se conservan. El texto de color mantiene su tono.
- Las páginas con texto digital, las fotos a página completa y las imágenes que ya son en blanco y negro puro se dejan como estaban.
- No se modifica el texto claro sobre fondo oscuro dentro de una página clara (por ejemplo, una cabecera de tabla). Las capturas en modo oscuro sí se procesan.
- El archivo puede ocupar más que un escaneo muy comprimido, porque aumenta la resolución. Comprimirlo después en nivel medio o alto vuelve a reducirla y resta nitidez.
- No recupera letras que ya eran ilegibles. En documentos importantes, comprueba las cifras con el original.

## Actualizaciones automáticas

Las versiones oficiales para Windows y Linux x86-64 comprueban si hay una actualización al iniciarse. Solo se ofrecen versiones estables; se omiten borradores y versiones preliminares, como `beta` o `rc`. Si hay una actualización disponible, puedes aceptar su descarga e instalación desde la aplicación. Se muestra el progreso y la aplicación se reinicia al finalizar.

Para instalarla automáticamente, la aplicación necesita permiso de escritura en la carpeta donde se encuentra el ejecutable. También puedes descargar manualmente la versión más reciente desde [Releases](https://github.com/alperonoberto/unidor_pdfs/releases).

### Si la actualización falla

Descarga a mano la última versión desde [Releases](https://github.com/alperonoberto/unidor_pdfs/releases/latest) y sustituye el ejecutable. Es necesario en estos casos:

- **Error de certificado (`certificate has expired`) en una versión anterior a la v1.1.6.1.** Suele deberse a certificados caducados que Windows conserva. Está corregido desde la v1.1.6.1, pero las versiones anteriores no pueden descargar la corrección por sí solas.
- **Versiones anteriores a la v1.0.9.** No incluyen la instalación automática.

Si el error de certificado aparece en la v1.1.6.1 o posterior, puede que un antivirus o un proxy esté interceptando la conexión.

## Tecnologías

- [Python](https://www.python.org/)
- [CustomTkinter](https://customtkinter.tomschimansky.com/) para la interfaz
- [PyMuPDF](https://pymupdf.readthedocs.io/) para procesar y optimizar documentos PDF
- [NumPy](https://numpy.org/) y [Pillow](https://python-pillow.org/) para mejorar la nitidez de los escaneos
- Iconos de [Lucide](https://lucide.dev/) y [Markdown Mark](https://github.com/dcurtis/markdown-mark) ([licencias](assets/icons/LICENSE.txt))
- [PyInstaller](https://pyinstaller.org/) para generar los ejecutables portables

## Desarrollo local

Los ejecutables oficiales se generan con Python 3.11. Instala las dependencias:

```bash
python -m pip install -r requirements.txt
```

Ejecuta la aplicación desde la raíz del repositorio. En Linux:

```bash
PYTHONPATH=src python -m unidor_pdfs.unir_pdfs
```

En Windows, con PowerShell:

```powershell
$env:PYTHONPATH = "src"; python -m unidor_pdfs.unir_pdfs
```

Para ejecutar las pruebas, instala antes `pytest`:

```bash
python -m pytest
```

Al publicar una release en GitHub, el flujo [`release.yml`](.github/workflows/release.yml) genera los ejecutables de Windows y Linux y los adjunta. La etiqueta de la release se usa como número de versión de la aplicación.

## Contribuciones

Las contribuciones son bienvenidas. Para informar de un error o proponer una mejora, abre un [Issue](https://github.com/alperonoberto/unidor_pdfs/issues) o envía un Pull Request.
