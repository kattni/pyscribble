"""The slim bar at the top of every screen: an optional left control, a title, and
right-hand controls. Toga has no navigation bar on mobile, and one layout that
behaves the same on every platform beats two.
"""

from __future__ import annotations

from collections.abc import Sequence

import toga
from toga.constants import ROW


class TopBar:
    def __init__(
        self,
        title: str,
        *,
        left: toga.Widget | None = None,
        right: Sequence[toga.Widget] = (),
    ):
        self.title = toga.Label(title, flex=1, font_weight="bold", margin=(0, 8))
        children: list[toga.Widget] = []
        if left is not None:
            children.append(left)
        children.append(self.title)
        children.extend(right)
        self.widget = toga.Box(
            children=children, direction=ROW, align_items="center", margin=8, gap=8
        )
