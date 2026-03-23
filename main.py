import json
import logging
import os
import subprocess
import threading
import uuid
from pathlib import Path
from typing import Optional

from helios_client import HeliosClient

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango

DEFAULT_AGENT_URL = os.environ.get("GNOME_AI_SYSTEM_AGENT_URL", "http://127.0.0.1:8712")
DEFAULT_INDEXER_URL = os.environ.get("GNOME_AI_INDEXER_URL", "http://127.0.0.1:8713")
USER_SHARE_HOME = Path(os.environ.get("GNOME_AI_USER_SHARE", Path.home() / ".local/share/gnome-ai-assistant"))
SYSTEM_INFO_SCRIPT = Path(os.environ.get("GNOME_AI_SYSTEM_INFO_SCRIPT", USER_SHARE_HOME / "scripts/system_info_v2.sh"))
DOC_PREFIXES = ("@docs", "@files", "/files", "/rag", "/docs", "/searchdocs")
SYSTEM_PREFIXES = ("@system", "/system", "/sys", "@sys")


LOG_DIR = USER_SHARE_HOME / "logs"
GTK_LOG_FILE = LOG_DIR / "helios-gtk.log"


def _build_logger() -> logging.Logger:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("helios.gtk")
    if not logger.handlers:
        logger.setLevel(logging.INFO)
        handler = logging.FileHandler(GTK_LOG_FILE, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
        logger.propagate = False
    return logger


class MessageRow(Gtk.Box):
    def __init__(self, role: str, text: str = "", is_typing: bool = False, assistant_name: str = "Aster"):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL)
        self.role = role
        self._citations = []
        self.set_hexpand(True)

        align = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        align.set_hexpand(True)

        bubble = Adw.Bin()
        bubble.add_css_class("card")
        bubble.add_css_class("user-bubble" if role == "user" else "assistant-bubble")
        bubble.set_size_request(0, -1)

        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        inner.set_margin_top(10)
        inner.set_margin_bottom(10)
        inner.set_margin_start(12)
        inner.set_margin_end(12)
        bubble.set_child(inner)

        header = Gtk.Label(xalign=0)
        header.add_css_class("caption")
        header.set_text("You" if role == "user" else assistant_name)
        inner.append(header)

        self.label = Gtk.Label(xalign=0)
        self.label.set_wrap(True)
        self.label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.label.set_selectable(True)
        self.label.set_text(text)
        inner.append(self.label)

        self.footer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        inner.append(self.footer)
        if is_typing:
            typing = Gtk.Label(xalign=0)
            typing.add_css_class("dim-label")
            typing.set_text("Thinking…")
            self.footer.append(typing)

        bubble_overlay = Gtk.Overlay()
        bubble_overlay.set_child(bubble)

        self.copy_button = Gtk.Button(label="Copy")
        self.copy_button.add_css_class("flat")
        self.copy_button.add_css_class("message-copy")
        self.copy_button.set_halign(Gtk.Align.END)
        self.copy_button.set_valign(Gtk.Align.START)
        self.copy_button.set_margin_top(6)
        self.copy_button.set_margin_end(6)
        self.copy_button.set_opacity(0.0)
        self.copy_button.set_sensitive(False)
        bubble_overlay.add_overlay(self.copy_button)

        motion = Gtk.EventControllerMotion()
        motion.connect("enter", self._on_hover_enter)
        motion.connect("leave", self._on_hover_leave)
        bubble_overlay.add_controller(motion)
        self.copy_button.connect("clicked", self._on_copy_clicked)

        wrapper = Gtk.Box()
        wrapper.set_hexpand(False)
        wrapper.set_margin_start(8)
        wrapper.set_margin_end(8)
        wrapper.append(bubble_overlay)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        if role == "user":
            align.append(spacer)
            align.append(wrapper)
        else:
            align.append(wrapper)
            align.append(spacer)
        self.append(align)

    def _on_hover_enter(self, *_):
        self.copy_button.set_opacity(1.0)
        self.copy_button.set_sensitive(True)

    def _on_hover_leave(self, *_):
        self.copy_button.set_opacity(0.0)
        self.copy_button.set_sensitive(False)

    def _on_copy_clicked(self, *_):
        clipboard = self.get_display().get_clipboard()
        clipboard.set_content(Gdk.ContentProvider.new_for_value(self.label.get_text() or ""))

    def set_text(self, text: str):
        self.label.set_text(text or "")

    def append_text(self, text: str):
        self.label.set_text((self.label.get_text() or "") + (text or ""))

    def set_citations(self, citations: list[dict]):
        self._citations = citations or []


class SchedulerDialog(Gtk.Dialog):
    def __init__(self, parent):
        super().__init__(transient_for=parent, modal=True, title="Indexer schedule")
        self.set_default_size(420, -1)
        self.add_button("Close", Gtk.ResponseType.CANCEL)
        self.add_button("Save", Gtk.ResponseType.ACCEPT)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)

        self.name_entry = Gtk.Entry()
        self.name_entry.set_text("Background indexing")
        self.schedule_entry = Gtk.Entry()
        self.schedule_entry.set_text("@hourly")
        self.max_files_entry = Gtk.Entry()
        self.max_files_entry.set_placeholder_text("optional")

        for label, widget in [
            ("Job name", self.name_entry),
            ("Schedule (@hourly, @daily, */15 * * * *)", self.schedule_entry),
            ("Max files per run", self.max_files_entry),
        ]:
            box.append(Gtk.Label(label=label, xalign=0))
            box.append(widget)

        self.get_content_area().append(box)


class ChatWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application):
        super().__init__(application=app)
        self.set_title("Helios")
        self.set_default_size(920, 700)

        self.agent_url = DEFAULT_AGENT_URL.rstrip("/")
        self.indexer_url = DEFAULT_INDEXER_URL.rstrip("/")
        self.allowed_paths = []
        self._agent_health = {}
        self._indexer_health = {}
        self._agent_ready = False
        self._indexer_ready = False
        self._agent_error = None
        self._indexer_error = None
        self.session_id = str(uuid.uuid4())
        self._connected_once = False
        self._connect_in_flight = False
        self._stream_cancel = threading.Event()
        self._active_response = None
        self._streaming_row: Optional[MessageRow] = None
        self._stream_buffer = ""
        self._flush_id = None
        self._last_citations = []
        self._last_rag_debug = None
        self._last_routing = None
        self._auto_scroll = True
        self._pending_new_msgs = False
        self._bottom_threshold_px = 40
        self.debug_rag = False
        self._logger = _build_logger()
        self._last_logged_agent_error = None
        self._last_logged_indexer_error = None

        header = Adw.HeaderBar()
        self._assistant_name = "Aster"
        self._title = Adw.WindowTitle(title="Helios", subtitle="Brain offline · Librarian offline")
        header.set_title_widget(self._title)

        self.action_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.action_row.add_css_class("titlebar-actions")

        self.schedule_btn = Gtk.Button(label="Indexing")
        self.schedule_btn.connect("clicked", self.on_schedule_clicked)
        self.action_row.append(self.schedule_btn)

        self.settings_btn = Gtk.Button(label="Settings")
        self.settings_btn.connect("clicked", self.on_settings_clicked)
        self.action_row.append(self.settings_btn)

        self.debug_toggle = Gtk.ToggleButton(label="RAG Debug")
        self.debug_toggle.set_active(False)
        self.debug_toggle.set_visible(False)
        self.debug_toggle.connect("toggled", self.on_debug_toggled)
        self.action_row.append(self.debug_toggle)

        self.allow_path_btn = Gtk.Button(label="Allow Folder…")
        self.allow_path_btn.set_sensitive(False)
        self.allow_path_btn.connect("clicked", self.on_allow_folder_clicked)
        self.action_row.append(self.allow_path_btn)

        root = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=12,
            margin_top=12,
            margin_bottom=12,
            margin_start=12,
            margin_end=12,
        )
        root.set_vexpand(True)

        root.append(self.action_row)

        self.chat_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.chat_box.set_vexpand(True)

        self.scroller = Gtk.ScrolledWindow()
        self.scroller.set_hexpand(True)
        self.scroller.set_vexpand(True)
        self.scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroller.set_child(self.chat_box)
        self.scroller.get_vadjustment().connect("value-changed", self._on_vadj_changed)

        overlay = Gtk.Overlay()
        overlay.set_child(self.scroller)
        self.new_msgs_btn = Gtk.Button(label="↓ New messages")
        self.new_msgs_btn.add_css_class("pill")
        self.new_msgs_btn.set_halign(Gtk.Align.CENTER)
        self.new_msgs_btn.set_valign(Gtk.Align.END)
        self.new_msgs_btn.set_margin_bottom(12)
        self.new_msgs_btn.set_visible(False)
        self.new_msgs_btn.connect("clicked", self._on_new_msgs_clicked)
        overlay.add_overlay(self.new_msgs_btn)

        card = Adw.Bin()
        card.add_css_class("card")
        card.set_child(overlay)
        card.set_vexpand(True)
        root.append(card)

        input_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.entry = Gtk.Entry()
        self.entry.set_placeholder_text("Checking services…")
        self.entry.connect("activate", self.on_send_clicked)
        self.entry.set_sensitive(False)
        self.entry.set_hexpand(True)
        input_row.append(self.entry)

        self.send_btn = Gtk.Button(label="Send")
        self.send_btn.set_sensitive(False)
        self.send_btn.connect("clicked", self.on_send_clicked)
        input_row.append(self.send_btn)

        self.cancel_btn = Gtk.Button(label="Cancel")
        self.cancel_btn.set_sensitive(False)
        self.cancel_btn.connect("clicked", self.on_cancel_clicked)
        input_row.append(self.cancel_btn)
        root.append(input_row)

        footer_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.status = Gtk.Label(xalign=0)
        self.status.add_css_class("status-label")
        self.status.set_hexpand(True)
        self.status.set_wrap(True)
        self.status.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.status.set_max_width_chars(120)
        footer_row.append(self.status)

        self.agent_dot = Gtk.Label(label="●")
        self.agent_dot.add_css_class("service-dot")
        self.agent_dot.set_tooltip_text("Agent connection")
        footer_row.append(self.agent_dot)

        self.indexer_dot = Gtk.Label(label="●")
        self.indexer_dot.add_css_class("service-dot")
        self.indexer_dot.set_tooltip_text("Indexer connection")
        footer_row.append(self.indexer_dot)

        root.append(footer_row)

        self.toast_overlay = Adw.ToastOverlay()
        self.toast_overlay.set_child(root)

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(header)
        toolbar.set_content(self.toast_overlay)
        self.set_content(toolbar)

        self.client = HeliosClient(self.agent_url, self.indexer_url)
        self._service_poll_id = 0
        self.connect("close-request", self.on_close_request)
        self._update_connection_dots()
        self._update_controls_enabled()
        self.set_status("Starting up…")
        self.refresh_backend_state()
        self._start_service_polling()
        self.connect_to_agent()


    def _start_service_polling(self):
        if self._service_poll_id:
            return
        self._service_poll_id = GLib.timeout_add_seconds(2, self._poll_service_state)

    def _poll_service_state(self):
        try:
            self.refresh_backend_state()
        except Exception:
            # refresh_backend_state already handles its own worker errors.
            pass
        return True

    def _stop_service_polling(self):
        if self._service_poll_id:
            GLib.source_remove(self._service_poll_id)
            self._service_poll_id = 0

    def show_toast(self, text: str, timeout: int = 3):
        toast = Adw.Toast.new(text)
        toast.set_timeout(timeout)
        self.toast_overlay.add_toast(toast)

    def set_status(self, text: str):
        self.status.set_text(text)

    def _log_error_once(self, kind: str, error_text: str | None):
        if not error_text:
            if kind == "agent":
                self._last_logged_agent_error = None
            else:
                self._last_logged_indexer_error = None
            return

        attr = "_last_logged_agent_error" if kind == "agent" else "_last_logged_indexer_error"
        if getattr(self, attr) == error_text:
            return
        setattr(self, attr, error_text)
        self._logger.error("%s service error: %s", kind, error_text)

    def _current_status_summary(self) -> str:
        if not self._agent_ready and not self._indexer_ready:
            return "Error: agent and indexer are offline"
        if not self._agent_ready:
            return "Error: agent is offline"
        if not self._indexer_ready:
            return "Error: indexer is offline"

        details = ["Ready", f"allowed folders: {len(self.allowed_paths)}"]
        wake_error = self._agent_health.get("wake_error")
        if wake_error:
            details.append("LLM warm issue")
        elif self._agent_health.get("wake_completed"):
            details.append("LLM warm")

        vec_status = self._indexer_health.get("vec_status")
        if vec_status:
            details.append(f"vec={vec_status}")
        reranker_status = self._indexer_health.get("reranker_status")
        if reranker_status:
            details.append(f"reranker={reranker_status}")
        return " · ".join(details)

    def _set_service_state(
        self,
        *,
        agent_ready: bool | None = None,
        indexer_ready: bool | None = None,
        agent_error: str | None = None,
        indexer_error: str | None = None,
        allowed_paths: list[str] | None = None,
        agent_health: dict | None = None,
        indexer_health: dict | None = None,
    ):
        if agent_ready is not None:
            self._agent_ready = bool(agent_ready)
        if indexer_ready is not None:
            self._indexer_ready = bool(indexer_ready)
        if agent_error is not None or agent_ready is not None:
            self._agent_error = agent_error
        if indexer_error is not None or indexer_ready is not None:
            self._indexer_error = indexer_error
        if allowed_paths is not None:
            self.allowed_paths = allowed_paths
        if agent_health is not None:
            self._agent_health = agent_health
        if indexer_health is not None:
            self._indexer_health = indexer_health
        self._refresh_readiness_ui()

    def _apply_service_state(self, payload: dict):
        self._set_service_state(**payload)
        return False

    def _refresh_readiness_ui(self):
        self._log_error_once("agent", None if self._agent_ready else self._agent_error)
        self._log_error_once("indexer", None if self._indexer_ready else self._indexer_error)

        subtitle_parts = [
            "Brain ready" if self._agent_ready else "Brain offline",
            "Librarian ready" if self._indexer_ready else "Librarian offline",
        ]
        if self._indexer_ready:
            subtitle_parts.append(f"{len(self.allowed_paths)} folders allowed")
        self._title.set_subtitle(" · ".join(subtitle_parts))
        self._update_connection_dots()
        self._update_controls_enabled()
        self.set_status(self._current_status_summary())

    def _set_dot_state(self, dot: Gtk.Label, connected: bool):
        classes = dot.get_css_classes()
        for cls in ("dot-online", "dot-offline"):
            if cls in classes:
                dot.remove_css_class(cls)
        dot.add_css_class("dot-online" if connected else "dot-offline")

    def _update_connection_dots(self):
        self._set_dot_state(self.agent_dot, self._agent_ready)
        self._set_dot_state(self.indexer_dot, self._indexer_ready)

    def _update_controls_enabled(self):
        agent_ok = self._agent_ready and self._connected_once and not self._connect_in_flight
        indexer_ok = self._indexer_ready
        streaming = self.cancel_btn.get_sensitive()

        self.entry.set_sensitive(agent_ok and not streaming)
        self.send_btn.set_sensitive(agent_ok and not streaming)
        self.cancel_btn.set_sensitive(agent_ok and streaming)
        self.schedule_btn.set_sensitive(indexer_ok)
        self.allow_path_btn.set_sensitive(indexer_ok)
        rag_toggle_visible = self.debug_toggle.get_visible()
        self.debug_toggle.set_sensitive(agent_ok and rag_toggle_visible)
        self.scroller.set_sensitive(agent_ok and indexer_ok)
        self.action_row.set_sensitive(True)
        self.settings_btn.set_sensitive(True)

    def on_debug_toggled(self, button: Gtk.ToggleButton):
        self.debug_rag = bool(button.get_active())
        self.show_toast("RAG debug enabled" if self.debug_rag else "RAG debug disabled", timeout=2)

    def _set_input_ready(self, ready: bool, assistant_name: str = "Aster"):
        self.entry.set_placeholder_text(f"Message {assistant_name}…" if ready else "Connecting…")
        self._update_controls_enabled()

    def _set_streaming_ui(self, streaming: bool):
        self.cancel_btn.set_sensitive(streaming)
        self._update_controls_enabled()

    def _update_identity(self, assistant_name: str):
        self._assistant_name = assistant_name or "Aster"
        self.set_title(f"Helios — {self._assistant_name}")
        self._title.set_title(f"Helios — {self._assistant_name}")
        self._set_input_ready(self._connected_once, self._assistant_name)

    def _is_near_bottom(self) -> bool:
        vadj = self.scroller.get_vadjustment()
        bottom = vadj.get_upper() - vadj.get_page_size()
        return (bottom - vadj.get_value()) <= self._bottom_threshold_px

    def _on_vadj_changed(self, *_):
        if self._is_near_bottom():
            self._auto_scroll = True
            self._pending_new_msgs = False
            self.new_msgs_btn.set_visible(False)
        else:
            self._auto_scroll = False

    def _on_new_msgs_clicked(self, *_):
        self._pending_new_msgs = False
        self.new_msgs_btn.set_visible(False)
        self._auto_scroll = True
        self.scroll_to_bottom(force=True)

    def scroll_to_bottom(self, force: bool = False):
        if not force and not self._auto_scroll:
            return
        vadj = self.scroller.get_vadjustment()
        vadj.set_value(max(0, vadj.get_upper() - vadj.get_page_size()))

    def _deferred_scroll_to_bottom(self, force: bool = False):
        def do_scroll():
            self.scroll_to_bottom(force)
            return False
        GLib.idle_add(do_scroll)
        GLib.timeout_add(35, do_scroll)
        GLib.timeout_add(90, do_scroll)
        return False

    def add_bubble(self, role: str, text: str, is_typing: bool = False) -> MessageRow:
        row = MessageRow(role=role, text=text, is_typing=is_typing, assistant_name=self._assistant_name)
        self.chat_box.append(row)
        return row

    def _queue_stream_flush(self):
        if self._flush_id is None:
            self._flush_id = GLib.timeout_add(30, self._flush_stream)
        return False

    def _flush_stream(self):
        # If text arrived before the GTK row was created, keep retrying.
        if self._stream_buffer and self._streaming_row is None:
            return True

        if self._streaming_row and self._stream_buffer:
            self._streaming_row.append_text(self._stream_buffer)
            self._stream_buffer = ""
            if self._auto_scroll:
                GLib.idle_add(self._deferred_scroll_to_bottom, True)
            else:
                self._pending_new_msgs = True
                GLib.idle_add(self.new_msgs_btn.set_visible, True)

        self._flush_id = None
        return False

    def _focus_entry(self):
        self.entry.grab_focus()
        self.entry.set_position(-1)
        return False

    def _ready_for_next_turn(self):
        self._deferred_scroll_to_bottom(True)
        self._set_streaming_ui(False)
        GLib.idle_add(self._focus_entry)
        return False

    def _finalize_stream_row(self, row: MessageRow | None):
        if row is not None and self._stream_buffer:
            row.append_text(self._stream_buffer)
            self._stream_buffer = ""

        if row is not None:
            row.set_citations(self._last_citations)
            self._attach_footer(row)

        if self.debug_rag and (self._last_routing or self._last_rag_debug):
            self._add_debug_bubble()

        self._deferred_scroll_to_bottom(True)
        GLib.idle_add(self._ready_for_next_turn)
        self.set_status("Done" if not self._stream_cancel.is_set() else "Canceled")
        return False

    def _attach_footer(self, row: MessageRow):
        child = row.footer.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            row.footer.remove(child)
            child = nxt
        if row._citations:
            cites = Gtk.Label(xalign=0)
            cites.set_selectable(True)
            cites.set_wrap(True)
            lines = []
            for item in row._citations[:6]:
                path = item.get("path", "")
                chunk = item.get("chunk_index", "?")
                score = item.get("score")
                base = f"{Path(path).name} · chunk {chunk}"
                if score is not None:
                    try:
                        base += f" · score {float(score):.2f}"
                    except Exception:
                        pass
                lines.append(base)
            cites.set_text("Sources: " + " | ".join(lines))
            row.footer.append(cites)

    def _add_debug_bubble(self):
        parts = []
        if self._last_routing:
            parts.append("Routing")
            parts.append(json.dumps(self._last_routing, indent=2))
        if self._last_rag_debug:
            parts.append("RAG")
            parts.append(json.dumps(self._last_rag_debug, indent=2))
        if parts:
            self.add_bubble("assistant", "\n\n".join(parts))

    def _system_info(self) -> dict:
        if not SYSTEM_INFO_SCRIPT.exists():
            return {"error": f"missing script: {SYSTEM_INFO_SCRIPT}"}
        try:
            out = subprocess.check_output([str(SYSTEM_INFO_SCRIPT)], stderr=subprocess.STDOUT, timeout=10)
            raw = out.decode("utf-8", errors="replace").strip()
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                return {"raw": raw}
        except Exception as exc:
            return {"error": str(exc)}

    def refresh_backend_state(self):
        def work():
            state = self.client.fetch_service_state(timeout=5)
            if state.agent_ready:
                GLib.idle_add(self._update_identity, state.agent_health.get("assistant_name") or "Aster")

            GLib.idle_add(
                self._apply_service_state,
                {
                    "agent_ready": state.agent_ready,
                    "indexer_ready": state.indexer_ready,
                    "agent_error": state.agent_error,
                    "indexer_error": state.indexer_error,
                    "allowed_paths": state.allowed_paths,
                    "agent_health": state.agent_health,
                    "indexer_health": state.indexer_health,
                },
            )

        threading.Thread(target=work, daemon=True).start()

    def connect_to_agent(self, force: bool = False):
        if self._connect_in_flight:
            return
        if self._connected_once and not force:
            return
        self._connect_in_flight = True
        self._set_input_ready(False)
        self._update_controls_enabled()
        self.set_status("Connecting to Helios…")

        def work():
            try:
                data = self.client.connect_assistant(
                    session_id=self.session_id,
                    assistant_name=self._assistant_name,
                    client_version="HeliosGTK-1.0.0",
                    timeout=30,
                )

                def done():
                    self._connected_once = True
                    self._connect_in_flight = False
                    self.session_id = data.get("session_id") or self.session_id
                    assistant_name = data.get("assistant_name") or "Aster"
                    self._update_identity(assistant_name)
                    self._set_input_ready(True, assistant_name)
                    self._set_service_state(agent_ready=True, agent_error=None)
                    initial_messages = data.get("initial_messages") or []
                    if self.chat_box.get_first_child() is None:
                        rendered = False
                        for item in initial_messages:
                            content = (item.get("content") or "").strip()
                            if content:
                                self.add_bubble("assistant", content)
                                rendered = True
                        if not rendered:
                            intro = (data.get("intro") or "").strip()
                            if intro:
                                self.add_bubble("assistant", intro)
                                rendered = True
                        if rendered:
                            self._deferred_scroll_to_bottom(True)
                    self.set_status("Connected")
                    self.refresh_backend_state()
                    return False

                GLib.idle_add(done)
            except Exception as exc:
                err_text = str(exc)

                def fail():
                    self._connect_in_flight = False
                    self._logger.error("agent connect failed: %s", err_text)
                    self._set_service_state(agent_ready=False, agent_error=f"Connect failed: {err_text}")
                    self.add_bubble("assistant", "Could not connect to the agent. See log for details.")
                    return False

                GLib.idle_add(fail)

        threading.Thread(target=work, daemon=True).start()

    def on_close_request(self, *_):
        self._stop_service_polling()
        session_id = self.session_id

        def work():
            try:
                self.client.flush_session(session_id, timeout=3)
            except Exception:
                pass

        threading.Thread(target=work, daemon=True).start()
        return False

    def on_cancel_clicked(self, *_):
        if self._stream_cancel.is_set():
            return
        self._stream_cancel.set()
        if self._active_response is not None:
            try:
                self._active_response.close()
            except Exception:
                pass
        self._active_response = None
        self.add_bubble("assistant", "[Cancelled]")
        self.set_status("Cancelled")
        self._deferred_scroll_to_bottom(True)
        self._set_streaming_ui(False)
        GLib.idle_add(self._focus_entry)

    def _message_requests_docs(self, msg: str) -> bool:
        normalized = (msg or "").strip().lower()
        if not normalized:
            return False
        starts_with_prefix = normalized.startswith(DOC_PREFIXES)
        if starts_with_prefix:
            if not self.allowed_paths:
                GLib.idle_add(self.show_toast, "No folders allowed for indexing yet")
                return False
            return True
        if not self.allowed_paths:
            return False
        hints = (
            "my files", "in my files", "from my files",
            "search my files", "find in my files", "recipe i have",
            "/files", "@files",
        )
        return any(hint in normalized for hint in hints)

    def _message_requests_system(self, msg: str) -> bool:
        normalized = (msg or "").strip().lower()
        return bool(normalized) and normalized.startswith(SYSTEM_PREFIXES)

    def on_send_clicked(self, *_):
        msg = self.entry.get_text().strip()
        if not msg or self._connect_in_flight:
            return

        self.entry.set_text("")
        self._pending_new_msgs = False
        self.new_msgs_btn.set_visible(False)
        self._auto_scroll = True

        self.add_bubble("user", msg)
        GLib.idle_add(self._deferred_scroll_to_bottom, True)

        # Move focus away from the text entry before disabling it.
        self.send_btn.grab_focus()

        self._stream_cancel.clear()
        GLib.idle_add(self._set_streaming_ui, True)
        self._stream_buffer = ""
        self._last_citations = []
        self._last_rag_debug = None
        self._last_routing = None

        def work():
            try:
                def create_streaming_row():
                    self._pending_new_msgs = False
                    self.new_msgs_btn.set_visible(False)
                    self._auto_scroll = True
                    self._streaming_row = self.add_bubble("assistant", "", is_typing=True)
                    self._deferred_scroll_to_bottom(True)

                    if self._stream_buffer:
                        GLib.idle_add(self._queue_stream_flush)

                    return False

                GLib.idle_add(create_streaming_row)

                payload = {
                    "message": msg,
                    "session_id": self.session_id,
                    "use_rag": self._message_requests_docs(msg),
                    "debug_rag": self.debug_rag,
                    "indexer_url": self.indexer_url,
                    "system_context": self._system_info() if self._message_requests_system(msg) else None,
                }

                self._active_response = self.client.open_chat_stream(payload, timeout=300)
                for evt in self._active_response.iter_events():
                    if self._stream_cancel.is_set():
                        break
                    if evt.event == "delta":
                        delta = evt.data.get("delta", "") or evt.data.get("raw", "")
                        if delta:
                            self._stream_buffer += delta
                            GLib.idle_add(self._queue_stream_flush)
                    elif evt.event == "citations":
                        self._last_citations = evt.data.get("citations", []) or []
                    elif evt.event == "routing":
                        self._last_routing = evt.data
                    elif evt.event == "rag":
                        self._last_rag_debug = evt.data
                    elif evt.event == "error":
                        err = evt.data.get("error") or evt.data.get("raw") or "Unknown agent error"
                        self._logger.error("agent stream error: %s", err)
                        GLib.idle_add(self.add_bubble, "assistant", "Agent error. See log for details.")
                        break
                    elif evt.event == "done":
                        break

                if self._flush_id is not None:
                    GLib.idle_add(self._flush_stream)

            finally:
                GLib.idle_add(self._finalize_stream_row, self._streaming_row)
                self._streaming_row = None
                if self._active_response is not None:
                    try:
                        self._active_response.close()
                    except Exception:
                        pass
                self._active_response = None

        threading.Thread(target=work, daemon=True).start()

    def on_settings_clicked(self, *_):
        dialog = Gtk.Dialog(transient_for=self, modal=True, title="Settings")
        dialog.set_default_size(420, -1)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Save", Gtk.ResponseType.ACCEPT)

        agent_entry = Gtk.Entry()
        agent_entry.set_text(self.agent_url)
        indexer_entry = Gtk.Entry()
        indexer_entry.set_text(self.indexer_url)
        show_rag_debug = Gtk.CheckButton(label="Show RAG Debug button")
        show_rag_debug.set_active(self.debug_toggle.get_visible())

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)
        for label, widget in [("System-agent URL", agent_entry), ("Indexer URL", indexer_entry)]:
            box.append(Gtk.Label(label=label, xalign=0))
            box.append(widget)
        box.append(show_rag_debug)
        dialog.get_content_area().append(box)

        def on_response(dlg, resp):
            if resp == Gtk.ResponseType.ACCEPT:
                self.agent_url = (agent_entry.get_text().strip() or DEFAULT_AGENT_URL).rstrip("/")
                self.indexer_url = (indexer_entry.get_text().strip() or DEFAULT_INDEXER_URL).rstrip("/")
                self.client.configure(agent_url=self.agent_url, indexer_url=self.indexer_url)
                self.debug_toggle.set_visible(show_rag_debug.get_active())
                if not show_rag_debug.get_active():
                    self.debug_toggle.set_active(False)
                    self.debug_rag = False
                self._connected_once = False
                self.refresh_backend_state()
                self.connect_to_agent(force=True)
                self._update_controls_enabled()
            dlg.destroy()

        dialog.connect("response", on_response)
        dialog.present()

    def on_schedule_clicked(self, *_):
        dialog = SchedulerDialog(self)

        def on_response(dlg, resp):
            if resp == Gtk.ResponseType.ACCEPT:
                payload = {
                    "name": dlg.name_entry.get_text().strip() or "Background indexing",
                    "schedule": dlg.schedule_entry.get_text().strip() or "@hourly",
                    "enabled": True,
                }
                max_files = dlg.max_files_entry.get_text().strip()
                if max_files.isdigit():
                    payload["max_files_per_run"] = int(max_files)

                def work():
                    try:
                        self.client.create_schedule(payload, timeout=15)
                        GLib.idle_add(self.show_toast, "Indexer schedule saved")
                    except Exception as exc:
                        GLib.idle_add(self.show_toast, f"Schedule failed: {exc}")

                threading.Thread(target=work, daemon=True).start()
            dlg.destroy()

        dialog.connect("response", on_response)
        dialog.present()

    def on_allow_folder_clicked(self, *_):
        def handle_path(path):
            if not path:
                return
            self.allow_path_btn.set_sensitive(False)
            self.set_status("Allowing folder…")

            def work():
                try:
                    data = self.client.allow_path(path, timeout=15)
                    allowed_paths = data.get("allowed_paths", []) or []
                    GLib.idle_add(self._apply_service_state, {"indexer_ready": True, "indexer_error": None, "allowed_paths": allowed_paths})
                    GLib.idle_add(self.show_toast, f"Allowed folders: {len(allowed_paths)}")
                except Exception as exc:
                    GLib.idle_add(self._apply_service_state, {"indexer_ready": False, "indexer_error": f"Allow folder failed: {exc}"})
                    GLib.idle_add(self.show_toast, f"Allow folder failed: {exc}")
                finally:
                    GLib.idle_add(self.refresh_backend_state)

            threading.Thread(target=work, daemon=True).start()

        if hasattr(Gtk, "FileDialog"):
            dialog = Gtk.FileDialog(title="Allow folder for indexing")

            def on_select(dlg, result):
                try:
                    folder = dlg.select_folder_finish(result)
                except Exception:
                    return
                path = folder.get_path() if folder else None
                handle_path(path)

            dialog.select_folder(self, None, on_select)
            return

        chooser = Gtk.FileChooserNative(
            title="Allow folder for indexing",
            transient_for=self,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
            accept_label="_Select",
            cancel_label="_Cancel",
        )

        def on_response(dlg, response_id):
            if response_id != Gtk.ResponseType.ACCEPT:
                dlg.destroy()
                return
            file = dlg.get_file()
            path = file.get_path() if file else None
            dlg.destroy()
            handle_path(path)

        chooser.connect("response", on_response)
        chooser.show()


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id="com.roberteanes.Helios")
        Adw.init()

        self._css_loaded = False

    def _ensure_css_loaded(self):
        if self._css_loaded:
            return
        css_path = Path(__file__).resolve().parent / "ui" / "styles.css"
        display = Gdk.Display.get_default()
        if css_path.exists() and display is not None:
            provider = Gtk.CssProvider()
            provider.load_from_path(str(css_path))
            Gtk.StyleContext.add_provider_for_display(
                display,
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )
            self._css_loaded = True

    def do_activate(self):
        self._ensure_css_loaded()
        win = ChatWindow(self)
        win.present()


def main():
    raise SystemExit(App().run(None))


if __name__ == "__main__":
    main()
