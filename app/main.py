"""Wii2WBFS - Drag-and-drop converter for Wii/GameCube images to .wbfs."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional

APP_USER_MODEL_ID = "Wii2WBFS.Converter.1"


def _set_windows_app_id() -> None:
    """Declare an explicit AppUserModelID so Windows does not group under pythonw.exe."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass


_set_windows_app_id()

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QDragEnterEvent, QDropEvent, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from converter import (
    ConversionOptions,
    ConversionResult,
    collect_supported_inputs,
    convert_file,
)

APP_DIR = Path(__file__).resolve().parent
ICON_PATH = APP_DIR / "icon.ico"


def format_size(num_bytes: int) -> str:
    """Format byte size in human-readable units."""
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{num_bytes} B"


class WorkerSignals(QObject):
    progress = Signal(int, int)  # row, percent
    log = Signal(str)
    finished = Signal(int, object)  # row, ConversionResult
    failed = Signal(int, str)  # row, error message


class ConversionTask(QRunnable):
    """Background worker converting a single queued file."""

    def __init__(self, row: int, source: Path, options: ConversionOptions) -> None:
        super().__init__()
        self.row = row
        self.source = source
        self.options = options
        self.signals = WorkerSignals()
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def is_cancelled(self) -> bool:
        return self._cancelled

    def run(self) -> None:
        try:
            result = convert_file(
                self.source,
                self.options,
                on_progress=lambda pct: self.signals.progress.emit(self.row, pct),
                on_log=lambda msg: self.signals.log.emit(msg),
                cancel_check=self.is_cancelled,
            )
            self.signals.finished.emit(self.row, result)
        except Exception as exc:  # noqa: BLE001
            self.signals.failed.emit(self.row, str(exc))


class DropZone(QFrame):
    """Interactive drag-and-drop area accepting files and folders."""

    files_dropped = Signal(list)
    clicked = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("DropZone")
        self.setProperty("dragActive", False)

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        layout.setSpacing(6)
        layout.setContentsMargins(24, 22, 24, 22)
        self.setMinimumHeight(135)

        self.icon_label = QLabel("↓")
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_font = QFont()
        icon_font.setPointSize(24)
        icon_font.setBold(True)
        self.icon_label.setFont(icon_font)
        self.icon_label.setObjectName("DropIcon")

        self.title_label = QLabel("Drop file")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setObjectName("DropTitle")

        self.subtitle_label = QLabel(
            "(.nkit.iso, .nkit.gcz, .iso, .rvz, .wia, .gcz, .ciso, .gcm, .tgc, .zip, .7z, .rar)"
        )
        self.subtitle_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.subtitle_label.setWordWrap(True)
        self.subtitle_label.setObjectName("DropSubtitle")

        layout.addWidget(self.icon_label)
        layout.addWidget(self.title_label)
        layout.addWidget(self.subtitle_label)

    def _set_drag_active(self, active: bool) -> None:
        self.setProperty("dragActive", active)
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._set_drag_active(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: ANN001
        self._set_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self._set_drag_active(False)
        urls = event.mimeData().urls()
        paths = [Path(u.toLocalFile()) for u in urls if u.isLocalFile()]
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()
        else:
            event.ignore()

    def mousePressEvent(self, event) -> None:  # noqa: ANN001
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class MainWindow(QMainWindow):
    """Main application window."""

    def __init__(self, initial_paths: Optional[list[Path]] = None) -> None:
        super().__init__()
        self.setWindowTitle("Wii2WBFS — Disc Image to .wbfs Converter")
        self.resize(840, 620)
        self.setMinimumSize(700, 520)
        self.setAcceptDrops(True)
        if ICON_PATH.exists():
            self.setWindowIcon(QIcon(str(ICON_PATH)))

        self.thread_pool = QThreadPool.globalInstance()
        self.thread_pool.setMaxThreadCount(1)  # Sequential disk-bound conversion

        self.custom_output_dir: Optional[Path] = None
        self.last_output_dir: Optional[Path] = None
        self.row_tasks: dict[int, ConversionTask] = {}
        self.row_sources: list[Path] = []
        self.row_outputs: dict[int, list[Path]] = {}
        self.active_row: Optional[int] = None
        self.pending_rows: list[int] = []

        self._build_ui()
        self._apply_styles()

        if initial_paths:
            self.enqueue_paths(initial_paths)

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # Header
        header_row = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Wii2WBFS")
        title.setObjectName("AppTitle")
        subtitle = QLabel("Fast drag-and-drop converter for .nkit.iso, .rvz, .iso, .wia, .gcz & archives to .wbfs")
        subtitle.setObjectName("AppSubtitle")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header_row.addLayout(title_box)
        header_row.addStretch()

        self.btn_add_files = QPushButton("Add Files...")
        self.btn_add_files.clicked.connect(self._browse_files)
        self.btn_add_folder = QPushButton("Add Folder...")
        self.btn_add_folder.clicked.connect(self._browse_folder)
        header_row.addWidget(self.btn_add_files)
        header_row.addWidget(self.btn_add_folder)
        root.addLayout(header_row)

        # Drop Zone
        self.drop_zone = DropZone()
        self.drop_zone.files_dropped.connect(self.enqueue_paths)
        self.drop_zone.clicked.connect(self._browse_files)
        root.addWidget(self.drop_zone)

        # Options card
        opts_frame = QFrame()
        opts_frame.setObjectName("OptionsCard")
        opts_layout = QVBoxLayout(opts_frame)
        opts_layout.setContentsMargins(14, 10, 14, 10)
        opts_layout.setSpacing(8)

        dest_row = QHBoxLayout()
        dest_label = QLabel("Output:")
        dest_label.setObjectName("OptLabel")
        self.dest_combo = QComboBox()
        self.dest_combo.addItems(["Same folder as source file", "Custom folder..."])
        self.dest_combo.currentIndexChanged.connect(self._on_dest_mode_changed)

        self.dest_path_label = QLabel("")
        self.dest_path_label.setObjectName("DestPath")
        self.dest_path_label.setVisible(False)

        self.btn_pick_dest = QPushButton("Change...")
        self.btn_pick_dest.setVisible(False)
        self.btn_pick_dest.clicked.connect(self._pick_output_folder)

        dest_row.addWidget(dest_label)
        dest_row.addWidget(self.dest_combo)
        dest_row.addWidget(self.dest_path_label, 1)
        dest_row.addWidget(self.btn_pick_dest)
        dest_row.addStretch()
        opts_layout.addLayout(dest_row)

        checks_row = QHBoxLayout()
        checks_row.setSpacing(18)
        self.chk_split_fat32 = QCheckBox("Split if larger than 4 GB (FAT32: .wbfs + .wbf1)")
        self.chk_split_fat32.setToolTip("Required when copying games over 4 GB onto a FAT32 USB drive or SD card.")
        self.chk_usb_loader = QCheckBox("USB Loader GX layout (Title [ID]/ID.wbfs)")
        self.chk_usb_loader.setToolTip("Creates a subfolder named after the game title and Wii GameID.")
        checks_row.addWidget(self.chk_split_fat32)
        checks_row.addWidget(self.chk_usb_loader)
        checks_row.addStretch()
        opts_layout.addLayout(checks_row)

        root.addWidget(opts_frame)

        # Queue table
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["File", "Size", "Progress", "Status"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setColumnWidth(2, 160)
        root.addWidget(self.table, 1)

        # Footer actions + status
        footer_row = QHBoxLayout()
        self.status_label = QLabel("Ready. Drag and drop one or more files to start.")
        self.status_label.setObjectName("StatusLabel")

        self.btn_toggle_log = QPushButton("Show Log")
        self.btn_toggle_log.setCheckable(True)
        self.btn_toggle_log.toggled.connect(self._toggle_log)

        self.btn_open_folder = QPushButton("Open Output Folder")
        self.btn_open_folder.setEnabled(False)
        self.btn_open_folder.clicked.connect(self._open_last_output_dir)

        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel_all)

        self.btn_clear = QPushButton("Clear List")
        self.btn_clear.clicked.connect(self._clear_finished)

        footer_row.addWidget(self.status_label, 1)
        footer_row.addWidget(self.btn_toggle_log)
        footer_row.addWidget(self.btn_open_folder)
        footer_row.addWidget(self.btn_cancel)
        footer_row.addWidget(self.btn_clear)
        root.addLayout(footer_row)

        # Log panel (hidden by default)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(140)
        self.log_view.setVisible(False)
        self.log_view.setObjectName("LogView")
        root.addWidget(self.log_view)

    def _apply_styles(self) -> None:
        self.setStyleSheet(
            """
            QWidget {
                background-color: #11161f;
                color: #e6edf7;
                font-family: "Segoe UI", sans-serif;
                font-size: 13px;
            }
            QLabel, QCheckBox {
                background-color: transparent;
            }
            #AppTitle {
                font-size: 20px;
                font-weight: 700;
                color: #ffffff;
            }
            #AppSubtitle {
                color: #93a4bd;
                font-size: 12px;
            }
            QPushButton {
                background-color: #1e2736;
                border: 1px solid #2e3b52;
                border-radius: 7px;
                padding: 7px 13px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #273347;
                border-color: #46608a;
            }
            QPushButton:disabled {
                color: #5b6980;
                background-color: #161c26;
                border-color: #222b3a;
            }
            #DropZone {
                background-color: #151d2a;
                border: 2px dashed #35507a;
                border-radius: 14px;
            }
            #DropZone[dragActive="true"] {
                background-color: #1a2a42;
                border: 2px dashed #5ca9ff;
            }
            #DropIcon {
                color: #5ca9ff;
            }
            #DropTitle {
                font-size: 16px;
                font-weight: 700;
                color: #f3f7ff;
            }
            #DropSubtitle {
                color: #94a6c2;
                font-size: 12px;
            }
            #OptionsCard {
                background-color: #151c27;
                border: 1px solid #232f42;
                border-radius: 10px;
            }
            #OptLabel {
                font-weight: 600;
                color: #b7c6dc;
            }
            #DestPath {
                color: #7eb8ff;
                font-size: 12px;
            }
            QComboBox {
                background-color: #1d2636;
                border: 1px solid #2e3b52;
                border-radius: 6px;
                padding: 5px 10px;
            }
            QTableWidget {
                background-color: #151c27;
                alternate-background-color: #18202d;
                border: 1px solid #232f42;
                border-radius: 10px;
                padding: 4px;
            }
            QHeaderView::section {
                background-color: #1a2332;
                color: #a9bad3;
                border: none;
                padding: 6px 8px;
                font-weight: 600;
            }
            QProgressBar {
                background-color: #0e131b;
                border: 1px solid #263347;
                border-radius: 6px;
                text-align: center;
                height: 18px;
                color: #ffffff;
                font-size: 11px;
            }
            QProgressBar::chunk {
                background-color: #3a8dff;
                border-radius: 5px;
            }
            #StatusLabel {
                color: #9db0cb;
                font-size: 12px;
            }
            #LogView {
                background-color: #0c1017;
                border: 1px solid #222d3f;
                border-radius: 8px;
                font-family: "Consolas", monospace;
                font-size: 11px;
                color: #c2d0e6;
            }
            """
        )

    # Allow dropping anywhere on the main window as well
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.drop_zone._set_drag_active(True)

    def dragLeaveEvent(self, event) -> None:  # noqa: ANN001
        self.drop_zone._set_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self.drop_zone._set_drag_active(False)
        urls = event.mimeData().urls()
        paths = [Path(u.toLocalFile()) for u in urls if u.isLocalFile()]
        if paths:
            self.enqueue_paths(paths)
            event.acceptProposedAction()

    def _on_dest_mode_changed(self, idx: int) -> None:
        is_custom = idx == 1
        if is_custom and self.custom_output_dir is None:
            if not self._pick_output_folder():
                self.dest_combo.blockSignals(True)
                self.dest_combo.setCurrentIndex(0)
                self.dest_combo.blockSignals(False)
                is_custom = False
        self.dest_path_label.setVisible(is_custom)
        self.btn_pick_dest.setVisible(is_custom)

    def _pick_output_folder(self) -> bool:
        start = str(self.custom_output_dir or Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "Choose Output Folder", start)
        if chosen:
            self.custom_output_dir = Path(chosen)
            self.dest_path_label.setText(str(self.custom_output_dir))
            self.dest_path_label.setVisible(True)
            self.btn_pick_dest.setVisible(True)
            return True
        return False

    def _browse_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Wii / GameCube Disc Images",
            str(Path.home()),
            "Supported images (*.nkit.iso *.nkit.gcz *.iso *.rvz *.wia *.gcz *.ciso *.gcm *.wbfs *.tgc *.zip *.7z *.rar *.gz);;All files (*.*)",
        )
        if files:
            self.enqueue_paths([Path(f) for f in files])

    def _browse_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select a Folder Containing Games", str(Path.home()))
        if folder:
            self.enqueue_paths([Path(folder)])

    def _current_options(self) -> ConversionOptions:
        out_dir = self.custom_output_dir if self.dest_combo.currentIndex() == 1 else None
        return ConversionOptions(
            output_dir=out_dir,
            lossless_wbfs=False,
            split_fat32=self.chk_split_fat32.isChecked(),
            usb_loader_layout=self.chk_usb_loader.isChecked(),
        )

    def enqueue_paths(self, raw_paths: list[Path]) -> None:
        valid_files = collect_supported_inputs(raw_paths)
        if not valid_files:
            QMessageBox.information(
                self,
                "Unsupported Format",
                "No supported files were found (.nkit.iso, .iso, .rvz, .wia, .gcz, .ciso, .zip, .7z, .rar...).",
            )
            return

        added = 0
        for file_path in valid_files:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.row_sources.append(file_path)

            name_item = QTableWidgetItem(file_path.name)
            name_item.setToolTip(str(file_path))
            size_item = QTableWidgetItem(format_size(file_path.stat().st_size))
            size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            pbar = QProgressBar()
            pbar.setRange(0, 100)
            pbar.setValue(0)

            status_item = QTableWidgetItem("Queued")
            status_item.setForeground(QColor("#9db0cb"))

            self.table.setItem(row, 0, name_item)
            self.table.setItem(row, 1, size_item)
            self.table.setCellWidget(row, 2, pbar)
            self.table.setItem(row, 3, status_item)

            self.pending_rows.append(row)
            added += 1

        self._append_log(f"Added {added} file(s) to queue.")
        self._start_next_if_idle()

    def _start_next_if_idle(self) -> None:
        if self.active_row is not None or not self.pending_rows:
            if self.active_row is None and not self.pending_rows:
                self.btn_cancel.setEnabled(False)
            return

        row = self.pending_rows.pop(0)
        self.active_row = row
        source = self.row_sources[row]
        options = self._current_options()

        task = ConversionTask(row, source, options)
        task.signals.progress.connect(self._on_progress)
        task.signals.log.connect(self._append_log)
        task.signals.finished.connect(self._on_finished)
        task.signals.failed.connect(self._on_failed)
        self.row_tasks[row] = task

        status_item = self.table.item(row, 3)
        if status_item:
            status_item.setText("Converting...")
            status_item.setForeground(QColor("#5ca9ff"))

        self.btn_cancel.setEnabled(True)
        self.status_label.setText(f"Converting: {source.name} ({len(self.pending_rows)} remaining in queue)")
        self.thread_pool.start(task)

    def _on_progress(self, row: int, pct: int) -> None:
        pbar = self.table.cellWidget(row, 2)
        if isinstance(pbar, QProgressBar):
            pbar.setValue(pct)

    def _on_finished(self, row: int, result: ConversionResult) -> None:
        pbar = self.table.cellWidget(row, 2)
        if isinstance(pbar, QProgressBar):
            pbar.setValue(100)

        self.row_outputs[row] = result.output_files
        if result.output_files:
            self.last_output_dir = result.output_files[0].parent
            self.btn_open_folder.setEnabled(True)

        status_item = self.table.item(row, 3)
        if status_item:
            out_names = ", ".join(p.name for p in result.output_files)
            status_item.setText(f"Done ({result.engine})")
            status_item.setToolTip(out_names)
            status_item.setForeground(QColor("#4ade80"))

        self._append_log(f"[OK] {result.source.name} -> {', '.join(str(p) for p in result.output_files)}")
        self.active_row = None
        if self.pending_rows:
            self._start_next_if_idle()
        else:
            self.btn_cancel.setEnabled(False)
            self.status_label.setText("Conversion complete. Drag and drop more files anytime.")

    def _on_failed(self, row: int, error_msg: str) -> None:
        status_item = self.table.item(row, 3)
        if status_item:
            is_cancel = "cancel" in error_msg.lower()
            status_item.setText("Cancelled" if is_cancel else "Error")
            status_item.setToolTip(error_msg)
            status_item.setForeground(QColor("#f59e0b" if is_cancel else "#f87171"))

        self._append_log(f"[ERROR] {self.row_sources[row].name}: {error_msg}")
        self.active_row = None
        if self.pending_rows:
            self._start_next_if_idle()
        else:
            self.btn_cancel.setEnabled(False)
            self.status_label.setText("Queue finished (check log for any errors).")

    def _cancel_all(self) -> None:
        if self.active_row is not None and self.active_row in self.row_tasks:
            self.row_tasks[self.active_row].cancel()
        for row in self.pending_rows:
            status_item = self.table.item(row, 3)
            if status_item:
                status_item.setText("Cancelled")
                status_item.setForeground(QColor("#f59e0b"))
        self.pending_rows.clear()
        self.btn_cancel.setEnabled(False)
        self.status_label.setText("Cancelling current conversion...")

    def _clear_finished(self) -> None:
        if self.active_row is not None:
            QMessageBox.information(self, "Conversion in Progress", "Wait for or cancel the current conversion before clearing.")
            return
        self.table.setRowCount(0)
        self.row_sources.clear()
        self.row_tasks.clear()
        self.row_outputs.clear()
        self.pending_rows.clear()
        self.status_label.setText("Ready. Drag and drop one or more files to start.")

    def _open_last_output_dir(self) -> None:
        target = self.last_output_dir or self.custom_output_dir
        if target and target.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def _toggle_log(self, checked: bool) -> None:
        self.log_view.setVisible(checked)
        self.btn_toggle_log.setText("Hide Log" if checked else "Show Log")

    def _append_log(self, msg: str) -> None:
        self.log_view.appendPlainText(msg)


def ensure_app_icon() -> None:
    """Create a crisp Wii2WBFS icon.ico on first run if missing."""
    if ICON_PATH.exists():
        return
    size = 128
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Rounded dark-blue badge
    painter.setBrush(QColor("#1d4ed8"))
    painter.setPen(QPen(QColor("#60a5fa"), 4))
    painter.drawRoundedRect(6, 6, size - 12, size - 12, 26, 26)

    # Disc ring
    painter.setBrush(QColor("#0f172a"))
    painter.setPen(QPen(QColor("#e0f2fe"), 6))
    painter.drawEllipse(26, 20, 76, 76)
    painter.setBrush(QColor("#1d4ed8"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(54, 48, 20, 20)

    # Label "WBFS"
    painter.setPen(QColor("#ffffff"))
    font = QFont("Segoe UI", 16, QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(0, 92, size, 30, Qt.AlignmentFlag.AlignCenter, "WBFS")
    painter.end()

    # Save PNG bytes wrapped in a valid single-image ICO container (Windows Vista+ PNG-in-ICO)
    from PySide6.QtCore import QBuffer, QIODevice
    import struct

    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    pix.save(buf, "PNG")
    png_bytes = bytes(buf.data())
    buf.close()

    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(png_bytes), 22)
    ICON_PATH.write_bytes(header + entry + png_bytes)


def _apply_windows_taskbar_properties(window: QMainWindow) -> None:
    """Bind the window's taskbar pin/relaunch metadata to Wii2WBFS.exe and its icon."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        class PROPERTYKEY(ctypes.Structure):
            _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]

        class PROPVARIANT(ctypes.Structure):
            _fields_ = [
                ("vt", wintypes.USHORT),
                ("wReserved1", wintypes.WORD),
                ("wReserved2", wintypes.WORD),
                ("wReserved3", wintypes.WORD),
                ("pwszVal", ctypes.c_wchar_p),
                ("pad", ctypes.c_void_p),
            ]

        IID_IPropertyStore = GUID(
            0x886D8EEB, 0x8CF2, 0x4446, (ctypes.c_ubyte * 8)(0x8D, 0x02, 0xCD, 0xBA, 0x1D, 0xBD, 0xCF, 0x99)
        )
        APP_ID_FMTID = GUID(
            0x9F4C2855, 0x9F79, 0x4B39, (ctypes.c_ubyte * 8)(0xA8, 0xD0, 0xE1, 0xD4, 0x2D, 0xE1, 0xD5, 0xF3)
        )

        PKEY_AppUserModel_RelaunchCommand = PROPERTYKEY(APP_ID_FMTID, 2)
        PKEY_AppUserModel_RelaunchIconResource = PROPERTYKEY(APP_ID_FMTID, 3)
        PKEY_AppUserModel_RelaunchDisplayNameResource = PROPERTYKEY(APP_ID_FMTID, 4)
        PKEY_AppUserModel_ID = PROPERTYKEY(APP_ID_FMTID, 5)

        hwnd = int(window.winId())
        store_ptr = ctypes.c_void_p()
        shell32 = ctypes.windll.shell32
        shell32.SHGetPropertyStoreForWindow.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(GUID),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        shell32.SHGetPropertyStoreForWindow.restype = ctypes.HRESULT

        hr = shell32.SHGetPropertyStoreForWindow(
            hwnd, ctypes.byref(IID_IPropertyStore), ctypes.byref(store_ptr)
        )
        if hr != 0 or not store_ptr:
            return

        vtable = ctypes.cast(
            ctypes.cast(store_ptr, ctypes.POINTER(ctypes.c_void_p)).contents,
            ctypes.POINTER(ctypes.c_void_p),
        )
        ReleaseProto = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
        SetValueProto = ctypes.WINFUNCTYPE(
            ctypes.HRESULT,
            ctypes.c_void_p,
            ctypes.POINTER(PROPERTYKEY),
            ctypes.POINTER(PROPVARIANT),
        )
        CommitProto = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p)

        release_fn = ReleaseProto(vtable[2])
        set_value_fn = SetValueProto(vtable[6])
        commit_fn = CommitProto(vtable[7])

        try:
            exe_path = APP_DIR.parent / "Wii2WBFS.exe"
            if exe_path.exists():
                relaunch_cmd = f'"{exe_path}"'
                icon_res = f"{exe_path},0"
            else:
                relaunch_cmd = f'"{sys.executable}" "{Path(__file__).resolve()}"'
                icon_res = str(ICON_PATH)

            VT_LPWSTR = 31
            props = [
                (PKEY_AppUserModel_ID, APP_USER_MODEL_ID),
                (PKEY_AppUserModel_RelaunchCommand, relaunch_cmd),
                (PKEY_AppUserModel_RelaunchDisplayNameResource, "Wii2WBFS"),
                (PKEY_AppUserModel_RelaunchIconResource, icon_res),
            ]
            for key, val in props:
                pv = PROPVARIANT(vt=VT_LPWSTR, pwszVal=val)
                set_value_fn(store_ptr, ctypes.byref(key), ctypes.byref(pv))
            commit_fn(store_ptr)
        finally:
            release_fn(store_ptr)
    except Exception:
        pass


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Wii2WBFS")
    ensure_app_icon()
    if ICON_PATH.exists():
        app.setWindowIcon(QIcon(str(ICON_PATH)))
    initial = [Path(arg) for arg in sys.argv[1:] if Path(arg).exists()]
    window = MainWindow(initial_paths=initial or None)
    _apply_windows_taskbar_properties(window)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
