"""Opt-in GTK widget lifecycle checks: GTASKS_TEST_GTK=1 with a display available."""
import gc
import os
import shutil
import subprocess
import tempfile
import unittest
import weakref
from pathlib import Path

from gtasks.controllers.task_controller import TaskController
from gtasks.models.task import Task
from gtasks.models.task_list import TaskList
from gtasks.repositories.memory import InMemoryTaskRepository
from gtasks.repositories.registry import RepositoryRegistry
from gtasks.services.task_service import TaskService


@unittest.skipUnless(
    os.environ.get("GTASKS_TEST_GTK") == "1",
    "Requires an explicit GTK test session",
)
class WidgetMemoryLeakUITest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, Gio, GLib, Gtk

        cls.Adw, cls.Gio, cls.GLib, cls.Gtk = Adw, Gio, GLib, Gtk
        if not Gtk.init_check():
            raise unittest.SkipTest("No GTK display")
        Adw.init()
        cls.schemas = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.schemas.cleanup)
        schema = Path(__file__).resolve().parents[1] / "data/io.github.rafatosta.gtasks.gschema.xml"
        shutil.copy(schema, cls.schemas.name)
        subprocess.run(["glib-compile-schemas", "--strict", cls.schemas.name], check=True)
        cls.source = Gio.SettingsSchemaSource.new_from_directory(
            cls.schemas.name, Gio.SettingsSchemaSource.get_default(), False
        )

    def setUp(self):
        self.settings = self.Gio.Settings.new_full(
            self.source.lookup("io.github.rafatosta.gtasks", False),
            self.Gio.memory_settings_backend_new(),
            None,
        )
        self.settings.set_boolean("sync-on-startup", False)
        self.settings.set_boolean("restore-last-list", False)
        self.settings.set_int("sync-interval", 0)
        self.window = self.Adw.Window(default_width=640, default_height=480)
        self.addCleanup(self._cleanup_window)

    def _cleanup_window(self):
        self.window.destroy()
        self.drain()

    def drain(self, milliseconds: int = 40) -> None:
        loop = self.GLib.MainLoop()
        self.GLib.timeout_add(milliseconds, lambda: (loop.quit(), False)[1])
        loop.run()

    def collect(self) -> None:
        gc.collect()
        self.drain(30)
        gc.collect()

    def test_task_panel_rows_are_freed_on_refresh(self):
        from gtasks.views.task_panel import TaskPanel

        panel = TaskPanel(
            on_add_task=lambda _title: None,
            on_toggle_task=lambda _task_id, _done: None,
            on_task_action=lambda _task, _action: None,
            settings=self.settings,
        )
        self.window.set_content(panel)
        self.window.present()
        self.drain()

        tasks = [
            Task(id=str(i), list_id="l1", title=f"Task {i}", completed=(i >= 3))
            for i in range(6)
        ]
        panel.set_list(TaskList(id="l1", name="Work"))
        panel.show_tasks(tasks)
        self.drain()

        row_refs = []
        index = 0
        while row := panel._list_box.get_row_at_index(index):
            row_refs.append(weakref.ref(row))
            index += 1
        row_refs.extend(weakref.ref(row) for row in panel._completed_rows)
        del row
        self.assertEqual(len(row_refs), 6)

        panel.show_tasks(tasks)
        self.collect()
        self.assertEqual([ref() for ref in row_refs if ref() is not None], [])

    def test_sidebar_groups_and_rows_are_freed_on_refresh(self):
        from gtasks.views.list_sidebar import ListSidebar

        sidebar = ListSidebar(
            on_create_list=lambda _source: None,
            on_select_list=lambda _source, _list_id: None,
            on_edit_list=lambda _task_list: None,
            on_delete_list=lambda _task_list: None,
        )
        self.window.set_content(sidebar)
        self.window.present()
        self.drain()

        lists = [TaskList(id=f"l{i}", name=f"List {i}", source="google:1") for i in range(4)]
        sidebar.set_accounts([("google:1", "user@example.com")])
        sidebar.set_lists(lists, lists[0])
        self.drain()

        group = sidebar._groups["google:1"]
        group_ref = weakref.ref(group)
        row_refs = [weakref.ref(row) for row in group._rows]
        del group
        self.assertEqual(len(row_refs), 4)

        sidebar.set_accounts([("google:1", "user@example.com")])
        sidebar.set_lists(lists, lists[0])
        self.collect()
        self.assertIsNone(group_ref())
        self.assertEqual([ref() for ref in row_refs if ref() is not None], [])

    def test_task_editor_and_spellcheck_objects_are_freed_on_close(self):
        from gtasks.views.task_editor import create_task_editor

        self.window.present()
        self.drain()

        task = Task(id="1", list_id="l1", title="Edit me", notes="Some details")
        dialog = create_task_editor(task, lambda *_args: None, self.settings)
        dialog_ref = weakref.ref(dialog)
        dialog.present(self.window)
        self.drain()
        dialog.close()
        self.drain()
        del dialog
        self.collect()
        self.assertIsNone(dialog_ref())

    def test_main_window_alert_dialogs_are_freed_on_close(self):
        from gtasks.views.main_window import MainWindow

        app = self.Adw.Application(
            application_id="io.github.rafatosta.gtasks.LeakTest",
            flags=self.Gio.ApplicationFlags.NON_UNIQUE,
        )
        app.register(None)
        registry = RepositoryRegistry({"local": InMemoryTaskRepository()})
        service = TaskService(registry)
        list_a = service.create_list("List A")
        service.create_list("List B")
        task = service.create_task(list_a, "Sample task")
        controller = TaskController(service)
        controller.select_list(list_a.id, "local")
        main_window = MainWindow(app, controller, self.settings)
        self.addCleanup(lambda: (main_window.close(), self.drain()))
        main_window.present()
        self.drain()

        for trigger in (
            lambda: main_window._show_create_list_dialog("local"),
            lambda: main_window._show_edit_list_dialog(list_a),
            lambda: main_window._task_action(task, "subtask"),
            lambda: main_window._task_action(task, "move"),
        ):
            trigger()
            self.drain()
            dialog = main_window.get_visible_dialog()
            self.assertIsNotNone(dialog)
            ref = weakref.ref(dialog)
            dialog.close()
            self.drain()
            del dialog
            self.collect()
            self.assertIsNone(ref())


if __name__ == "__main__":
    unittest.main()
