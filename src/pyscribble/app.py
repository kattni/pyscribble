"""PyScribBLE application. This placeholder shows a window; Task 9 builds the real app."""

import toga

from pyscribble.constants import WINDOW_SIZE


class PyScribBLE(toga.App):
    def startup(self):
        self.main_window = toga.MainWindow(title=self.formal_name, size=WINDOW_SIZE)
        self.main_window.content = toga.Box(
            children=[toga.Label("PyScribBLE", margin=10)]
        )
        self.main_window.show()


def main():
    return PyScribBLE()
