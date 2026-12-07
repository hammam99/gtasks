"""Adaptive native editor for the task fields exposed by Google Tasks."""
from datetime import date, timedelta
from collections.abc import Callable
import weakref

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gio, GLib, Gtk

from gtasks.i18n import _
from gtasks.models.task import Task
from gtasks.views.spellcheck import attach_entry_spellcheck, create_details_view


def create_task_editor(
    task: Task, on_save: Callable, settings: Gio.Settings | None = None
) -> Adw.Dialog:
    dialog = Adw.Dialog(title=_("Edit Task"), content_width=440, content_height=550)
    toolbar = Adw.ToolbarView()
    header = Adw.HeaderBar(show_start_title_buttons=False, show_end_title_buttons=False)
    cancel = Gtk.Button(label=_("Cancel"))
    cancel.connect("clicked", lambda btn: (d := btn.get_ancestor(Adw.Dialog)) and d.close())
    header.pack_start(cancel)
    save = Gtk.Button(label=_("Save"))
    save.add_css_class("suggested-action")
    header.pack_end(save)
    toolbar.add_top_bar(header)

    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
    for side in ("top", "bottom", "start", "end"):
        getattr(body, f"set_margin_{side}")(18)
    group = Adw.PreferencesGroup()
    title = Adw.EntryRow(title=_("Title"), text=task.title)
    attach_entry_spellcheck(title, settings)
    group.add(title)
    body.append(group)

    details_group = Adw.PreferencesGroup(
        title=_("Details"), description=_("Right-click to see suggestions and choose a language.")
    )
    notes = create_details_view(task.notes, settings)
    notes.set_sensitive(not task.assigned)
    if task.assigned:
        details_group.set_description(_("The details of this task are managed by Google."))
    notes_scroll = Gtk.ScrolledWindow(min_content_height=100)
    notes_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    notes_scroll.add_css_class("card")
    notes_scroll.set_child(notes)
    notes.update_property([Gtk.AccessibleProperty.LABEL], [_("Task Details")])
    details_group.add(notes_scroll)
    body.append(details_group)

    date_group = Adw.PreferencesGroup(title=_("Date"), description=_("The day scheduled for this task."))
    enabled = Adw.SwitchRow(title=_("Set a Date"), active=task.due is not None)
    date_group.add(enabled)
    calendar = Gtk.Calendar()
    calendar.set_show_day_names(True)
    if task.due:
        calendar.select_day(GLib.DateTime.new_from_iso8601(task.due + "T12:00:00Z", None))
    popover = Gtk.Popover()
    popover.set_child(calendar)
    date_button = Gtk.MenuButton(popover=popover, hexpand=True)
    date_button.set_sensitive(enabled.get_active())

    calendar_ref = weakref.ref(calendar)
    date_button_ref = weakref.ref(date_button)
    enabled_ref = weakref.ref(enabled)

    def update_date(*_args):
        cal = calendar_ref()
        btn = date_button_ref()
        if cal is not None and btn is not None:
            btn.set_label(cal.get_date().format("%x"))

    calendar.connect("day-selected", update_date)
    update_date()
    def toggle_date(switch, _param):
        btn = date_button_ref()
        if btn is not None:
            btn.set_sensitive(switch.get_active())
    enabled.connect("notify::active", toggle_date)
    dates = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    dates.set_margin_top(8)
    dates.append(date_button)
    for label, offset in ((_("Today"), 0), (_("Tomorrow"), 1)):
        button = Gtk.Button(label=label)
        def choose(_button, days=offset):
            cal = calendar_ref()
            sw = enabled_ref()
            if cal is not None and sw is not None:
                day = date.today() + timedelta(days=days)
                cal.select_day(GLib.DateTime.new_from_iso8601(day.isoformat() + "T12:00:00Z", None))
                sw.set_active(True)
        button.connect("clicked", choose)
        dates.append(button)
    date_group.add(dates)
    body.append(date_group)

    error_label = Gtk.Label(wrap=True, xalign=0, visible=False)
    error_label.add_css_class("error")
    body.append(error_label)
    scroll = Gtk.ScrolledWindow(vexpand=True)
    scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scroll.set_child(body)
    toolbar.set_content(scroll)
    dialog.set_child(toolbar)

    dialog_ref = weakref.ref(dialog)
    toolbar_ref = weakref.ref(toolbar)
    title_ref = weakref.ref(title)
    notes_ref = weakref.ref(notes)
    save_ref = weakref.ref(save)
    error_ref = weakref.ref(error_label)

    def validate(*_args):
        title_row = title_ref()
        save_btn = save_ref()
        if title_row is not None and save_btn is not None:
            save_btn.set_sensitive(bool(title_row.get_text().strip()))
    title.connect("changed", validate)
    validate()

    def submit(_button):
        dlg = dialog_ref()
        tb = toolbar_ref()
        title_row = title_ref()
        notes_view = notes_ref()
        cal = calendar_ref()
        sw = enabled_ref()
        if None in (dlg, tb, title_row, notes_view, cal, sw):
            return
        buffer = notes_view.get_buffer()
        text = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
        due = cal.get_date().format("%Y-%m-%d") if sw.get_active() else None
        tb.set_sensitive(False)
        dlg.set_can_close(False)
        def succeeded(_result):
            target_dlg = dialog_ref()
            if target_dlg is not None:
                target_dlg.set_can_close(True)
                target_dlg.close()
        def failed(error):
            target_dlg = dialog_ref()
            target_tb = toolbar_ref()
            target_err = error_ref()
            if target_dlg is not None:
                target_dlg.set_can_close(True)
            if target_tb is not None:
                target_tb.set_sensitive(True)
            if target_err is not None:
                target_err.set_label(str(error) if isinstance(error, (ValueError, RuntimeError))
                                     else _("The task could not be saved. Try again."))
                target_err.set_visible(True)
        on_save(title_row.get_text(), None if task.assigned else text, due, succeeded, failed)
    save.connect("clicked", submit)
    return dialog
