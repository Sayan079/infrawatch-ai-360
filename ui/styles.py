"""Цвета и общая таблица стилей (QSS) по макету Figma."""

PRIMARY = "#2f5fe8"
TEXT = "#1b2433"
MUTED = "#64748b"
BORDER = "#e3e8f1"
BACKGROUND = "#f3f6fb"

# (фон, цвет текста) для «бейджей»
RISK_STYLE = {
    "Төмен": ("#e7f6ee", "#15803d"),
    "Орташа": ("#fdf3cf", "#a16207"),
    "Жоғары": ("#ffedd9", "#c2610c"),
    "Сыни": ("#fde4e6", "#c81e3a"),
}
STATUS_STYLE = {
    "Желіде": ("#e7f6ee", "#15803d"),
    "Ескерту": ("#ffedd9", "#c2610c"),
    "Байланыс жоқ": ("#eceff4", "#475569"),
    "Архив": ("#eceff4", "#475569"),
}
TASK_STYLE = {
    "Жоспарланған": ("#e6edff", "#2f5fe8"),
    "Орындалуда": ("#ffedd9", "#c2610c"),
    "Аяқталды": ("#e7f6ee", "#15803d"),
    "Кешіккен": ("#fde4e6", "#c81e3a"),
}
# Насыщенные цвета уровней риска для полос и графиков
RISK_COLOR = {"Төмен": "#15865c", "Орташа": "#e5b52b", "Жоғары": "#d9730d", "Сыни": "#d13447"}

APP_QSS = f"""
QWidget {{ font-family: "Segoe UI", "Inter", Arial; font-size: 13px; color: {TEXT}; }}
QMainWindow, QDialog {{ background: {BACKGROUND}; }}
QWidget#Content {{ background: {BACKGROUND}; }}
QScrollArea {{ border: none; background: {BACKGROUND}; }}

QWidget#Sidebar {{ background: #ffffff; border-right: 1px solid {BORDER}; }}
QWidget#TopBar {{ background: #ffffff; border-bottom: 1px solid {BORDER}; }}
QLabel#Brand {{ font-size: 17px; font-weight: 700; }}
QLabel#BrandSub, QLabel#Section {{ font-size: 10px; font-weight: 600; color: {MUTED}; }}
QLabel#Logo {{ background: {PRIMARY}; color: white; border-radius: 8px;
               font-size: 18px; font-weight: 700; }}
QLabel#Avatar {{ background: #e6edff; color: {PRIMARY}; border-radius: 16px; font-weight: 700; }}
QLabel#TopTitle {{ font-size: 15px; font-weight: 700; }}

QPushButton#Nav {{ text-align: left; padding: 11px 14px; border: none; border-radius: 8px;
                   font-size: 14px; background: transparent; }}
QPushButton#Nav:hover {{ background: #f1f4fa; }}
QPushButton#Nav:checked {{ background: #e6edff; color: {PRIMARY}; font-weight: 700; }}

QLabel#H1 {{ font-size: 22px; font-weight: 700; }}
QLabel#Sub {{ color: {MUTED}; }}
QLabel#CardTitle {{ font-size: 14px; font-weight: 700; }}
QLabel#Muted {{ color: {MUTED}; font-size: 12px; }}
QLabel#FieldLabel {{ font-size: 12px; font-weight: 600; }}
QLabel#Value {{ font-weight: 600; }}

QFrame#Card {{ background: #ffffff; border: 1px solid {BORDER}; border-radius: 12px; }}
QFrame#Row {{ background: #ffffff; border: 1px solid {BORDER}; border-radius: 10px; }}
QFrame#DayCell {{ background: #ffffff; border: 1px solid {BORDER}; border-radius: 8px; }}
QFrame#DayCell:hover {{ border: 1px solid {PRIMARY}; }}
QFrame#DayToday {{ background: #f5f8ff; border: 2px solid {PRIMARY}; border-radius: 8px; }}
QFrame#Drop {{ background: #f7f9fd; border: 1px dashed #c5cfe0; border-radius: 10px; }}

QPushButton {{ padding: 8px 16px; border-radius: 8px; border: 1px solid {BORDER};
               background: #ffffff; font-weight: 600; }}
QPushButton:hover {{ background: #f1f4fa; }}
QPushButton:disabled {{ background: #eef1f6; color: #9aa5b5; border-color: #eef1f6; }}
QPushButton[kind="primary"] {{ background: {PRIMARY}; color: white; border-color: {PRIMARY}; }}
QPushButton[kind="primary"]:hover {{ background: #244fd0; }}
QPushButton[kind="primary"]:disabled {{ background: #aebff2; border-color: #aebff2; color: white; }}
QPushButton[kind="danger"] {{ color: #c81e3a; border-color: #f3c3ca; }}
QPushButton[kind="danger"]:hover {{ background: #fde4e6; }}
QPushButton[kind="link"] {{ border: none; background: transparent; color: {PRIMARY};
                            padding: 4px 6px; }}
QPushButton[kind="link"]:hover {{ text-decoration: underline; }}
QPushButton[kind="small"] {{ padding: 4px 10px; font-size: 12px; }}

QLineEdit, QComboBox, QDateEdit, QTimeEdit, QSpinBox, QDoubleSpinBox, QPlainTextEdit {{
    background: #ffffff; border: 1px solid #d7deea; border-radius: 8px; padding: 7px 10px;
    selection-background-color: {PRIMARY}; }}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QTimeEdit:focus, QSpinBox:focus,
QDoubleSpinBox:focus, QPlainTextEdit:focus {{ border: 1px solid {PRIMARY}; }}
QLineEdit[invalid="true"] {{ border: 1px solid #d13447; background: #fff7f8; }}
QLineEdit#Search {{ background: #f3f6fb; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox QAbstractItemView {{ background: #ffffff; border: 1px solid {BORDER};
                               selection-background-color: #e6edff; selection-color: {TEXT}; }}

QTableWidget {{ background: #ffffff; border: none; gridline-color: transparent;
                alternate-background-color: #f8fafd; }}
QTableWidget::item {{ border-bottom: 1px solid #edf0f5; padding: 4px 8px; }}
QTableWidget::item:selected {{ background: #e6edff; color: {TEXT}; }}
QHeaderView::section {{ background: #ffffff; border: none; border-bottom: 1px solid {BORDER};
                        padding: 8px; font-size: 11px; font-weight: 700; color: {MUTED}; }}

QTableCornerButton::section {{ background: #ffffff; border: none;
                               border-bottom: 1px solid {BORDER}; }}

QProgressBar {{ background: #edf0f5; border: none; border-radius: 6px; }}
QProgressBar::chunk {{ border-radius: 6px; }}
QSlider::groove:horizontal {{ height: 6px; background: #e3e8f1; border-radius: 3px; }}
QSlider::handle:horizontal {{ width: 16px; margin: -6px 0; border-radius: 8px;
                              background: {PRIMARY}; }}
QSlider::sub-page:horizontal {{ background: #9db4f5; border-radius: 3px; }}
QCheckBox {{ spacing: 6px; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; padding: 9px 16px; margin-right: 4px; border: none;
                border-bottom: 2px solid transparent; font-weight: 600; color: {MUTED}; }}
QTabBar::tab:selected {{ color: {PRIMARY}; border-bottom: 2px solid {PRIMARY}; }}
QListWidget {{ background: #ffffff; border: 1px solid #d7deea; border-radius: 8px; }}
"""
