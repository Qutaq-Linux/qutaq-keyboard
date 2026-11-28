#!/usr/bin/env python3
import os
import re
import shutil
import shlex
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from PyQt6.QtCore import Qt, QCoreApplication, QLocale, QTranslator, QLibraryInfo
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,
    QDialogButtonBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QListWidget,
    QMainWindow, QMessageBox, QPushButton, QSpinBox, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget)

def install_translations(app):
    locale = QLocale.system()
    qt_translator = QTranslator(app)
    if qt_translator.load(locale, 'qtbase', '_', QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(qt_translator)
    translator = QTranslator(app)
    for directory in (Path(__file__).resolve().parent / 'translations',
                      Path(sys.prefix) / 'share/qutaq-keyboard/translations',
                      Path('/usr/local/share/qutaq-keyboard/translations'),
                      Path('/usr/share/qutaq-keyboard/translations')):
        if translator.load(locale, 'keyboard', '_', str(directory)):
            app.installTranslator(translator)
            break
    return qt_translator, translator


CONFIG = Path(os.environ.get('XDG_CONFIG_HOME', str(Path.home() / '.config'))) / 'labwc'
ENV = CONFIG / 'environment'
RC = CONFIG / 'rc.xml'
QUTAQ_OVERRIDE = CONFIG / 'environment.d' / 'zz-qutaq-panel.env'


# Qutaq Panel shortcuts use LabWC keybindings, not XKB group switching.
SHORTCUTS = {
    'grp:alt_shift_toggle': ('Alt + Shift', ('A-Shift_L', 'S-Alt_L')),
    'grp:ctrl_shift_toggle': ('Ctrl + Shift', ('C-Shift_L', 'S-Control_L')),
    'grp:toggle': ('Right Alt', ('Alt_R', 'ISO_Level3_Shift')),
    'grp:ctrl_space_toggle': ('Ctrl + Space', ('C-space',)),
    'grp:win_space_toggle': ('Super + Space', ('W-space',)),
}
KEEP = '__keep__'

def panel_action(action):
    if action.get('name', '').lower() != 'execute':
        return False
    try:
        args = shlex.split(action.get('command', ''))
    except ValueError:
        return False
    return bool(args and Path(args[0]).name == 'qutaq-panel' and '--next-layout' in args[1:])

def panel_bindings(keyboard):
    return [b for b in keyboard.findall('keybind')
            if any(panel_action(a) for a in b.findall('action'))] if keyboard is not None else []

def update_panel_bindings(keyboard, shortcut):
    if shortcut == KEEP:
        return
    old = panel_bindings(keyboard)
    keys = SHORTCUTS[shortcut][1] if shortcut else ()
    # Do not overwrite unrelated shortcuts or compound actions.
    for b in keyboard.findall('keybind'):
        if b.get('key', '').casefold() in {k.casefold() for k in keys}:
            if b not in old or any(not panel_action(a) for a in b.findall('action')):
                raise ValueError(QCoreApplication.translate('KeyboardSettings', 'Shortcut already in use: %1').replace('%1', b.get('key', '')))
    command = next((a.get('command') for b in old for a in b.findall('action') if panel_action(a)), None)
    if not command:
        executable = shutil.which('qutaq-panel') or str(Path.home() / '.local/bin/qutaq-panel')
        command = shlex.quote(executable) + ' --next-layout'
    for b in old:
        for a in list(b.findall('action')):
            if panel_action(a):
                b.remove(a)
        if not b.findall('action'):
            keyboard.remove(b)
    for key in keys:
        attrs = {'key': key}
        if shortcut == 'grp:toggle':
            attrs['onRelease'] = 'yes'
        b = ET.SubElement(keyboard, 'keybind', attrs)
        ET.SubElement(b, 'action', {'name': 'Execute', 'command': command})


def xkb_catalog():
    path = next((p for p in ['/usr/share/X11/xkb/rules/evdev.lst',
                               '/usr/share/X11/xkb/rules/base.lst',
                               '/usr/local/share/X11/xkb/rules/evdev.lst'] if Path(p).exists()), None)
    data = {'layout': [], 'variant': [], 'model': [], 'option': []}
    if not path:
        return data
    category = None
    for line in Path(path).read_text(encoding='utf-8', errors='replace').splitlines():
        if line.lstrip().startswith('!'):
            category = line.lstrip()[1:].strip()
            continue
        parts = line.strip().split(None, 1)
        if category in data and len(parts) == 2:
            data[category].append(tuple(parts))
    return data

CAT = xkb_catalog()


def read_environment():
    values = {}
    if ENV.exists():
        for line in ENV.read_text(encoding='utf-8').splitlines():
            m = re.match(r'^\s*(?:export\s+)?(XKB_DEFAULT_\w+)\s*=\s*(.*?)\s*$', line)
            if m:
                values[m.group(1)] = m.group(2).strip('"\'')
    return values


def update_environment(values):
    old = ENV.read_text(encoding='utf-8') if ENV.exists() else ''
    lines = old.splitlines(keepends=True)
    done = set()
    result = []
    for line in lines:
        m = re.match(r'^(\s*(?:export\s+)?)(XKB_DEFAULT_\w+)(\s*=).*$', line)
        if m and m.group(2) in values:
            key = m.group(2)
            if key not in done:
                result.append(f'{m.group(1)}{key}{m.group(3)}{values[key]}\n')
                done.add(key)
        else:
            result.append(line)
    if result and not result[-1].endswith('\n'):
        result[-1] += '\n'
    for key, value in values.items():
        if key not in done:
            result.append(f'{key}={value}\n')
    ENV.write_text(''.join(result), encoding='utf-8')


def read_xml():
    if RC.exists():
        return ET.parse(RC, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
    return ET.ElementTree(ET.Element('labwc_config'))


class LayoutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(QCoreApplication.translate('KeyboardSettings', 'Add Keyboard Layout'))
        self.resize(520, 430)
        root = QVBoxLayout(self)
        row = QHBoxLayout()
        self.layouts = QListWidget()
        self.variants = QListWidget()
        row.addWidget(self.layouts)
        row.addWidget(self.variants)
        root.addLayout(row)
        for code, name in CAT['layout']:
            self.layouts.addItem(f'{name} [{code}]')
            self.layouts.item(self.layouts.count()-1).setData(Qt.ItemDataRole.UserRole, code)
        self.layouts.currentItemChanged.connect(self.change_layout)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        if self.layouts.count():
            self.layouts.setCurrentRow(0)

    def change_layout(self, current, previous=None):
        self.variants.clear()
        self.variants.addItem(QCoreApplication.translate('KeyboardSettings', 'Default'))
        self.variants.item(0).setData(Qt.ItemDataRole.UserRole, '')
        if current is None:
            return
        code = current.data(Qt.ItemDataRole.UserRole)
        for variant, description in CAT['variant']:
            prefix, sep, label = description.partition(':')
            if sep and prefix.strip() == code:
                self.variants.addItem(label.strip())
                self.variants.item(self.variants.count()-1).setData(Qt.ItemDataRole.UserRole, variant)
        self.variants.setCurrentRow(0)

    def selection(self):
        layout = self.layouts.currentItem()
        variant = self.variants.currentItem()
        return (layout.data(Qt.ItemDataRole.UserRole),
                variant.data(Qt.ItemDataRole.UserRole) if variant else '')


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(QCoreApplication.translate('KeyboardSettings', 'Qutaq Keyboard Settings'))
        self.resize(760, 650)
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowTitleHint |
                            Qt.WindowType.WindowCloseButtonHint | Qt.WindowType.CustomizeWindowHint)
        main = QWidget()
        self.setCentralWidget(main)
        root = QVBoxLayout(main)
        group = QGroupBox(QCoreApplication.translate('KeyboardSettings', 'Keyboard layouts'))
        root.addWidget(group, 1)
        row = QHBoxLayout(group)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([QCoreApplication.translate('KeyboardSettings', 'Layout'), QCoreApplication.translate('KeyboardSettings', 'Variant')])
        self.tree.setRootIsDecorated(False)
        self.tree.setColumnWidth(0, 240)
        row.addWidget(self.tree, 1)
        controls = QVBoxLayout()
        for label, callback in [(QCoreApplication.translate('KeyboardSettings', 'Add'), self.add_layout), (QCoreApplication.translate('KeyboardSettings', 'Remove'), self.remove_layout),
                                (QCoreApplication.translate('KeyboardSettings', 'Move up'), lambda: self.move(-1)), (QCoreApplication.translate('KeyboardSettings', 'Move down'), lambda: self.move(1))]:
            btn = QPushButton(label)
            btn.clicked.connect(callback)
            controls.addWidget(btn)
        controls.addStretch()
        row.addLayout(controls)
        form = QFormLayout()
        root.addLayout(form)
        self.model = QComboBox()
        self.model.addItem(QCoreApplication.translate('KeyboardSettings', 'Default'), '')
        for code, name in CAT['model']:
            self.model.addItem(name, code)
        form.addRow(QCoreApplication.translate('KeyboardSettings', 'Keyboard model:'), self.model)
        self.switch = QComboBox()
        self.switch.addItem(QCoreApplication.translate('KeyboardSettings', 'None'), '')
        self.switch.addItem(QCoreApplication.translate('KeyboardSettings', 'Keep existing shortcuts'), KEEP)
        for code, (name, keys) in SHORTCUTS.items():
            self.switch.addItem(QCoreApplication.translate('KeyboardSettings', name), code)
        form.addRow(QCoreApplication.translate('KeyboardSettings', 'Switch layouts:'), self.switch)
        self.rate = QSpinBox()
        self.rate.setRange(1, 200)
        self.rate.setSuffix(QCoreApplication.translate('KeyboardSettings', ' keys/s'))
        form.addRow(QCoreApplication.translate('KeyboardSettings', 'Repeat rate:'), self.rate)
        self.delay = QSpinBox()
        self.delay.setRange(100, 5000)
        self.delay.setSingleStep(50)
        self.delay.setSuffix(QCoreApplication.translate('KeyboardSettings', ' ms'))
        form.addRow(QCoreApplication.translate('KeyboardSettings', 'Repeat delay:'), self.delay)
        self.numlock = QCheckBox(QCoreApplication.translate('KeyboardSettings', 'Enable Num Lock on new keyboards'))
        form.addRow('', self.numlock)
        buttons = QHBoxLayout()
        buttons.addStretch()
        save = QPushButton(QCoreApplication.translate('KeyboardSettings', 'Apply'))
        save.clicked.connect(self.save)
        buttons.addWidget(save)
        close = QPushButton(QCoreApplication.translate('KeyboardSettings', 'Close'))
        close.clicked.connect(self.close)
        buttons.addWidget(close)
        root.addLayout(buttons)
        self.load()

    def append_layout(self, layout, variant):
        names = dict(CAT['layout'])
        desc = variant or ''
        for key, value in CAT['variant']:
            if key == variant and value.partition(':')[0].strip() == layout:
                desc = value.partition(':')[2].strip()
                break
        item = QTreeWidgetItem([names.get(layout, layout), desc])
        item.setData(0, Qt.ItemDataRole.UserRole, layout)
        item.setData(1, Qt.ItemDataRole.UserRole, variant)
        self.tree.addTopLevelItem(item)
        self.tree.setCurrentItem(item)

    def add_layout(self):
        dialog = LayoutDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.layouts.currentItem():
            self.append_layout(*dialog.selection())

    def remove_layout(self):
        item = self.tree.currentItem()
        if item and self.tree.topLevelItemCount() > 1:
            self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(item))

    def move(self, delta):
        item = self.tree.currentItem()
        if item is None:
            return
        i = self.tree.indexOfTopLevelItem(item)
        j = i + delta
        if 0 <= j < self.tree.topLevelItemCount():
            self.tree.takeTopLevelItem(i)
            self.tree.insertTopLevelItem(j, item)
            self.tree.setCurrentItem(item)

    def load(self):
        env = read_environment()
        layouts = env.get('XKB_DEFAULT_LAYOUT', 'us').split(',')
        variants = env.get('XKB_DEFAULT_VARIANT', '').split(',')
        for i, layout in enumerate(layouts):
            if layout.strip():
                self.append_layout(layout.strip(), variants[i].strip() if i < len(variants) else '')
        if not self.tree.topLevelItemCount():
            self.append_layout('us', '')
        self.select_code(self.model, env.get('XKB_DEFAULT_MODEL', ''))
        tree = read_xml()
        keyboard = tree.getroot().find('keyboard')
        keys = {b.get('key') for b in panel_bindings(keyboard)}
        switch = next((code for code, (_, bindings) in SHORTCUTS.items()
                       if keys == set(bindings)), KEEP if keys else '')
        if keys == {'Alt_R'}:
            switch = 'grp:toggle'
        self.select_code(self.switch, switch)
        self.rate.setValue(int(keyboard.findtext('repeatRate', '25')) if keyboard is not None else 25)
        self.delay.setValue(int(keyboard.findtext('repeatDelay', '600')) if keyboard is not None else 600)
        self.numlock.setChecked(keyboard is not None and keyboard.findtext('numlock', '').lower() in ('on', 'yes', 'true', '1'))

    @staticmethod
    def select_code(combo, code):
        index = combo.findData(code)
        if index < 0:
            combo.addItem(code, code)
            index = combo.count() - 1
        combo.setCurrentIndex(index)

    def save(self):
        try:
            # Validate XML before touching either configuration file.
            tree = read_xml()
            root = tree.getroot()
            keyboard = root.find('keyboard')
            if keyboard is None:
                keyboard = ET.SubElement(root, 'keyboard')
                ET.SubElement(keyboard, 'default')
            layouts, variants = [], []
            for i in range(self.tree.topLevelItemCount()):
                item = self.tree.topLevelItem(i)
                layouts.append(item.data(0, Qt.ItemDataRole.UserRole))
                variants.append(item.data(1, Qt.ItemDataRole.UserRole) or '')
            if not layouts or len(layouts) > 4:
                raise ValueError(QCoreApplication.translate('KeyboardSettings', 'Select between 1 and 4 keyboard layouts.'))
            old = read_environment()
            options = [v.strip() for v in old.get('XKB_DEFAULT_OPTIONS', '').split(',')
                       if v.strip() and not v.strip().startswith('grp:')]
            shortcut = self.switch.currentData() or ''
            update_panel_bindings(keyboard, shortcut)
            values = {'XKB_DEFAULT_LAYOUT': ','.join(layouts),
                      'XKB_DEFAULT_VARIANT': ','.join(variants),
                      'XKB_DEFAULT_MODEL': self.model.currentData() or '',
                      'XKB_DEFAULT_OPTIONS': ','.join(options)}
            old_variants = old.get('XKB_DEFAULT_VARIANT', '').split(',')
            old_count = len(old.get('XKB_DEFAULT_LAYOUT', 'us').split(','))
            old_variants = (old_variants + [''] * old_count)[:old_count]
            baseline = {'XKB_DEFAULT_LAYOUT': old.get('XKB_DEFAULT_LAYOUT', 'us'),
                        'XKB_DEFAULT_VARIANT': ','.join(old_variants),
                        'XKB_DEFAULT_MODEL': old.get('XKB_DEFAULT_MODEL', ''),
                        'XKB_DEFAULT_OPTIONS': old.get('XKB_DEFAULT_OPTIONS', '')}
            changed = values != baseline
            for tag, value in [('repeatRate', str(self.rate.value())),
                               ('repeatDelay', str(self.delay.value())),
                               ('numlock', 'on' if self.numlock.isChecked() else 'off')]:
                node = keyboard.find(tag)
                if node is None:
                    node = ET.SubElement(keyboard, tag)
                node.text = value
            CONFIG.mkdir(parents=True, exist_ok=True)
            for path in (ENV, RC):
                if path.exists():
                    shutil.copy2(path, path.with_name(path.name + '.bak'))
            if changed and QUTAQ_OVERRIDE.exists():
                shutil.copy2(QUTAQ_OVERRIDE, CONFIG / 'zz-qutaq-panel.env.bak')
            if changed:
                update_environment(values)
            ET.indent(tree, space='  ')
            tree.write(RC, encoding='utf-8', xml_declaration=True)
            if changed:
                QUTAQ_OVERRIDE.unlink(missing_ok=True)
            try:
                subprocess.run(['labwc', '--reconfigure'], check=True, timeout=10)
            except (OSError, subprocess.SubprocessError) as exc:
                QMessageBox.warning(self, QCoreApplication.translate('KeyboardSettings', 'Saved'), QCoreApplication.translate('KeyboardSettings', 'Settings saved, but reconfigure failed: %1').replace('%1', str(exc)))
                return
            message = QCoreApplication.translate('KeyboardSettings', 'Settings saved and LabWC reconfigured.')
            if changed:
                message += QCoreApplication.translate('KeyboardSettings', '\nIf layouts do not update, restart Qutaq Panel or the LabWC session.')
            QMessageBox.information(self, QCoreApplication.translate('KeyboardSettings', 'Saved'), message)
        except (OSError, ValueError, ET.ParseError) as exc:
            QMessageBox.critical(self, QCoreApplication.translate('KeyboardSettings', 'Error'), str(exc))


def main():
    app = QApplication(sys.argv)
    app.setDesktopFileName('qutaq-keyboard')
    app.setApplicationName('Qutaq Keyboard')
    translators = install_translations(app)
    app.setWindowIcon(QIcon.fromTheme("preferences-desktop-keyboard", QIcon.fromTheme("input-keyboard")))
    try:
        window = Window()
    except (OSError, ValueError, ET.ParseError) as exc:
        QMessageBox.critical(None, QCoreApplication.translate('KeyboardSettings', 'Configuration error'), str(exc))
        return 1
    window.show()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
