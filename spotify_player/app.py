import sys

from PyQt6.QtWidgets import QApplication

from .common import screen_pixel_size, select_screen
from .controllers.main_controller import MainController


def main():
    app = QApplication(sys.argv)
    screens = app.screens()
    for index, screen in enumerate(screens):
        width, height = screen_pixel_size(screen)
        primary = " (principale)" if screen == app.primaryScreen() else ""
        print(f"Schermo {index}: {screen.name()} ({width}x{height} px){primary}")

    print("Seleziona lo schermo da utilizzare (inserisci l'indice):")
    try:
        screen_index = int(input())
        target = select_screen(screens, screen_index)
    except (ValueError, EOFError):
        print("Indice non valido. Verrà utilizzato lo schermo principale.")
        target = app.primaryScreen() or screens[0]

    physical_width, physical_height = screen_pixel_size(target)
    scale = min(target.size().width() / 1024, target.size().height() / 600)
    large_layout = physical_width >= 1600 and physical_height >= 900

    controller = MainController(app, scale, large_layout)
    window = controller.window
    window.setFixedSize(target.size())
    window.setGeometry(target.geometry())
    window.show()
    sys.exit(app.exec())
