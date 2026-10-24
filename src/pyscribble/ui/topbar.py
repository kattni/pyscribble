"""The slim bar at the top of every screen: an optional left control, a title, and
right-hand controls. Toga has no navigation bar on mobile, and one layout that
behaves the same on every platform beats two.
"""

from __future__ import annotations

from collections.abc import Sequence

import toga
from toga.constants import COLUMN, ROW


class TopBar:
    def __init__(
        self,
        title: str,
        *,
        left: toga.Widget | None = None,
        right: Sequence[toga.Widget] = (),
        title_above: bool = False,
    ):
        """With title_above, the title gets a row of its own over the controls, for a
        bar whose buttons leave no room for it on a phone."""
        children: list[toga.Widget] = []
        if left is not None:
            children.append(left)
        if title_above:
            self.title = toga.Label(title, font_weight="bold", margin=(0, 8))
        else:
            self.title = toga.Label(title, flex=1, font_weight="bold", margin=(0, 8))
            children.append(self.title)
        children.extend(right)
        self.controls = toga.Box(
            children=children, direction=ROW, align_items="center", gap=8
        )
        if title_above:
            self.widget = toga.Box(
                children=[self.title, self.controls], direction=COLUMN, margin=8, gap=8
            )
        else:
            self.controls.style.margin = 8
            self.widget = self.controls
