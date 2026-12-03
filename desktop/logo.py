"""Paints the bumblebxx broadcast logo (docs/images/bumblebxx_broadcast.svg, = src/logo.h) with QPainter.

QtSvg implements SVG Tiny, which ignores textLength and letter-spacing; drawing the logo directly keeps the
lettering identical to the browser rendering of the firmware web UI. All coordinates are SVG viewBox units.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import QSizePolicy, QWidget

LIME = QColor("#32cd32")
VIEW_W, VIEW_H = 400.0, 100.0


def _font(families: list[str], pixel_size: float) -> QFont:
    font = QFont()
    font.setFamilies(families)
    font.setPixelSize(round(pixel_size))
    font.setWeight(QFont.Weight.Bold)
    return font


def _arc(path: QPainterPath, start: QPointF, chord: float, radius: float) -> None:
    """SVG 'a r r 0 0 1 0 chord' (vertical chord, bulging to the right)."""
    offset = math.sqrt(radius * radius - (chord / 2) ** 2)
    center = QPointF(start.x() - offset, start.y() + chord / 2)
    angle = math.degrees(math.atan2(chord / 2, offset))
    path.moveTo(start)
    path.arcTo(QRectF(center.x() - radius, center.y() - radius, 2 * radius, 2 * radius), angle, -2 * angle)


def paint_bee(p: QPainter) -> None:
    """The bee with antenna and radio waves (viewBox x 0..100)."""
    pen = QPen(LIME, 3)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for cx, cy, rx, ry, rot in ((32, 35, 13, 8, -20), (48, 33, 11, 7, 20)):
        p.save()
        p.translate(cx, cy)
        p.rotate(rot)
        p.drawEllipse(QPointF(0, 0), rx, ry)
        p.restore()
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(QPointF(72, 50), QPointF(80, 30))
    waves = QPainterPath()
    _arc(waves, QPointF(87, 22), 16, 11)
    _arc(waves, QPointF(93, 16), 28, 19)
    pen.setWidthF(2.5)
    p.setPen(pen)
    p.drawPath(waves)

    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(LIME)
    p.drawEllipse(QPointF(80, 30), 3.5, 3.5)
    p.drawPolygon([QPointF(16, 52), QPointF(4, 58), QPointF(16, 64)])
    p.drawRoundedRect(QRectF(14, 44, 48, 28), 14, 14)
    p.drawEllipse(QPointF(71, 58), 9, 9)
    p.setBrush(QColor("#000"))
    p.drawRect(QRectF(28, 44, 6, 28))
    p.drawRect(QRectF(41, 44, 6, 28))


def paint_logo(p: QPainter, subtitle: str = "BROADCAST", line_end: float = 171) -> None:
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.fillRect(QRectF(0, 0, VIEW_W, VIEW_H), QColor("#000"))
    paint_bee(p)

    # "bumbleb" filled + "xx" outlined, squeezed to textLength=232 (lengthAdjust=spacingAndGlyphs)
    word = _font(["Segoe UI", "Arial", "Liberation Sans", "DejaVu Sans"], 42)
    metrics = QFontMetricsF(word)
    filled, outlined = QPainterPath(), QPainterPath()
    filled.addText(0, 0, word, "bumbleb")
    outlined.addText(metrics.horizontalAdvance("bumbleb"), 0, word, "xx")
    squeeze = QTransform().translate(112, 60).scale(232 / metrics.horizontalAdvance("bumblebxx"), 1)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(LIME)
    p.drawPath(squeeze.map(filled))
    pen = QPen(LIME, 1.5)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(squeeze.map(outlined))

    p.setPen(QPen(LIME, 2))
    p.drawLine(QPointF(114, 80), QPointF(line_end, 80))

    # subtitle: text-anchor=end at x=350, letter-spacing 6 (the browser adds it after the last letter too)
    small = _font(["Arial", "Liberation Sans", "DejaVu Sans"], 16)
    small.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 6)
    width = QFontMetricsF(small).horizontalAdvance(subtitle)
    p.setFont(small)
    p.setPen(LIME)
    p.drawText(QPointF(350 - width, 86), subtitle)


def bee_icon(size: int) -> QImage:
    """Square app icon: the bee part of the logo on black."""
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(QColor("#000"))
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 104, size / 104)
    p.translate(0.5, 8)  # bee spans x 4..99, y 16..72 -> centred in 104 x 104
    paint_bee(p)
    p.end()
    return image


class LogoWidget(QWidget):
    """Logo scaled to a fixed height, like `.logo{height:52px;width:auto}`."""

    def __init__(self, height: int = 52, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(round(height * VIEW_W / VIEW_H), height)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt naming)
        p = QPainter(self)
        p.scale(self.width() / VIEW_W, self.height() / VIEW_H)
        paint_logo(p)
        p.end()
