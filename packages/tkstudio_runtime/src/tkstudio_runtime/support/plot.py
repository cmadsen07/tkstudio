"""A matplotlib figure as a tkinter widget.

Copied into a project as ``ui/_tks_plot.py`` only when one of its forms uses
the Plot widget, so apps without plots never import matplotlib. The backend is
set to TkAgg before anything else of matplotlib is imported; PyInstaller's
matplotlib hook reads that call and bundles no other backend.
"""

from __future__ import annotations

from tkinter import ttk

import matplotlib

matplotlib.use("TkAgg")

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure

__all__ = ["PlotWidget"]


class PlotWidget(ttk.Frame):
    """A figure with ``rows x cols`` axes, drawn on a Tk canvas.

    Use ``self.plot.ax`` (the first axes) or ``self.plot.axes[i]``, then call
    ``redraw()``. ``clear()`` empties every axes and re-applies the title,
    labels, grid and log scales set in the designer.
    """

    def __init__(
        self,
        master=None,
        *,
        width: int = 480,
        height: int = 320,
        dpi: int = 100,
        toolbar: bool = False,
        rows: int = 1,
        cols: int = 1,
        title: str = "",
        xlabel: str = "",
        ylabel: str = "",
        grid: bool = False,
        logx: bool = False,
        logy: bool = False,
        **kw,
    ) -> None:
        super().__init__(master, **kw)
        dpi = max(int(dpi), 10)
        self.options = {
            "title": title,
            "xlabel": xlabel,
            "ylabel": ylabel,
            "grid": bool(grid),
            "logx": bool(logx),
            "logy": bool(logy),
        }
        self.figure = Figure(figsize=(max(int(width), 10) / dpi, max(int(height), 10) / dpi), dpi=dpi)
        self.canvas = FigureCanvasTkAgg(self.figure, master=self)
        widget = self.canvas.get_tk_widget()
        widget.grid(row=0, column=0, sticky="nsew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.toolbar = None
        if toolbar:
            self.toolbar = NavigationToolbar2Tk(self.canvas, self, pack_toolbar=False)
            self.toolbar.update()
            self.toolbar.grid(row=1, column=0, sticky="ew")
        grid_axes = self.figure.subplots(max(int(rows), 1), max(int(cols), 1), squeeze=False)
        self.axes = list(grid_axes.flat)
        self._style()
        self.figure.tight_layout()
        self.canvas.draw_idle()

    @property
    def ax(self):
        """The first (often the only) axes."""
        return self.axes[0]

    def _style(self) -> None:
        opts = self.options
        if opts["title"]:
            if len(self.axes) == 1:
                self.axes[0].set_title(opts["title"])
            else:
                self.figure.suptitle(opts["title"])
        for ax in self.axes:
            if opts["xlabel"]:
                ax.set_xlabel(opts["xlabel"])
            if opts["ylabel"]:
                ax.set_ylabel(opts["ylabel"])
            if opts["grid"]:
                ax.grid(True)
            if opts["logx"]:
                ax.set_xscale("log")
            if opts["logy"]:
                ax.set_yscale("log")

    def clear(self) -> None:
        """Empty every axes, keeping the designer's title, labels, grid and scales."""
        for ax in self.axes:
            ax.clear()
        self._style()

    def redraw(self) -> None:
        """Draw the figure again after changing it."""
        self.canvas.draw_idle()
