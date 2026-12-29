"""Ayudas emergentes que aparecen al detener el ratón sobre un control."""

import tkinter

import customtkinter as ctk


_DELAY_MS = 500
_GAP = 6
_WRAP_LENGTH = 300


def tooltip_position(
    widget: tuple[int, int, int, int],
    window: tuple[int, int, int, int],
    size: tuple[int, int],
    gap: int = _GAP,
) -> tuple[int, int]:
    """Calcula dónde colocar la ayuda; los rectángulos son ``(x, y, ancho, alto)``.

    Se centra bajo el control, o encima si no cabe. Si se sale por un lado, se
    alinea con el borde del control. Se ajusta a la ventana y no a la pantalla
    porque Tk solo conoce el tamaño del monitor principal.
    """
    widget_x, widget_y, widget_width, widget_height = widget
    window_x, window_y, window_width, window_height = window
    width, height = size

    x = widget_x + (widget_width - width) // 2
    if x < window_x:
        x = widget_x
    elif x + width > window_x + window_width:
        x = widget_x + widget_width - width
    y = widget_y + widget_height + gap
    if y + height > window_y + window_height:
        y = widget_y - height - gap
    return x, y


class Tooltip:
    """Muestra ``text`` al mantener el ratón sobre ``widget`` sin pulsarlo."""

    def __init__(self, widget, text: str):
        self.widget = widget
        self.text = text
        self._pending = None
        self._window = None

        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._on_leave, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")
        widget.bind("<Destroy>", self.hide, add="+")

    def _schedule(self, _event=None):
        if self._pending is None and self._window is None:
            self._pending = self.widget.after(_DELAY_MS, self.show)

    def _on_leave(self, _event=None):
        # Un botón son varios widgets: pasar del fondo al texto o al icono
        # también genera <Leave>, aunque el ratón siga dentro.
        if not self._pointer_inside():
            self.hide()

    def _pointer_inside(self) -> bool:
        x = self.widget.winfo_pointerx() - self.widget.winfo_rootx()
        y = self.widget.winfo_pointery() - self.widget.winfo_rooty()
        return (
            0 <= x < self.widget.winfo_width()
            and 0 <= y < self.widget.winfo_height()
        )

    def show(self):
        self._pending = None
        # Con un diálogo abierto, la ventana principal no admite interacción.
        if (
            self._window is not None
            or self.widget.grab_current() is not None
            or not self._pointer_inside()
        ):
            return

        window = tkinter.Toplevel(self.widget)
        self._window = window
        window.withdraw()
        window.overrideredirect(True)
        frame = ctk.CTkFrame(
            window,
            corner_radius=0,
            border_width=1,
            fg_color=("#ffffff", "#1f2937"),
            border_color=("#9ca3af", "#4b5563"),
        )
        frame.pack()
        ctk.CTkLabel(
            frame,
            text=self.text,
            justify="left",
            wraplength=_WRAP_LENGTH,
            font=ctk.CTkFont(size=12),
            text_color=("#1f2937", "#e5e7eb"),
        ).pack(padx=10, pady=7)
        window.update_idletasks()

        root = self.widget.winfo_toplevel()
        x, y = tooltip_position(
            (
                self.widget.winfo_rootx(),
                self.widget.winfo_rooty(),
                self.widget.winfo_width(),
                self.widget.winfo_height(),
            ),
            (
                root.winfo_rootx(),
                root.winfo_rooty(),
                root.winfo_width(),
                root.winfo_height(),
            ),
            (window.winfo_reqwidth(), window.winfo_reqheight()),
        )
        window.geometry(f"+{x}+{y}")
        window.attributes("-topmost", True)
        window.deiconify()

    def hide(self, _event=None):
        if self._pending is not None:
            self.widget.after_cancel(self._pending)
            self._pending = None
        if self._window is not None:
            self._window.destroy()
            self._window = None
