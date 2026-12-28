from __future__ import annotations

import math
import time
import tkinter as tk
from datetime import datetime


BG = "#2b2d2f"
DEEP = "#1d1f20"
FG = "#ffffff"
MUTED = "#c8c9ca"
FAINT = "#9ea0a2"
FONT = "Microsoft YaHei UI"


def _nice_ceiling(value: float) -> float:
    if value <= 0:
        return 1024.0
    exponent = math.floor(math.log10(value))
    base = 10 ** exponent
    fraction = value / base
    if fraction <= 1:
        nice = 1
    elif fraction <= 2:
        nice = 2
    elif fraction <= 5:
        nice = 5
    else:
        nice = 10
    return float(nice * base)


def _format_bytes(value: float) -> str:
    value = max(0.0, float(value))
    units = ["B", "KB", "MB", "GB", "TB"]
    index = 0
    while value >= 1024 and index < len(units) - 1:
        value /= 1024.0
        index += 1
    if index == 0:
        return f"{int(value)} B"
    if value >= 100:
        return f"{value:.0f} {units[index]}"
    return f"{value:.1f} {units[index]}"


def _format_value(kind: str, value: float) -> str:
    if kind == "percent":
        return f"{value:.1f}%"
    return _format_bytes(value) + "/s"


def _format_axis(kind: str, value: float) -> str:
    if kind == "percent":
        return f"{value:.0f}%"
    return _format_bytes(value)


class LineChart(tk.Frame):
    def __init__(self, master, title: str, kind: str, series: list[tuple[str, str, str, tuple | None]], language: str = "zh"):
        self.language = language
        super().__init__(master, bg=DEEP)
        self.title = title
        self.kind = kind
        self.series = series
        self.points: list[dict] = []
        self.hours = 1.0

        header = tk.Frame(self, bg=DEEP)
        header.pack(fill="x", padx=14, pady=(11, 1))
        self.title_label = tk.Label(header, text=title, bg=DEEP, fg=FG, font=(FONT, 10, "bold"), anchor="w")
        self.title_label.pack(side="left")
        self.value_label = tk.Label(header, text="No samples yet" if language == "en" else "暂无历史样本", bg=DEEP, fg=MUTED, font=(FONT, 8), anchor="e")
        self.value_label.pack(side="right")

        self.canvas = tk.Canvas(self, bg=DEEP, highlightthickness=0, bd=0, height=146)
        self.canvas.pack(fill="both", expand=True, padx=8, pady=(0, 5))
        self.canvas.bind("<Configure>", lambda _event: self.draw())

    def set_data(self, points: list[dict], hours: float) -> None:
        self.points = points
        self.hours = hours
        self._update_value_label()
        self.draw()

    def _update_value_label(self) -> None:
        if not self.points:
            self.value_label.configure(text="No samples yet" if self.language == "en" else "暂无历史样本")
            return
        last = self.points[-1]
        if len(self.series) == 1:
            key, _, _, _ = self.series[0]
            current = float(last.get(key, 0))
            peak = max(float(point.get(key, 0)) for point in self.points)
            text = f"Now {_format_value(self.kind, current)}  ·  Max {_format_value(self.kind, peak)}"
        else:
            parts = []
            for key, label, _, _ in self.series:
                parts.append(f"{label} {_format_value(self.kind, float(last.get(key, 0)))}")
            text = "  ·  ".join(parts)
        self.value_label.configure(text=text)

    def draw(self) -> None:
        canvas = self.canvas
        canvas.delete("all")
        width = canvas.winfo_width()
        height = canvas.winfo_height()
        if width < 30 or height < 30:
            return

        left, right, top, bottom = 60, 13, 9, 25
        plot_w = max(1, width - left - right)
        plot_h = max(1, height - top - bottom)
        now = time.time()
        span = self.hours * 3600.0
        start = now - span
        points = [point for point in self.points if start <= float(point.get("t", 0)) <= now + 2]

        if self.kind == "percent":
            y_max = 100.0
        else:
            peak = 0.0
            for point in points:
                for key, _, _, _ in self.series:
                    try:
                        peak = max(peak, float(point.get(key, 0)))
                    except (TypeError, ValueError):
                        pass
            y_max = _nice_ceiling(peak) if peak > 0 else 1024.0

        grid_color = BG
        for tick in range(5):
            y = top + plot_h * (1 - tick / 4)
            canvas.create_line(left, y, width - right, y, fill=grid_color)
            canvas.create_text(left - 7, y, text=_format_axis(self.kind, y_max * tick / 4),
                               fill=MUTED, font=(FONT, 8), anchor="e")

        tick_count = 5 if span <= 86400 else 3
        for tick in range(tick_count):
            fraction = tick / (tick_count - 1)
            x = left + plot_w * fraction
            if 0 < tick < tick_count - 1:
                canvas.create_line(x, top, x, top + plot_h, fill=grid_color, dash=(1, 5))
            moment = datetime.fromtimestamp(start + span * fraction)
            label = moment.strftime("%H:%M") if span <= 86400 else moment.strftime("%m-%d %H:%M")
            anchor = "w" if tick == 0 else "e" if tick == tick_count - 1 else "center"
            canvas.create_text(x, height - 7, text=label, fill=MUTED, font=(FONT, 8), anchor=anchor)

        if not points:
            canvas.create_text(left + plot_w / 2, top + plot_h / 2, text="No samples yet · recording while connected" if self.language == "en" else "暂无历史样本 · 保持连接后会自动记录",
                               fill=MUTED, font=(FONT, 9), anchor="center")
            return

        max_points = max(160, int(plot_w * 3))
        sampled = points
        if len(points) > max_points:
            step = math.ceil(len(points) / max_points)
            sampled = points[::step]
            if sampled[-1] is not points[-1]:
                sampled.append(points[-1])

        for series_index, (key, _label, color, dash) in enumerate(self.series):
            coords = []
            last_pixel = None
            for point in sampled:
                try:
                    value = max(0.0, float(point.get(key, 0)))
                except (TypeError, ValueError):
                    continue
                x = left + (float(point["t"]) - start) / span * plot_w
                x = max(left, min(width - right, x))
                y = top + plot_h * (1 - min(1.0, value / y_max))
                pair = (round(x, 2), round(y, 2))
                if pair != last_pixel:
                    coords.extend(pair)
                    last_pixel = pair
            if len(coords) >= 4:
                options = dict(fill=color, width=2 if series_index == 0 else 1.6)
                if dash:
                    options["dash"] = dash
                canvas.create_line(*coords, **options)
            if len(coords) >= 2:
                last_x, last_y = coords[-2], coords[-1]
                canvas.create_oval(last_x - 2.5, last_y - 2.5, last_x + 2.5, last_y + 2.5,
                                   fill=color, outline=color)
