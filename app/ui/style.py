QSS = """
* { font-family: "Malgun Gothic", "Pretendard", sans-serif; font-size: 14px; color: #1d1d1f; }
QMainWindow, QWidget#page { background: #f6f6f4; }
QLabel#h1 { font-size: 26px; font-weight: 700; }
QLabel#h2 { font-size: 17px; font-weight: 700; }
QLabel#muted { color: #6b6b6b; }
QFrame#card { background: #ffffff; border: 1px solid #e3e3e0; border-radius: 12px; }
QFrame#drop { background: #ffffff; border: 2px dashed #b9c4d6; border-radius: 16px; }
QFrame#drop[hover="true"] { background: #eef4ff; border-color: #257de0; }
QPushButton { background: #ffffff; border: 1px solid #d5d5d2; border-radius: 8px; padding: 7px 14px; }
QPushButton:hover { background: #f0f0ee; }
QPushButton:disabled { color: #aaa; }
QPushButton#primary { background: #257de0; color: white; border: none; font-weight: 700; padding: 10px 20px; }
QPushButton#primary:hover { background: #1f6dc4; }
QPushButton#danger { color: #c0392b; }
QTableWidget, QListWidget, QPlainTextEdit, QLineEdit {
  background: #ffffff; border: 1px solid #d5d5d2; border-radius: 8px; padding: 4px; selection-background-color: #dbe8fb; selection-color: #1d1d1f; }
QSpinBox, QComboBox { min-height: 26px; }
QHeaderView::section { background: #f3f3f1; border: none; border-bottom: 1px solid #e3e3e0; padding: 6px; font-weight: 600; }
QGroupBox { background: #ffffff; border: 1px solid #e3e3e0; border-radius: 12px; margin-top: 14px; padding: 12px 10px 10px 10px; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 4px; font-weight: 700; }
QProgressBar { background: #e9e9e6; border: none; border-radius: 5px; height: 10px; text-align: center; }
QProgressBar::chunk { background: #257de0; border-radius: 5px; }
QWidget#interview { background: #111214; }
QWidget#interview QLabel { color: #f2f2f2; }
QLabel#question { font-size: 24px; font-weight: 700; color: #ffffff; }
QLabel#status { font-size: 16px; color: #c9d4e5; }
QLabel#warn { font-size: 15px; font-weight: 700; color: #111; background: #fbb315; border-radius: 8px; padding: 4px 10px; }
QWidget#interview QPushButton { background: #2a2c31; color: #f2f2f2; border: 1px solid #3a3d44; }
QWidget#interview QPushButton:hover { background: #34373d; }
QWidget#interview QProgressBar { background: #2a2c31; }
"""
